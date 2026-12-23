"""Run the 20-call latency benchmark across Pipeline A and Pipeline B.

Usage:
    python -m src.benchmark --pipeline both
    python -m src.benchmark --pipeline a --limit 2      # smoke test
    python -m src.benchmark --pipeline b --no-upload
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from datetime import datetime, timezone

import boto3

from src import audio_utils
from src.config import SETTINGS, ensure_sdk_credentials, refresh_sdk_credentials
from src.generate_audio import load_prompts
from src.metrics import PIPELINE_A, PIPELINE_B, CallMetrics, markdown_table, summarize, write_records
from src.pipeline_a_cascaded import run_call as run_pipeline_a


UPLOAD_ERRORS: list[str] = []


def upload_file(s3, path, key: str) -> None:
    """Upload with SSE-KMS. A failed upload is recorded, not fatal, so measured results are kept."""
    try:
        _upload_file(s3, path, key)
    except Exception as exc:
        UPLOAD_ERRORS.append(f"{key}: {type(exc).__name__}: {exc}")
        print(f"  WARNING: upload of {key} failed: {exc}", file=sys.stderr)


def _upload_file(s3, path, key: str) -> None:
    extra = {"ServerSideEncryption": "aws:kms"}
    if SETTINGS.kms_key_arn:
        extra["SSEKMSKeyId"] = SETTINGS.kms_key_arn
    s3.upload_file(str(path), SETTINGS.bucket, key, ExtraArgs=extra)


def save_reply(call_id: str, pipeline: str, pcm: bytes, sample_rate: int):
    if not pcm:
        return None
    path = SETTINGS.results_dir / "audio" / f"{pipeline}_{call_id}_reply.wav"
    audio_utils.write_wav(path, pcm, sample_rate)
    return path


async def run(pipeline: str, limit: int | None, upload: bool) -> list[CallMetrics]:
    calls = load_prompts()[:limit] if limit else load_prompts()
    session = boto3.Session(region_name=SETTINGS.region)
    records: list[CallMetrics] = []

    if pipeline in ("a", "both"):
        print("\n=== Pipeline A: Transcribe Streaming -> Amazon Ergo -> Amazon Polly ===")
        for call in calls:
            wav = SETTINGS.audio_dir / f"{call['id']}.wav"
            refresh_sdk_credentials()
            metrics, reply = await run_pipeline_a(call, wav, session)
            records.append(metrics)
            reply_path = save_reply(call["id"], PIPELINE_A, reply, SETTINGS.input_sample_rate)
            print(_line(metrics))
            if upload and SETTINGS.bucket and reply_path:
                refresh_sdk_credentials()
                upload_file(session.client("s3"), reply_path, f"{SETTINGS.s3_prefix}/replies/{reply_path.name}")

    if pipeline in ("b", "both"):
        from src.pipeline_b_nova_sonic import run_call as run_pipeline_b

        print(f"\n=== Pipeline B: Amazon Nova 2.5 Sonic ({SETTINGS.nova_sonic_model_id}) ===")
        for call in calls:
            wav = SETTINGS.audio_dir / f"{call['id']}.wav"
            refresh_sdk_credentials()
            metrics, reply, rate = await run_pipeline_b(call, wav)
            records.append(metrics)
            reply_path = save_reply(call["id"], PIPELINE_B, reply, rate)
            print(_line(metrics))
            if upload and SETTINGS.bucket and reply_path:
                refresh_sdk_credentials()
                upload_file(session.client("s3"), reply_path, f"{SETTINGS.s3_prefix}/replies/{reply_path.name}")
    return records


def _line(m: CallMetrics) -> str:
    if m.error:
        return f"  {m.call_id} [{m.pipeline}] ERROR: {m.error}"
    return (
        f"  {m.call_id} [{m.pipeline}] first audio {m.e2e_first_audio_ms} ms, "
        f"total {m.e2e_total_ms} ms, est. cost USD {m.estimated_cost_usd}"
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--pipeline", choices=["a", "b", "both"], default="both")
    parser.add_argument("--limit", type=int, default=None, help="only run the first N calls")
    parser.add_argument("--no-upload", action="store_true")
    args = parser.parse_args()

    source = ensure_sdk_credentials()
    print(f"Using AWS credentials from: {source}")
    missing = [c["id"] for c in load_prompts() if not (SETTINGS.audio_dir / f"{c['id']}.wav").exists()]
    if missing:
        print(f"Missing caller audio for {missing}. Run: python -m src.generate_audio", file=sys.stderr)
        return 2

    records = asyncio.run(run(args.pipeline, args.limit, not args.no_upload))
    csv_path, json_path = write_records(records, SETTINGS.results_dir)
    summary = summarize(records)
    summary_path = SETTINGS.results_dir / "benchmark_summary.json"
    summary_path.write_text(
        json.dumps(
            {
                "generated_at_utc": datetime.now(timezone.utc).isoformat(),
                "region": SETTINGS.region,
                "ergo_model_id": SETTINGS.ergo_model_id,
                "nova_sonic_model_id": SETTINGS.nova_sonic_model_id,
                "polly_engine": SETTINGS.polly_engine,
                "nova_endpointing": SETTINGS.nova_endpointing,
                "failures": [
                    {"call_id": r.call_id, "pipeline": r.pipeline, "error": r.error} for r in records if r.error
                ],
                "summary": summary,
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    table = markdown_table(summary)
    (SETTINGS.results_dir / "benchmark_table.md").write_text(table + "\n", encoding="utf-8")
    print("\n" + table + "\n")
    print(f"Saved {csv_path}, {json_path}, {summary_path}")

    if not args.no_upload and SETTINGS.bucket:
        refresh_sdk_credentials()
        s3 = boto3.Session(region_name=SETTINGS.region).client("s3")
        for path in (csv_path, json_path, summary_path, SETTINGS.results_dir / "benchmark_table.md"):
            upload_file(s3, path, f"{SETTINGS.s3_prefix}/results/{path.name}")
        print(f"Uploaded results to s3://{SETTINGS.bucket}/{SETTINGS.s3_prefix}/results/")
    if UPLOAD_ERRORS:
        print(f"{len(UPLOAD_ERRORS)} upload(s) to S3 failed:", file=sys.stderr)
        for item in UPLOAD_ERRORS:
            print(f"  {item}", file=sys.stderr)
        return 1
    failures = sum(1 for r in records if r.error)
    if failures:
        print(f"{failures} call(s) failed. See the failures list in {summary_path}.", file=sys.stderr)
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())

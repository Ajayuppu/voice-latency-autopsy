"""Synthesize the 20 caller utterances once with Amazon Polly and save them as 16 kHz mono WAV.

Both pipelines then stream the exact same audio bytes, so the comparison is fair.
Also uploads the WAV files to the KMS-encrypted results bucket when RESULTS_BUCKET is set.

Usage:
    python -m src.generate_audio            # skip files that already exist
    python -m src.generate_audio --force    # regenerate everything
"""

from __future__ import annotations

import argparse
import json
import sys

import boto3

from src import audio_utils
from src.config import SETTINGS


def load_prompts() -> list[dict]:
    return json.loads(SETTINGS.prompts_path.read_text(encoding="utf-8"))["calls"]


def synthesize_caller(polly, text: str) -> bytes:
    response = polly.synthesize_speech(
        Engine=SETTINGS.polly_engine,
        VoiceId=SETTINGS.polly_caller_voice,
        OutputFormat="pcm",  # signed 16-bit little-endian mono
        SampleRate=str(SETTINGS.input_sample_rate),  # PCM supports 8000 or 16000
        Text=text,
        TextType="text",
    )
    return response["AudioStream"].read()


def upload(s3, path, key: str) -> None:
    extra = {"ServerSideEncryption": "aws:kms"}
    if SETTINGS.kms_key_arn:
        extra["SSEKMSKeyId"] = SETTINGS.kms_key_arn
    s3.upload_file(str(path), SETTINGS.bucket, key, ExtraArgs=extra)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--force", action="store_true", help="regenerate WAV files that already exist")
    parser.add_argument("--no-upload", action="store_true", help="do not upload WAV files to S3")
    args = parser.parse_args()

    session = boto3.Session(region_name=SETTINGS.region)
    polly = session.client("polly")
    s3 = session.client("s3")

    manifest = []
    for call in load_prompts():
        wav_path = SETTINGS.audio_dir / f"{call['id']}.wav"
        if args.force or not wav_path.exists():
            pcm = synthesize_caller(polly, call["text"])
            audio_utils.write_wav(wav_path, pcm, SETTINGS.input_sample_rate)
            status = "generated"
        else:
            pcm, _ = audio_utils.read_wav(wav_path)
            status = "cached"
        start_ms, end_ms = audio_utils.speech_bounds_ms(pcm, SETTINGS.input_sample_rate)
        manifest.append(
            {
                **call,
                "wav": str(wav_path.relative_to(SETTINGS.audio_dir.parent)),
                "duration_ms": round(audio_utils.duration_ms(pcm, SETTINGS.input_sample_rate), 1),
                "speech_start_ms": round(start_ms, 1),
                "speech_end_ms": round(end_ms, 1),
            }
        )
        print(f"[{status}] {call['id']}: {manifest[-1]['duration_ms']} ms, speech ends at {end_ms:.0f} ms")
        if SETTINGS.bucket and not args.no_upload:
            upload(s3, wav_path, f"{SETTINGS.s3_prefix}/caller-audio/{wav_path.name}")

    SETTINGS.audio_dir.mkdir(parents=True, exist_ok=True)
    (SETTINGS.audio_dir / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    print(f"Wrote {len(manifest)} caller WAV files to {SETTINGS.audio_dir}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

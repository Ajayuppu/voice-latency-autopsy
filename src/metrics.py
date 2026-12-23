"""Per-call telemetry, percentile summaries, and CSV/JSON/Markdown writers."""

from __future__ import annotations

import csv
import json
import math
import statistics
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path
from typing import Iterable, Optional

PIPELINE_A = "A_cascaded"
PIPELINE_B = "B_nova_sonic"


@dataclass
class CallMetrics:
    """Millisecond telemetry for one caller turn through one pipeline.

    Timing origin: t0 = the moment the caller stops speaking (detected from the
    audio energy of the test WAV). All "response" latencies are measured from t0,
    exactly like a caller waiting for the agent to answer.
    """

    call_id: str
    pipeline: str
    domain: str = ""
    complexity: str = ""
    input_audio_ms: Optional[float] = None
    # Pipeline A stages
    stt_ttfb_ms: Optional[float] = None  # first partial transcript, relative to first audio sent
    stt_final_ms: Optional[float] = None  # final transcript, relative to t0
    llm_ttft_ms: Optional[float] = None  # Ergo first text token, relative to ConverseStream request
    llm_total_ms: Optional[float] = None  # Ergo full response
    tts_ttfb_ms: Optional[float] = None  # Polly first audio byte, relative to SynthesizeSpeech request
    tts_total_ms: Optional[float] = None  # Polly full audio
    # Pipeline B stages (Nova Sonic has no separate STT/LLM/TTS boundary)
    sonic_asr_final_ms: Optional[float] = None  # Nova Sonic USER transcript, relative to t0
    sonic_first_text_ms: Optional[float] = None  # Nova Sonic first ASSISTANT text, relative to t0
    # End-to-end, both pipelines, relative to t0
    e2e_first_audio_ms: Optional[float] = None  # caller stops speaking -> first agent audio byte
    e2e_total_ms: Optional[float] = None  # caller stops speaking -> last agent audio byte
    # Usage and cost
    input_tokens: Optional[int] = None
    output_tokens: Optional[int] = None
    estimated_cost_usd: Optional[float] = None
    # Text captured for review
    transcript: str = ""
    response_text: str = ""
    error: str = ""
    extra: dict = field(default_factory=dict)

    def to_row(self) -> dict:
        row = asdict(self)
        row["extra"] = json.dumps(row["extra"], sort_keys=True)
        return row


LATENCY_FIELDS = [
    "stt_ttfb_ms",
    "stt_final_ms",
    "llm_ttft_ms",
    "llm_total_ms",
    "tts_ttfb_ms",
    "tts_total_ms",
    "sonic_asr_final_ms",
    "sonic_first_text_ms",
    "e2e_first_audio_ms",
    "e2e_total_ms",
]


def percentile(values: list[float], pct: float) -> Optional[float]:
    """Linear-interpolation percentile (same method as numpy's default)."""
    if not values:
        return None
    ordered = sorted(values)
    if len(ordered) == 1:
        return ordered[0]
    rank = (len(ordered) - 1) * pct / 100
    low, high = math.floor(rank), math.ceil(rank)
    if low == high:
        return ordered[low]
    return ordered[low] + (ordered[high] - ordered[low]) * (rank - low)


def summarize(records: Iterable[CallMetrics]) -> dict[str, dict[str, dict[str, Optional[float]]]]:
    """Return {pipeline: {metric: {n, mean, p50, p95}}} for successful calls."""
    by_pipeline: dict[str, list[CallMetrics]] = {}
    for rec in records:
        if rec.error:
            continue
        by_pipeline.setdefault(rec.pipeline, []).append(rec)
    summary: dict[str, dict[str, dict[str, Optional[float]]]] = {}
    for pipeline, recs in by_pipeline.items():
        summary[pipeline] = {}
        for name in LATENCY_FIELDS + ["estimated_cost_usd", "input_tokens", "output_tokens"]:
            vals = [getattr(r, name) for r in recs if getattr(r, name) is not None]
            digits = 6 if name == "estimated_cost_usd" else 2
            summary[pipeline][name] = {
                "n": len(vals),
                "mean": round(statistics.fmean(vals), digits) if vals else None,
                "p50": round(percentile(vals, 50) or 0.0, digits) if vals else None,
                "p95": round(percentile(vals, 95) or 0.0, digits) if vals else None,
            }
    return summary


def write_records(records: list[CallMetrics], results_dir: Path, stem: str = "benchmark_results") -> tuple[Path, Path]:
    results_dir.mkdir(parents=True, exist_ok=True)
    csv_path = results_dir / f"{stem}.csv"
    json_path = results_dir / f"{stem}.json"
    columns = [f.name for f in fields(CallMetrics)]
    with csv_path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=columns)
        writer.writeheader()
        for rec in records:
            writer.writerow(rec.to_row())
    json_path.write_text(json.dumps([asdict(r) for r in records], indent=2), encoding="utf-8")
    return csv_path, json_path


def read_records(json_path: Path) -> list[CallMetrics]:
    data = json.loads(json_path.read_text(encoding="utf-8"))
    known = {f.name for f in fields(CallMetrics)}
    return [CallMetrics(**{k: v for k, v in item.items() if k in known}) for item in data]


def _fmt(value: Optional[float], digits: int = 0) -> str:
    if value is None:
        return "n/a"
    return f"{value:,.{digits}f}"


def markdown_table(summary: dict) -> str:
    """Markdown comparison table of p50 / p95 per stage."""
    rows = [
        ("STT first partial (from first audio sent)", "stt_ttfb_ms"),
        ("STT final transcript (from end of speech)", "stt_final_ms"),
        ("LLM time to first token (Ergo)", "llm_ttft_ms"),
        ("LLM total (Ergo)", "llm_total_ms"),
        ("TTS time to first audio byte (Polly)", "tts_ttfb_ms"),
        ("TTS total (Polly)", "tts_total_ms"),
        ("Nova Sonic caller transcript (from end of speech)", "sonic_asr_final_ms"),
        ("Nova Sonic first assistant text (from end of speech)", "sonic_first_text_ms"),
        ("**End-to-end: end of speech -> first agent audio**", "e2e_first_audio_ms"),
        ("End-to-end: end of speech -> last agent audio", "e2e_total_ms"),
    ]
    a = summary.get(PIPELINE_A, {})
    b = summary.get(PIPELINE_B, {})
    lines = [
        "| Stage | Pipeline A p50 (ms) | Pipeline A p95 (ms) | Pipeline B p50 (ms) | Pipeline B p95 (ms) |",
        "|---|---:|---:|---:|---:|",
    ]
    for label, key in rows:
        cells = []
        for stats in (a, b):
            metric = stats.get(key, {})
            cells += [_fmt(metric.get("p50")), _fmt(metric.get("p95"))]
        lines.append(f"| {label} | " + " | ".join(cells) + " |")
    cost_a = a.get("estimated_cost_usd", {})
    cost_b = b.get("estimated_cost_usd", {})
    lines.append(
        "| Estimated cost per call (USD, mean) | "
        + _fmt(cost_a.get("mean"), 5)
        + " | | "
        + _fmt(cost_b.get("mean"), 5)
        + " | |"
    )
    return "\n".join(lines)

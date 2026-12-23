"""Latency chart: measured end-to-end turn latency (p50 and p95) for both pipelines,
plus the Pipeline A stage latencies, against the 500 ms human turn-taking reference.

Usage:
    python -m src.plot_results
"""

from __future__ import annotations

import sys

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.lines import Line2D  # noqa: E402
from matplotlib.patches import Patch  # noqa: E402

from src.config import SETTINGS  # noqa: E402
from src.metrics import PIPELINE_A, PIPELINE_B, read_records, summarize  # noqa: E402

THRESHOLD_MS = 500
COLOR_A = "#4C78A8"
COLOR_B = "#B279A2"
COLOR_REF = "#E45756"
STAGE_COLORS = {"p50": "#4C78A8", "p95": "#9ECAE9"}
A_STAGES = [
    ("STT final\ntranscript", "stt_final_ms"),
    ("Ergo time to\nfirst token", "llm_ttft_ms"),
    ("Ergo full\nresponse", "llm_total_ms"),
    ("Polly first\naudio byte", "tts_ttfb_ms"),
]


def _v(summary, pipeline, key, stat) -> float:
    value = summary.get(pipeline, {}).get(key, {}).get(stat)
    return float(value) if value is not None else 0.0


def main() -> int:
    results = SETTINGS.results_dir / "benchmark_results.json"
    if not results.exists():
        print(f"{results} not found. Run python -m src.benchmark first.", file=sys.stderr)
        return 2
    records = read_records(results)
    summary = summarize(records)
    n_a = summary.get(PIPELINE_A, {}).get("e2e_first_audio_ms", {}).get("n", 0)
    n_b = summary.get(PIPELINE_B, {}).get("e2e_first_audio_ms", {}).get("n", 0)
    early = [
        r for r in records
        if r.pipeline == PIPELINE_A and not r.error and r.e2e_first_audio_ms is not None and r.e2e_first_audio_ms < 0
    ]

    plt.rcParams.update({"font.size": 11, "axes.titlesize": 13, "axes.titleweight": "bold"})
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(13, 6.2), dpi=200, gridspec_kw={"width_ratios": [1.15, 1]})

    # Left panel: measured end-to-end latency, end of caller speech -> first agent audio.
    groups = [("p50", 0.0), ("p95", 1.0)]
    width = 0.34
    top = THRESHOLD_MS
    for stat, gx in groups:
        for pipeline, dx, color, name in (
            (PIPELINE_A, -width / 2 - 0.02, COLOR_A, "Pipeline A"),
            (PIPELINE_B, width / 2 + 0.02, COLOR_B, "Pipeline B"),
        ):
            value = _v(summary, pipeline, "e2e_first_audio_ms", stat)
            top = max(top, value)
            ax1.bar(gx + dx, value, width=width, color=color)
            ax1.text(gx + dx, value + top * 0.015, f"{value:,.0f} ms", ha="center", va="bottom",
                     fontsize=11, fontweight="bold")
    ax1.axhline(THRESHOLD_MS, color=COLOR_REF, linestyle="--", linewidth=1.5)
    ax1.set_xticks([gx for _, gx in groups])
    ax1.set_xticklabels([stat for stat, _ in groups], fontsize=12)
    ax1.set_ylabel("Milliseconds from end of caller speech to first agent audio")
    ax1.set_title(f"End-to-end turn latency (n={min(n_a, n_b)} calls per pipeline)")
    ax1.set_xlim(-0.55, 1.55)
    handles = [
        Patch(color=COLOR_A, label="Pipeline A: Transcribe + Ergo + Polly"),
        Patch(color=COLOR_B, label="Pipeline B: Nova 2.5 Sonic"),
        Line2D([0], [0], color=COLOR_REF, linestyle="--", linewidth=1.5, label="500 ms human turn-taking reference"),
    ]
    ax1.legend(handles=handles, loc="upper left", frameon=False, fontsize=10)
    ax1.spines[["top", "right"]].set_visible(False)

    # Right panel: Pipeline A stages, each with its own p50 and p95.
    idx = range(len(A_STAGES))
    stage_top = 0.0
    for j, stat in enumerate(("p50", "p95")):
        dx = (j - 0.5) * width
        vals = [_v(summary, PIPELINE_A, key, stat) for _, key in A_STAGES]
        stage_top = max([stage_top] + vals)
        ax2.bar([i + dx for i in idx], vals, width=width, color=STAGE_COLORS[stat], label=stat,
                edgecolor="white")
        for i, value in enumerate(vals):
            ax2.text(i + dx, value + 30, f"{value:,.0f}", ha="center", va="bottom", fontsize=10)
    ax2.set_xticks(list(idx))
    ax2.set_xticklabels([label for label, _ in A_STAGES], fontsize=10.5)
    ax2.set_ylabel("Milliseconds")
    ax2.set_title("Pipeline A stage latency")
    ax2.legend(title=None, loc="upper right", frameon=False, fontsize=10)
    ax2.spines[["top", "right"]].set_visible(False)

    fig.suptitle("Voice agent turn latency: cascaded vs. speech-to-speech", fontsize=15, fontweight="bold")
    notes = [
        "Left: measured end-to-end latency percentiles. Right: each Pipeline A stage's own p50 and p95; "
        "Polly starts on Ergo's first sentence, so the stages overlap and do not add up to the end-to-end value.",
    ]
    if early:
        ids = ", ".join(sorted(r.call_id for r in early))
        notes.append(
            f"Pipeline A answered before the caller finished on {len(early)} calls ({ids}), where Transcribe "
            "finalized at a pause between sentences; those negative values are included in its percentiles."
        )
    fig.text(0.01, 0.012, "\n".join(notes), ha="left", va="bottom", fontsize=8.5, color="#444444")
    fig.tight_layout(rect=(0, 0.035 + 0.025 * len(notes), 1, 0.95))
    ax1.set_ylim(0, top * 1.28)
    ax2.set_ylim(0, stage_top * 1.22)
    out = SETTINGS.results_dir / "latency_breakdown.png"
    fig.savefig(out)
    print(f"Saved {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

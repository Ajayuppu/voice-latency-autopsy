"""Stacked bar chart: Pipeline A (STT + LLM + TTS) vs. Pipeline B (Nova Sonic), p50 and p95.

Usage:
    python -m src.plot_results
"""

from __future__ import annotations

import sys

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

from src.config import SETTINGS  # noqa: E402
from src.metrics import PIPELINE_A, PIPELINE_B, read_records, summarize  # noqa: E402

THRESHOLD_MS = 500
COLORS = {"STT": "#4C78A8", "LLM": "#F58518", "TTS": "#54A24B", "Nova Sonic": "#B279A2", "gap": "#BDBDBD"}
LEGEND_NAMES = {"gap": "Orchestration gap"}


def _v(summary, pipeline, key, stat) -> float:
    value = summary.get(pipeline, {}).get(key, {}).get(stat)
    return float(value) if value is not None else 0.0


def main() -> int:
    results = SETTINGS.results_dir / "benchmark_results.json"
    if not results.exists():
        print(f"{results} not found. Run python -m src.benchmark first.", file=sys.stderr)
        return 2
    summary = summarize(read_records(results))

    labels: list[str] = []
    stacks: list[dict[str, float]] = []
    for stat in ("p50", "p95"):
        # Pipeline A: end of speech -> final transcript, full Ergo response, Polly time to
        # first audio byte. Any remainder of the end-to-end first-audio time is overhead
        # between stages, shown in grey.
        stt = _v(summary, PIPELINE_A, "stt_final_ms", stat)
        llm = _v(summary, PIPELINE_A, "llm_total_ms", stat)
        tts = _v(summary, PIPELINE_A, "tts_ttfb_ms", stat)
        e2e_a = _v(summary, PIPELINE_A, "e2e_first_audio_ms", stat)
        labels.append(f"Pipeline A\n({stat})")
        stacks.append({"STT": stt, "LLM": llm, "TTS": tts, "gap": max(0.0, e2e_a - (stt + llm + tts))})
        labels.append(f"Pipeline B\n({stat})")
        stacks.append({"Nova Sonic": _v(summary, PIPELINE_B, "e2e_first_audio_ms", stat)})

    fig, ax = plt.subplots(figsize=(9, 5.5), dpi=200)
    seen: set[str] = set()
    for i, parts in enumerate(stacks):
        bottom = 0.0
        for name, value in parts.items():
            ax.bar(i, value, bottom=bottom, color=COLORS[name], width=0.6, label=None if name in seen else name)
            seen.add(name)
            if value > 0:
                ax.text(i, bottom + value / 2, f"{value:,.0f}", ha="center", va="center", color="white", fontsize=9)
            bottom += value
        ax.text(i, bottom + 15, f"{bottom:,.0f} ms", ha="center", va="bottom", fontsize=10, fontweight="bold")

    ax.axhline(THRESHOLD_MS, color="#E45756", linestyle="--", linewidth=1.5)
    ax.text(len(labels) - 0.55, THRESHOLD_MS + 12, "500 ms human turn-taking reference", color="#E45756",
            ha="right", fontsize=9)
    ax.set_xticks(range(len(labels)))
    ax.set_xticklabels(labels)
    ax.set_ylabel("Milliseconds from end of caller speech to first agent audio")
    ax.set_title("Voice agent turn latency: cascaded vs. speech-to-speech")
    handles, names = ax.get_legend_handles_labels()
    ax.legend(handles, [LEGEND_NAMES.get(n, n) for n in names], loc="upper left", frameon=False)
    ax.spines[["top", "right"]].set_visible(False)
    ax.set_ylim(0, max(THRESHOLD_MS * 1.3, max(sum(p.values()) for p in stacks) * 1.25))
    fig.tight_layout()
    out = SETTINGS.results_dir / "latency_breakdown.png"
    fig.savefig(out)
    print(f"Saved {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

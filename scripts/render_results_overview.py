"""Render the README figure from committed public benchmark receipts."""

import json
from pathlib import Path

DOCS = Path(__file__).resolve().parents[1] / "docs"


def render() -> None:
    import matplotlib

    matplotlib.use("Agg")
    from matplotlib import pyplot as plt

    study = json.loads((DOCS / "evidence/public-format-study-v1.json").read_text())
    baseline = json.loads((DOCS / "evidence/offline-baseline-0.5.0a3.json").read_text())
    models = [
        (name, record["metrics"]["pass_count"], record["metrics"]["task_count"])
        for name, record in zip(
            ("Qwen2.5-Coder 3B", "Qwen3 4B Instruct"), study["results"], strict=True
        )
    ]
    controls = baseline["results"].values()
    replay = [
        (
            "Evaluator controls",
            sum(record["replayed"] for record in controls),
            sum(record["task_count"] for record in controls),
        ),
        (
            "Local model submissions",
            sum(record["replay"]["matched"] for record in study["results"]),
            sum(record["replay"]["checked"] for record in study["results"]),
        ),
    ]

    background, foreground, muted = "#101827", "#f4f7fb", "#b7c5db"
    fig = plt.figure(figsize=(12, 5), dpi=125, facecolor=background)
    fig.text(0.055, 0.83, "BenchmarkAnything results", color=foreground, fontsize=26, weight="bold")
    fig.text(0.055, 0.755, "Public synthetic development tasks", color=muted, fontsize=13)

    def panel(left, title, rows):
        axis = fig.add_axes((left, 0.19, 0.39, 0.43), frameon=False)
        axis.set(xlim=(0, 1), ylim=(0, 2.3))
        axis.set_axis_off()
        axis.text(0, 2.25, title, color=foreground, fontsize=15, weight="bold", va="top")
        for index, (label, count, total) in enumerate(rows):
            y = 1.38 - index * 0.96
            axis.text(0, y + 0.25, label, color=muted, fontsize=12)
            axis.text(
                1,
                y + 0.25,
                f"{count}/{total}",
                color=foreground,
                fontsize=12,
                weight="bold",
                ha="right",
            )
            axis.barh(y, 1.0, height=0.13, color="#27364d")
            axis.barh(y, count / total, height=0.13, color="#84e6d3")

    panel(0.056, "Local model tasks passed", models)
    panel(0.545, "Saved verdicts reproduced", replay)
    fig.text(
        0.055,
        0.095,
        "One attempt per model per task   •   Replay regrades saved submissions   •   BenchmarkAnything 0.5.0a3",
        color=muted,
        fontsize=11,
    )
    fig.savefig(DOCS / "results-overview.png", facecolor=background)
    plt.close(fig)


if __name__ == "__main__":
    render()

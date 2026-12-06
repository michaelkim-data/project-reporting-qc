"""
Draw a simple preview of the report (docs/preview.png) for the README.
The real dashboard is built in Power BI from the files in output/.
"""

from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import pandas as pd

OUT = Path("output")
DOCS = Path("docs")
RAG_COLOURS = {"Green": "#2e7d32", "Amber": "#f9a825", "Red": "#c62828"}


def main() -> None:
    epics = pd.read_csv(OUT / "epic_status.csv")
    trend = pd.read_csv(OUT / "weekly_trend.csv", parse_dates=["snapshot_date"])
    qa = pd.read_csv(OUT / "qa_issues.csv")

    fig, axes = plt.subplots(1, 3, figsize=(15, 4.5))

    # 1. Progress by epic, coloured by RAG status
    ax = axes[0]
    colours = [RAG_COLOURS[r] for r in epics["rag_status"]]
    ax.barh(epics["epic_name"], epics["pct_complete_points"], color=colours)
    for y, (pct, rag) in enumerate(zip(epics["pct_complete_points"], epics["rag_status"])):
        ax.text(pct + 1, y, f"{pct:.0f}%  {rag}", va="center", fontsize=9)
    ax.set_xlim(0, 100)
    ax.set_xlabel("Story points complete (%)")
    ax.set_title("Progress by epic")
    ax.invert_yaxis()

    # 2. Overdue issues over time
    ax = axes[1]
    for epic, grp in trend.groupby("epic_link"):
        ax.plot(grp["snapshot_date"], grp["overdue_issues"], marker="o", label=epic)
    ax.set_title("Overdue open issues by week")
    ax.set_ylabel("Issues")
    ax.legend(frameon=False, fontsize=9)
    dates = sorted(trend["snapshot_date"].unique())
    ax.set_xticks(dates)
    ax.set_xticklabels([pd.Timestamp(d).strftime("%d %b") for d in dates])

    # 3. Data-quality problems
    ax = axes[2]
    counts = qa["check"].value_counts().sort_values()
    ax.barh(counts.index, counts.values, color="#455a64")
    ax.set_title("Data-quality problems (latest export)")
    ax.set_xlabel("Issues")

    for a in axes:
        a.spines[["top", "right"]].set_visible(False)
    fig.suptitle("Program performance report (synthetic data)", fontsize=13)
    fig.tight_layout()
    DOCS.mkdir(exist_ok=True)
    fig.savefig(DOCS / "preview.png", dpi=120)
    print("Saved docs/preview.png")


if __name__ == "__main__":
    main()

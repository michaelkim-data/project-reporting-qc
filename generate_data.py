"""
Generate synthetic Jira-style issue exports for a fictional IT program.

Creates one CSV per weekly snapshot in data/raw/, in the same column layout
as a Jira CSV export. A small number of realistic data problems are planted
on purpose so the QA checks in pipeline.py have something to find.

All data is made up. No real project or organisation is represented.
"""

from datetime import date, timedelta
from pathlib import Path
import random

import pandas as pd

SEED = 42
SNAPSHOTS = [date(2026, 11, 2) + timedelta(weeks=w) for w in range(5)]
OUT_DIR = Path("data/raw")

EPICS = {
    "NET": "Network refresh",
    "IAM": "Identity and access upgrade",
    "DATA": "Reporting data platform",
    "TRN": "Staff training rollout",
}
TEAMS = {"NET": "Infrastructure", "IAM": "Security", "DATA": "Data", "TRN": "Service Desk"}
PEOPLE = {
    "Infrastructure": ["A. Patel", "B. Nguyen", "C. Walsh"],
    "Security": ["D. Okafor", "E. Murphy"],
    "Data": ["F. Chen", "G. Rossi", "H. Kaur"],
    "Service Desk": ["I. Brown", "J. Silva"],
}
TYPES = ["Task", "Story", "Bug"]
PRIORITIES = ["Low", "Medium", "High", "Highest"]
STATUS_FLOW = ["To Do", "In Progress", "In Review", "Done"]
# How quickly each epic moves (chance of each status step) and its due-date window.
# The epics are deliberately different so the dashboard shows green, amber and red.
EPIC_SPEED = {"NET": 0.85, "IAM": 0.7, "DATA": 0.55, "TRN": 0.8}
EPIC_DUE_DAYS = {"NET": (35, 80), "IAM": (25, 60), "DATA": (10, 40), "TRN": (40, 85)}


def week_date(week: int) -> date:
    return SNAPSHOTS[0] + timedelta(weeks=week)


def make_backlog(rng: random.Random) -> list[dict]:
    """Create the full list of issues as they exist at the end of the period."""
    issues = []
    n = 1
    for epic_key, epic_name in EPICS.items():
        team = TEAMS[epic_key]
        for _ in range(rng.randint(28, 40)):
            created = SNAPSHOTS[0] - timedelta(days=rng.randint(0, 40))
            # Some issues are only created during the reporting period.
            if rng.random() < 0.25:
                created = rng.choice(SNAPSHOTS[1:]) - timedelta(days=rng.randint(1, 6))
            speed = EPIC_SPEED[epic_key]
            due = created + timedelta(days=rng.randint(*EPIC_DUE_DAYS[epic_key]))
            points = rng.choice([1, 2, 3, 5, 8])
            # Weeks are counted from the first snapshot (week 0); negative weeks
            # are before the reporting period. Progress can only happen after
            # the issue exists.
            open_weeks = [w for w in range(-6, len(SNAPSHOTS))
                          if week_date(w) >= created + timedelta(days=4)]
            steps = sum(rng.random() < speed for _ in range(3))
            progress = sorted(rng.sample(open_weeks, k=min(len(open_weeks), steps)))
            issues.append({
                "Issue key": f"PRG-{n:03d}",
                "Summary": f"{epic_name} - work item {n}",
                "Issue Type": rng.choices(TYPES, weights=[5, 3, 2])[0],
                "Priority": rng.choices(PRIORITIES, weights=[2, 5, 3, 1])[0],
                "Assignee": rng.choice(PEOPLE[team]),
                "Team": team,
                "Epic Link": epic_key,
                "Epic Name": epic_name,
                "Created": created,
                "Due Date": due,
                "Story Points": points,
                "Original Estimate (h)": points * rng.choice([3, 4, 6]),
                # Week in which each status is reached (None = never in period)
                "_progress": progress,
                "_resolve_offset": rng.randint(0, 3),
            })
            n += 1
    return issues


def status_at(issue: dict, week: int) -> str:
    reached = sum(1 for w in issue["_progress"] if w <= week)
    return STATUS_FLOW[min(reached, 3)]


def build_snapshot(issues: list[dict], week: int, rng: random.Random) -> pd.DataFrame:
    snap_date = SNAPSHOTS[week]
    rows = []
    for it in issues:
        if it["Created"] > snap_date:
            continue  # not created yet
        status = status_at(it, week)
        row = {k: v for k, v in it.items() if not k.startswith("_")}
        row["Status"] = status
        row["Resolved"] = None
        if status == "Done":
            done_date = week_date(it["_progress"][2]) - timedelta(days=it["_resolve_offset"])
            row["Resolved"] = max(done_date, it["Created"] + timedelta(days=1))
        spent_share = {"To Do": 0, "In Progress": 0.4, "In Review": 0.8, "Done": 1.0}[status]
        row["Time Spent (h)"] = round(row["Original Estimate (h)"] * spent_share, 1)
        rows.append(row)
    return pd.DataFrame(rows)


def plant_problems(snapshots: list[pd.DataFrame], rng: random.Random) -> None:
    """Plant a handful of typical data-quality problems in the snapshots."""
    last = snapshots[-1]
    prev = snapshots[-2]

    # 1. Missing due dates
    for idx in rng.sample(list(last.index), 4):
        last.at[idx, "Due Date"] = None
    # 2. Unassigned issues
    for idx in rng.sample(list(last.index), 3):
        last.at[idx, "Assignee"] = None
    # 3. Resolved date before created date
    done = last[last["Status"] == "Done"].index
    idx = rng.choice(list(done))
    last.at[idx, "Resolved"] = last.at[idx, "Created"] - timedelta(days=3)
    # 4. Negative time spent (typing error)
    idx = rng.choice(list(last.index))
    last.at[idx, "Time Spent (h)"] = -6.0
    # 5. Duplicate row (export glitch)
    snapshots[-1] = pd.concat([last, last.iloc[[5]]], ignore_index=True)
    last = snapshots[-1]
    # 6. Status going backwards: Done last week, In Progress this week
    prev_done = set(prev.loc[prev["Status"] == "Done", "Issue key"])
    reopen = rng.sample(sorted(prev_done), 2)
    for key in reopen:
        m = last["Issue key"] == key
        last.loc[m, "Status"] = "In Progress"
        last.loc[m, "Resolved"] = None
    # 7. Done but resolved date missing
    done = last[last["Status"] == "Done"].index
    idx = rng.choice(list(done))
    last.at[idx, "Resolved"] = None
    # 8. An issue that disappears between snapshots (deleted in source)
    gone = rng.choice(list(prev["Issue key"]))
    snapshots[-1] = last[last["Issue key"] != gone].reset_index(drop=True)


def main() -> None:
    rng = random.Random(SEED)
    issues = make_backlog(rng)
    snapshots = [build_snapshot(issues, w, rng) for w in range(len(SNAPSHOTS))]
    plant_problems(snapshots, rng)

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    cols = ["Issue key", "Summary", "Issue Type", "Status", "Priority", "Assignee",
            "Team", "Epic Link", "Epic Name", "Created", "Due Date", "Resolved",
            "Story Points", "Original Estimate (h)", "Time Spent (h)"]
    for snap_date, df in zip(SNAPSHOTS, snapshots):
        path = OUT_DIR / f"jira_export_{snap_date.isoformat()}.csv"
        df[cols].to_csv(path, index=False)
        print(f"{path}: {len(df)} issues")


if __name__ == "__main__":
    main()

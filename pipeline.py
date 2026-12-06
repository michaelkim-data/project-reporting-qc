"""
Weekly program reporting pipeline.

1. Loads every Jira CSV snapshot in data/raw/ into a SQLite database.
2. Runs data-quality checks on the latest snapshot.
3. Compares the latest snapshot with the previous one and lists what changed.
4. Calculates reporting metrics with SQL (queries in sql/metrics.sql).
5. Writes tidy CSV files to output/ for Power BI.

Run:  python pipeline.py
"""

from pathlib import Path
import sqlite3

import pandas as pd

RAW_DIR = Path("data/raw")
DB_PATH = Path("data/program.db")
OUT_DIR = Path("output")
SQL_FILE = Path("sql/metrics.sql")

DATE_COLS = ["Created", "Due Date", "Resolved"]
STATUS_ORDER = {"To Do": 0, "In Progress": 1, "In Review": 2, "Done": 3}


# ---------------------------------------------------------------- load
def load_snapshots() -> pd.DataFrame:
    frames = []
    for path in sorted(RAW_DIR.glob("jira_export_*.csv")):
        df = pd.read_csv(path, parse_dates=DATE_COLS)
        df["snapshot_date"] = pd.Timestamp(path.stem.replace("jira_export_", ""))
        frames.append(df)
    if not frames:
        raise SystemExit("No snapshots found. Run generate_data.py first.")
    data = pd.concat(frames, ignore_index=True)
    # Simple, SQL-friendly column names
    data.columns = [c.lower().replace(" (h)", "_h").replace(" ", "_") for c in data.columns]
    return data


def to_sqlite(data: pd.DataFrame) -> sqlite3.Connection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(DB_PATH)
    out = data.copy()
    for c in ["created", "due_date", "resolved", "snapshot_date"]:
        out[c] = out[c].dt.strftime("%Y-%m-%d")
    out.to_sql("issues", con, if_exists="replace", index=False)
    return con


# ---------------------------------------------------------------- QA checks
def quality_checks(latest: pd.DataFrame) -> pd.DataFrame:
    """Return one row per problem found in the latest snapshot."""
    checks = []

    def add(mask, check, severity, detail):
        for _, r in latest[mask].iterrows():
            checks.append({"issue_key": r["issue_key"], "check": check,
                           "severity": severity, "detail": detail(r)})

    dup = latest.duplicated("issue_key", keep="first")
    add(dup, "Duplicate issue key", "High", lambda r: "Row appears more than once in export")
    add(latest["due_date"].isna(), "Missing due date", "Medium",
        lambda r: f"Status {r['status']}")
    add(latest["assignee"].isna() & (latest["status"] != "Done"), "No assignee", "Medium",
        lambda r: f"Status {r['status']}")
    add(latest["resolved"] < latest["created"], "Resolved before created", "High",
        lambda r: f"Created {r['created']:%Y-%m-%d}, resolved {r['resolved']:%Y-%m-%d}")
    add((latest["status"] == "Done") & latest["resolved"].isna(), "Done without resolved date",
        "Medium", lambda r: "Resolved date is empty")
    add(latest["time_spent_h"] < 0, "Negative time spent", "High",
        lambda r: f"{r['time_spent_h']} h")
    add((latest["status"] != "Done") & latest["resolved"].notna(), "Resolved date on open issue",
        "Low", lambda r: f"Status {r['status']}")

    return pd.DataFrame(checks, columns=["issue_key", "check", "severity", "detail"])


# ---------------------------------------------------------------- change detection
def detect_changes(prev: pd.DataFrame, latest: pd.DataFrame) -> pd.DataFrame:
    """Compare two snapshots field by field and list every change."""
    watch = ["status", "assignee", "priority", "due_date", "story_points"]
    p = prev.drop_duplicates("issue_key").set_index("issue_key")
    l = latest.drop_duplicates("issue_key").set_index("issue_key")
    rows = []

    for key in l.index.difference(p.index):
        rows.append({"issue_key": key, "change": "New issue", "field": "",
                     "old_value": "", "new_value": l.at[key, "status"], "flag": ""})
    for key in p.index.difference(l.index):
        rows.append({"issue_key": key, "change": "Missing from latest export", "field": "",
                     "old_value": p.at[key, "status"], "new_value": "",
                     "flag": "Check: deleted or filtered out?"})
    for key in l.index.intersection(p.index):
        for f in watch:
            old, new = p.at[key, f], l.at[key, f]
            if (pd.isna(old) and pd.isna(new)) or old == new:
                continue
            flag = ""
            if f == "status" and STATUS_ORDER.get(new, 0) < STATUS_ORDER.get(old, 0):
                flag = "Status moved backwards"
            if f == "due_date" and pd.notna(old) and (pd.isna(new) or new > old):
                flag = "Due date removed" if pd.isna(new) else "Due date pushed out"
            fmt = lambda v: "" if pd.isna(v) else (v.strftime("%Y-%m-%d") if hasattr(v, "strftime") else str(v))
            rows.append({"issue_key": key, "change": "Field changed", "field": f,
                         "old_value": fmt(old), "new_value": fmt(new), "flag": flag})

    return pd.DataFrame(rows, columns=["issue_key", "change", "field",
                                       "old_value", "new_value", "flag"])


# ---------------------------------------------------------------- SQL metrics
def run_sql_metrics(con: sqlite3.Connection, latest_date: str) -> dict[str, pd.DataFrame]:
    """Each query in sql/metrics.sql starts with a line '-- name: <name>'."""
    text = SQL_FILE.read_text()
    results = {}
    for block in text.split("-- name:")[1:]:
        name, query = block.split("\n", 1)
        results[name.strip()] = pd.read_sql_query(query, con, params={"latest": latest_date})
    return results


# ---------------------------------------------------------------- main
def main() -> None:
    data = load_snapshots()
    con = to_sqlite(data)

    dates = sorted(data["snapshot_date"].unique())
    latest_date, prev_date = dates[-1], dates[-2]
    latest = data[data["snapshot_date"] == latest_date]
    prev = data[data["snapshot_date"] == prev_date]

    OUT_DIR.mkdir(exist_ok=True)
    qa = quality_checks(latest)
    qa.to_csv(OUT_DIR / "qa_issues.csv", index=False)

    changes = detect_changes(prev, latest)
    changes.to_csv(OUT_DIR / "weekly_changes.csv", index=False)

    metrics = run_sql_metrics(con, pd.Timestamp(latest_date).strftime("%Y-%m-%d"))
    for name, df in metrics.items():
        df.to_csv(OUT_DIR / f"{name}.csv", index=False)

    # Clean, de-duplicated latest snapshot for the dashboard
    latest.drop_duplicates("issue_key").to_csv(OUT_DIR / "issues_latest.csv", index=False)

    # Console summary
    print(f"Snapshots loaded: {len(dates)} ({pd.Timestamp(dates[0]):%d %b} to {pd.Timestamp(latest_date):%d %b %Y})")
    print(f"Issues in latest snapshot: {latest['issue_key'].nunique()}")
    print(f"\nData-quality problems found: {len(qa)}")
    if not qa.empty:
        print(qa.groupby(["severity", "check"]).size().to_string())
    flagged = changes[changes["flag"] != ""]
    print(f"\nChanges since {pd.Timestamp(prev_date):%d %b}: {len(changes)} ({len(flagged)} flagged)")
    if not flagged.empty:
        print(flagged[["issue_key", "field", "old_value", "new_value", "flag"]].to_string(index=False))
    print("\nEpic status:")
    print(metrics["epic_status"].to_string(index=False))
    print(f"\nFiles written to {OUT_DIR}/")


if __name__ == "__main__":
    main()

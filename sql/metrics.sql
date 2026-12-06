-- Reporting metrics. Each query below starts with a name line and becomes output/<name>.csv
-- :latest is the date of the latest snapshot (YYYY-MM-DD).

-- name: epic_status
-- One row per epic: progress, overdue work and a red/amber/green status.
WITH latest AS (
    SELECT DISTINCT issue_key, epic_link, epic_name, status, due_date, story_points
    FROM issues
    WHERE snapshot_date = :latest
),
summary AS (
    SELECT
        epic_link,
        epic_name,
        COUNT(*)                                                AS total_issues,
        SUM(status = 'Done')                                    AS done_issues,
        SUM(story_points)                                       AS total_points,
        COALESCE(SUM(CASE WHEN status = 'Done' THEN story_points END), 0) AS done_points,
        SUM(status <> 'Done')                                   AS open_issues,
        SUM(status <> 'Done' AND due_date < :latest)            AS overdue_issues
    FROM latest
    GROUP BY epic_link, epic_name
)
SELECT
    epic_link,
    epic_name,
    total_issues,
    done_issues,
    open_issues,
    overdue_issues,
    ROUND(100.0 * done_points / total_points, 1)                AS pct_complete_points,
    CASE
        WHEN 1.0 * overdue_issues / open_issues > 0.35 THEN 'Red'
        WHEN 1.0 * overdue_issues / open_issues > 0.15 THEN 'Amber'
        ELSE 'Green'
    END                                                         AS rag_status
FROM summary
ORDER BY epic_link;

-- name: weekly_trend
-- Progress over time: open, done and overdue issues per epic at each snapshot.
SELECT
    snapshot_date,
    epic_link,
    COUNT(DISTINCT issue_key)                                       AS total_issues,
    COUNT(DISTINCT CASE WHEN status = 'Done' THEN issue_key END)    AS done_issues,
    COUNT(DISTINCT CASE WHEN status <> 'Done' AND due_date < snapshot_date
                        THEN issue_key END)                         AS overdue_issues
FROM issues
GROUP BY snapshot_date, epic_link
ORDER BY snapshot_date, epic_link;

-- name: overdue_issues
-- Open issues past their due date in the latest snapshot, oldest first.
SELECT DISTINCT
    issue_key,
    summary,
    epic_link,
    team,
    assignee,
    priority,
    status,
    due_date,
    CAST(julianday(:latest) - julianday(due_date) AS INTEGER)       AS days_overdue
FROM issues
WHERE snapshot_date = :latest
  AND status <> 'Done'
  AND due_date < :latest
ORDER BY days_overdue DESC;

-- name: team_workload
-- Open work per person, to spot overloaded or idle team members.
SELECT
    team,
    COALESCE(assignee, '(unassigned)')                              AS assignee,
    COUNT(DISTINCT issue_key)                                       AS open_issues,
    SUM(story_points)                                               AS open_points
FROM (SELECT DISTINCT issue_key, team, assignee, story_points, status
      FROM issues WHERE snapshot_date = :latest)
WHERE status <> 'Done'
GROUP BY team, assignee
ORDER BY team, open_points DESC;

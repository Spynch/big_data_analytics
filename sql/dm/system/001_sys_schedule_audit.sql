CREATE OR REPLACE VIEW dm.sys_schedule_audit AS
WITH observations AS (
    SELECT s.*,
           CASE WHEN s.observed_at IS NOT NULL
                THEN GREATEST(0, DATEDIFF('second', s.observed_at, STATEMENT_TIMESTAMP()))
           END AS observation_age_seconds,
           p.last_poll_at, p.poll_succeeded, p.stale_after_seconds
    FROM ops.monitor_schedule_snapshot s
    LEFT JOIN ops.monitor_poll_state p ON p.singleton = 1
),
freshness AS (
    SELECT observations.*,
           (observed_at IS NULL OR NOT COALESCE(poll_succeeded, FALSE)
            OR observation_age_seconds >= stale_after_seconds) AS is_stale
    FROM observations
)
SELECT dag_id, task_id, expected_cron, expected_timezone, expected_enabled,
       actual_cron, actual_timezone, actual_is_paused, dag_exists, task_exists,
       dependencies_match, expected_cron_valid, actual_cron_valid, settings_match,
       import_error, next_expected_run_at, observed_at,
       CASE WHEN is_stale THEN 'UNKNOWN' ELSE status END AS status,
       CASE WHEN observed_at IS NULL THEN 'No successful Airflow observation yet.'
            WHEN NOT COALESCE(poll_succeeded, FALSE) THEN 'The last Airflow poll failed.'
            WHEN is_stale THEN 'The last Airflow observation is stale.'
            ELSE detail END AS detail,
       observation_age_seconds, is_stale, last_poll_at, poll_succeeded
FROM freshness;

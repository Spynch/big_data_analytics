CREATE OR REPLACE VIEW dm.sys_execution_status AS
WITH observations AS (
    SELECT e.*,
           CASE WHEN e.observed_at IS NOT NULL
                THEN GREATEST(0, DATEDIFF('second', e.observed_at, STATEMENT_TIMESTAMP()))
           END AS observation_age_seconds,
           p.last_poll_at, p.poll_succeeded, p.stale_after_seconds
    FROM ops.monitor_execution_snapshot e
    LEFT JOIN ops.monitor_poll_state p ON p.singleton = 1
),
freshness AS (
    SELECT observations.*,
           (observed_at IS NULL OR NOT COALESCE(poll_succeeded, FALSE)
            OR observation_age_seconds >= stale_after_seconds) AS is_stale
    FROM observations
)
SELECT dag_id, task_id, run_id, expected_run_id, run_type, map_index, try_number,
       scheduled_at, queued_at, started_at, finished_at, duration_seconds, delay_seconds,
       airflow_state, CASE WHEN is_stale THEN 'UNKNOWN' ELSE status END AS status,
       CASE WHEN NOT COALESCE(poll_succeeded, FALSE) THEN 'The last Airflow poll failed.'
            WHEN is_stale THEN 'The last Airflow observation is stale.'
            ELSE error_summary END AS error_summary,
       log_url, observed_at, observation_age_seconds, is_stale, last_poll_at, poll_succeeded
FROM freshness
UNION ALL
SELECT s.dag_id, s.task_id, NULL, NULL, 'SCHEDULED', NULL, NULL,
       NULL, NULL, NULL, NULL, NULL, NULL, NULL, 'UNKNOWN', s.detail, NULL,
       s.observed_at, s.observation_age_seconds, TRUE, s.last_poll_at, s.poll_succeeded
FROM dm.sys_schedule_audit s
WHERE s.is_stale AND NOT EXISTS (
    SELECT 1 FROM ops.monitor_execution_snapshot e
    WHERE e.dag_id = s.dag_id AND e.task_id = s.task_id
);

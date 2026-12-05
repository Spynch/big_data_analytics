CREATE TABLE IF NOT EXISTS ops.monitor_poll_state (
    singleton INTEGER NOT NULL,
    first_success_at TIMESTAMPTZ(6),
    last_poll_at TIMESTAMPTZ(6) NOT NULL,
    poll_succeeded BOOLEAN NOT NULL,
    stale_after_seconds INTEGER NOT NULL,
    PRIMARY KEY (singleton) ENABLED
);

CREATE PROJECTION IF NOT EXISTS ops.monitor_poll_state_super AS
    SELECT singleton, first_success_at, last_poll_at, poll_succeeded, stale_after_seconds
    FROM ops.monitor_poll_state
    ORDER BY singleton UNSEGMENTED ALL NODES;

CREATE TABLE IF NOT EXISTS ops.monitor_schedule_snapshot (
    dag_id VARCHAR(250) NOT NULL,
    task_id VARCHAR(250) NOT NULL,
    expected_cron VARCHAR(256),
    expected_timezone VARCHAR(64),
    expected_enabled BOOLEAN,
    actual_cron VARCHAR(256),
    actual_timezone VARCHAR(64),
    actual_is_paused BOOLEAN,
    dag_exists BOOLEAN,
    task_exists BOOLEAN,
    dependencies_match BOOLEAN,
    expected_cron_valid BOOLEAN,
    actual_cron_valid BOOLEAN,
    settings_match BOOLEAN,
    import_error VARCHAR(2048),
    next_expected_run_at TIMESTAMPTZ(6),
    observed_at TIMESTAMPTZ(6),
    status VARCHAR(32) NOT NULL,
    detail VARCHAR(2048),
    PRIMARY KEY (dag_id, task_id) ENABLED
) ORDER BY dag_id, task_id;

CREATE TABLE IF NOT EXISTS ops.monitor_execution_snapshot (
    dag_id VARCHAR(250) NOT NULL,
    task_id VARCHAR(250) NOT NULL,
    run_id VARCHAR(250),
    expected_run_id VARCHAR(20),
    run_type VARCHAR(32) NOT NULL,
    map_index INTEGER,
    try_number INTEGER,
    scheduled_at TIMESTAMPTZ(6),
    queued_at TIMESTAMPTZ(6),
    started_at TIMESTAMPTZ(6),
    finished_at TIMESTAMPTZ(6),
    duration_seconds FLOAT,
    delay_seconds FLOAT,
    airflow_state VARCHAR(64),
    status VARCHAR(32) NOT NULL,
    error_summary VARCHAR(2048),
    log_url VARCHAR(2048),
    observed_at TIMESTAMPTZ(6)
) ORDER BY dag_id, task_id, scheduled_at, try_number;

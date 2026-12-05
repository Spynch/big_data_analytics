CREATE TABLE IF NOT EXISTS ops.airflow_published_batches (
    batch_id VARCHAR(36) NOT NULL PRIMARY KEY ENABLED,
    published_at TIMESTAMPTZ(6) NOT NULL
) ORDER BY batch_id;

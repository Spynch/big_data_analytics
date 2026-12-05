CREATE SCHEMA IF NOT EXISTS ops;

CREATE TABLE IF NOT EXISTS ops.dv_batches (
    batch_id VARCHAR(36) NOT NULL,
    load_date TIMESTAMPTZ(6) NOT NULL,
    PRIMARY KEY (batch_id) ENABLED
) ORDER BY batch_id;

CREATE TABLE IF NOT EXISTS ops.dv_files (
    file_name VARCHAR(255) NOT NULL,
    file_sha256 VARCHAR(64) NOT NULL,
    batch_id VARCHAR(36) NOT NULL,
    PRIMARY KEY (file_name, file_sha256) ENABLED
) ORDER BY file_name, file_sha256;

CREATE TABLE IF NOT EXISTS ops.dv_group_created_date_audit (
    hk_group_id VARCHAR(64) NOT NULL,
    batch_id VARCHAR(36) NOT NULL,
    load_date TIMESTAMPTZ(6) NOT NULL,
    previous_created_date TIMESTAMP(6),
    created_date TIMESTAMP(6) NOT NULL,
    PRIMARY KEY (hk_group_id, batch_id) ENABLED
) ORDER BY hk_group_id, load_date;

CREATE TABLE IF NOT EXISTS ops.dv_chat_history (
    hk_msg_id VARCHAR(64) NOT NULL,
    batch_id VARCHAR(36) NOT NULL,
    load_date TIMESTAMPTZ(6) NOT NULL,
    hk_group_id VARCHAR(64) NOT NULL,
    text_msg VARCHAR(65000) NOT NULL,
    msg_from BIGINT NOT NULL,
    msg_to BIGINT NOT NULL,
    status VARCHAR(32),
    source VARCHAR(32) NOT NULL,
    PRIMARY KEY (hk_msg_id, batch_id) ENABLED
) ORDER BY hk_msg_id, load_date;

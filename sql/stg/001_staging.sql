CREATE SCHEMA IF NOT EXISTS stg DEFAULT INCLUDE SCHEMA PRIVILEGES;

CREATE TABLE IF NOT EXISTS stg.load_batches (
    batch_id VARCHAR(36) NOT NULL PRIMARY KEY ENABLED,
    load_date TIMESTAMPTZ(6) NOT NULL
);

-- The loader locks this table before its first insert. Create the projection up front.
CREATE PROJECTION IF NOT EXISTS stg.load_batches_super AS
    SELECT batch_id, load_date FROM stg.load_batches
    ORDER BY batch_id UNSEGMENTED ALL NODES;

CREATE TABLE IF NOT EXISTS stg.source_files (
    batch_id VARCHAR(36) NOT NULL,
    record_source VARCHAR(32) NOT NULL,
    file_name VARCHAR(255) NOT NULL,
    file_sha256 VARCHAR(64) NOT NULL,
    received_at TIMESTAMPTZ(6) NOT NULL,
    status VARCHAR(16) NOT NULL,
    accepted_count BIGINT NOT NULL,
    rejected_count BIGINT NOT NULL,
    duplicate_count BIGINT NOT NULL,
    wrapped_count BIGINT NOT NULL,
    rejection_reason VARCHAR(1024),
    original_batch_id VARCHAR(36),
    PRIMARY KEY (batch_id, file_name) ENABLED
);

CREATE TABLE IF NOT EXISTS stg.source_records (
    batch_id VARCHAR(36) NOT NULL,
    file_name VARCHAR(255) NOT NULL,
    file_sha256 VARCHAR(64) NOT NULL,
    record_number BIGINT NOT NULL,
    line_number BIGINT NOT NULL,
    received_at TIMESTAMPTZ(6) NOT NULL,
    outcome VARCHAR(16) NOT NULL,
    rejection_reason VARCHAR(1024),
    was_wrapped BOOLEAN NOT NULL,
    PRIMARY KEY (batch_id, file_name, file_sha256, record_number) ENABLED
);

CREATE TABLE IF NOT EXISTS stg.people (
    batch_id VARCHAR(36) NOT NULL,
    file_name VARCHAR(255) NOT NULL,
    file_sha256 VARCHAR(64) NOT NULL,
    record_number BIGINT NOT NULL,
    person_id BIGINT NOT NULL,
    name VARCHAR(512),
    registration_date TIMESTAMP(6),
    country VARCHAR(256),
    date_of_birthday DATE,
    phone VARCHAR(64),
    email VARCHAR(320),
    PRIMARY KEY (batch_id, file_name, file_sha256, record_number) ENABLED
);

CREATE TABLE IF NOT EXISTS stg.groups (
    batch_id VARCHAR(36) NOT NULL,
    file_name VARCHAR(255) NOT NULL,
    file_sha256 VARCHAR(64) NOT NULL,
    record_number BIGINT NOT NULL,
    group_id BIGINT NOT NULL,
    owner_id BIGINT NOT NULL,
    title VARCHAR(512),
    created_date TIMESTAMP(6),
    PRIMARY KEY (batch_id, file_name, file_sha256, record_number) ENABLED
);

CREATE TABLE IF NOT EXISTS stg.chats (
    batch_id VARCHAR(36) NOT NULL,
    file_name VARCHAR(255) NOT NULL,
    file_sha256 VARCHAR(64) NOT NULL,
    record_number BIGINT NOT NULL,
    msg_id BIGINT NOT NULL,
    msg_time TIMESTAMP(6) NOT NULL,
    msg_from BIGINT NOT NULL,
    msg_to BIGINT NOT NULL,
    text_msg VARCHAR(65000) NOT NULL,
    msg_group_id BIGINT NOT NULL,
    msg_time_raw VARCHAR(29) NOT NULL,
    PRIMARY KEY (batch_id, file_name, file_sha256, record_number) ENABLED
);

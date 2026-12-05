CREATE TABLE IF NOT EXISTS dm.group_activity_daily (
    activity_date DATE NOT NULL,
    group_id BIGINT NOT NULL,
    group_title VARCHAR(512),
    message_count BIGINT NOT NULL,
    sender_count BIGINT NOT NULL,
    recipient_count BIGINT NOT NULL,
    participant_count BIGINT NOT NULL,
    refreshed_at TIMESTAMPTZ(6) NOT NULL,
    PRIMARY KEY (activity_date, group_id) ENABLED
) ORDER BY activity_date, group_id;

CREATE TABLE IF NOT EXISTS dm.person_activity_daily (
    activity_date DATE NOT NULL,
    person_id BIGINT NOT NULL,
    person_name VARCHAR(512),
    sent_count BIGINT NOT NULL,
    received_count BIGINT NOT NULL,
    active_group_count BIGINT NOT NULL,
    refreshed_at TIMESTAMPTZ(6) NOT NULL,
    PRIMARY KEY (activity_date, person_id) ENABLED
) ORDER BY activity_date, person_id;

CREATE TABLE IF NOT EXISTS dm.message_activity_daily (
    activity_date DATE NOT NULL,
    message_count BIGINT NOT NULL,
    active_group_count BIGINT NOT NULL,
    sender_count BIGINT NOT NULL,
    participant_count BIGINT NOT NULL,
    refreshed_at TIMESTAMPTZ(6) NOT NULL,
    PRIMARY KEY (activity_date) ENABLED
) ORDER BY activity_date;

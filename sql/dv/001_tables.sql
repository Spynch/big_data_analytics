CREATE SCHEMA IF NOT EXISTS dv;

CREATE TABLE IF NOT EXISTS dv.h_people (
    hk_person_id VARCHAR(64) NOT NULL,
    person_id BIGINT NOT NULL,
    source VARCHAR(32) NOT NULL,
    load_date TIMESTAMPTZ(6) NOT NULL,
    PRIMARY KEY (hk_person_id) ENABLED
) ORDER BY hk_person_id;

CREATE TABLE IF NOT EXISTS dv.h_groups (
    hk_group_id VARCHAR(64) NOT NULL,
    group_id BIGINT NOT NULL,
    created_date TIMESTAMP(6),
    source VARCHAR(32) NOT NULL,
    load_date TIMESTAMPTZ(6) NOT NULL,
    PRIMARY KEY (hk_group_id) ENABLED
) ORDER BY hk_group_id;

CREATE TABLE IF NOT EXISTS dv.h_chats (
    hk_msg_id VARCHAR(64) NOT NULL,
    msg_id BIGINT NOT NULL,
    msg_time TIMESTAMP(6) NOT NULL,
    source VARCHAR(32) NOT NULL,
    load_date TIMESTAMPTZ(6) NOT NULL,
    PRIMARY KEY (hk_msg_id) ENABLED
) ORDER BY hk_msg_id;

CREATE TABLE IF NOT EXISTS dv.l_chat_owners (
    hk_l_owner_id VARCHAR(64) NOT NULL,
    hk_person_id VARCHAR(64) NOT NULL,
    hk_group_id VARCHAR(64) NOT NULL,
    source VARCHAR(32) NOT NULL,
    load_date TIMESTAMPTZ(6) NOT NULL,
    PRIMARY KEY (hk_l_owner_id) ENABLED,
    FOREIGN KEY (hk_person_id) REFERENCES dv.h_people (hk_person_id),
    FOREIGN KEY (hk_group_id) REFERENCES dv.h_groups (hk_group_id)
) ORDER BY hk_l_owner_id;

CREATE TABLE IF NOT EXISTS dv.l_person_chat (
    hk_l_person_chat VARCHAR(64) NOT NULL,
    hk_person_id VARCHAR(64) NOT NULL,
    hk_msg_id VARCHAR(64) NOT NULL,
    source VARCHAR(32) NOT NULL,
    load_date TIMESTAMPTZ(6) NOT NULL,
    PRIMARY KEY (hk_l_person_chat) ENABLED,
    FOREIGN KEY (hk_person_id) REFERENCES dv.h_people (hk_person_id),
    FOREIGN KEY (hk_msg_id) REFERENCES dv.h_chats (hk_msg_id)
) ORDER BY hk_msg_id, hk_person_id;

-- hk_group_id joins logically to s_group_info, whose key has multiple versions.
CREATE TABLE IF NOT EXISTS dv.l_groups (
    hk_l_group_id VARCHAR(64) NOT NULL,
    hk_msg_id VARCHAR(64) NOT NULL,
    hk_group_id VARCHAR(64) NOT NULL,
    source VARCHAR(32) NOT NULL,
    load_date TIMESTAMPTZ(6) NOT NULL,
    PRIMARY KEY (hk_l_group_id) ENABLED,
    FOREIGN KEY (hk_msg_id) REFERENCES dv.h_chats (hk_msg_id)
) ORDER BY hk_msg_id;

CREATE TABLE IF NOT EXISTS dv.s_person_info (
    hk_person_id VARCHAR(64) NOT NULL,
    name VARCHAR(512),
    date_of_birthday DATE,
    country VARCHAR(256),
    phone VARCHAR(64),
    "e-mail" VARCHAR(320),
    source VARCHAR(32) NOT NULL,
    load_date TIMESTAMPTZ(6) NOT NULL,
    FOREIGN KEY (hk_person_id) REFERENCES dv.h_people (hk_person_id)
) ORDER BY hk_person_id, load_date;

CREATE TABLE IF NOT EXISTS dv.s_group_info (
    hk_group_id VARCHAR(64) NOT NULL,
    title VARCHAR(512),
    status VARCHAR(32),
    source VARCHAR(32) NOT NULL,
    load_date TIMESTAMPTZ(6) NOT NULL
) ORDER BY hk_group_id, load_date;

CREATE TABLE IF NOT EXISTS dv.s_chat_info (
    hk_msg_id VARCHAR(64) NOT NULL,
    text_msg VARCHAR(65000) NOT NULL,
    msg_from BIGINT NOT NULL,
    msg_to BIGINT NOT NULL,
    status VARCHAR(32),
    source VARCHAR(32) NOT NULL,
    FOREIGN KEY (hk_msg_id) REFERENCES dv.h_chats (hk_msg_id)
) ORDER BY hk_msg_id;

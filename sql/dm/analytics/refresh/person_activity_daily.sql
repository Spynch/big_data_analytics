INSERT INTO dm.person_activity_daily (
    activity_date, person_id, person_name,
    sent_count, received_count, active_group_count, refreshed_at
)
SELECT
    activity.activity_date,
    person.person_id,
    profile.name,
    activity.sent_count,
    activity.received_count,
    activity.active_group_count,
    CURRENT_TIMESTAMP
FROM (
    SELECT
        participation.activity_date,
        participation.person_id,
        COUNT(DISTINCT CASE WHEN participation.is_sender THEN participation.hk_msg_id END)
            AS sent_count,
        COUNT(DISTINCT CASE WHEN NOT participation.is_sender THEN participation.hk_msg_id END)
            AS received_count,
        COUNT(DISTINCT participation.hk_group_id) AS active_group_count
    FROM (
        SELECT
            CAST(chat.msg_time AS DATE) AS activity_date,
            CASE WHEN role.is_sender THEN info.msg_from ELSE info.msg_to END AS person_id,
            chat.hk_msg_id,
            message_group.hk_group_id,
            role.is_sender
        FROM dv.h_chats AS chat
        JOIN dv.s_chat_info AS info ON info.hk_msg_id = chat.hk_msg_id
        LEFT JOIN dv.l_groups AS message_group ON message_group.hk_msg_id = chat.hk_msg_id
        CROSS JOIN (SELECT TRUE AS is_sender UNION ALL SELECT FALSE) AS role
    ) AS participation
    GROUP BY participation.activity_date, participation.person_id
) AS activity
JOIN dv.h_people AS person ON person.person_id = activity.person_id
LEFT JOIN (
    SELECT
        hk_person_id,
        name,
        ROW_NUMBER() OVER (PARTITION BY hk_person_id ORDER BY load_date DESC) AS version_rank
    FROM dv.s_person_info
) AS profile ON profile.hk_person_id = person.hk_person_id AND profile.version_rank = 1;

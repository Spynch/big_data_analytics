INSERT INTO dm.group_activity_daily (
    activity_date, group_id, group_title,
    message_count, sender_count, recipient_count, participant_count, refreshed_at
)
SELECT
    activity.activity_date,
    groups.group_id,
    profile.title,
    activity.message_count,
    activity.sender_count,
    activity.recipient_count,
    activity.participant_count,
    CURRENT_TIMESTAMP
FROM (
    SELECT
        CAST(chat.msg_time AS DATE) AS activity_date,
        message_group.hk_group_id,
        COUNT(DISTINCT chat.hk_msg_id) AS message_count,
        COUNT(DISTINCT info.msg_from) AS sender_count,
        COUNT(DISTINCT info.msg_to) AS recipient_count,
        COUNT(DISTINCT CASE WHEN role.is_sender THEN info.msg_from ELSE info.msg_to END)
            AS participant_count
    FROM dv.h_chats AS chat
    JOIN dv.l_groups AS message_group ON message_group.hk_msg_id = chat.hk_msg_id
    JOIN dv.s_chat_info AS info ON info.hk_msg_id = chat.hk_msg_id
    CROSS JOIN (SELECT TRUE AS is_sender UNION ALL SELECT FALSE) AS role
    GROUP BY CAST(chat.msg_time AS DATE), message_group.hk_group_id
) AS activity
JOIN dv.h_groups AS groups ON groups.hk_group_id = activity.hk_group_id
LEFT JOIN (
    SELECT
        hk_group_id,
        title,
        ROW_NUMBER() OVER (PARTITION BY hk_group_id ORDER BY load_date DESC) AS version_rank
    FROM dv.s_group_info
) AS profile ON profile.hk_group_id = activity.hk_group_id AND profile.version_rank = 1;

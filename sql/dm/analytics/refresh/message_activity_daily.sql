INSERT INTO dm.message_activity_daily (
    activity_date, message_count, active_group_count,
    sender_count, participant_count, refreshed_at
)
SELECT
    CAST(chat.msg_time AS DATE) AS activity_date,
    COUNT(DISTINCT chat.hk_msg_id) AS message_count,
    COUNT(DISTINCT message_group.hk_group_id) AS active_group_count,
    COUNT(DISTINCT info.msg_from) AS sender_count,
    COUNT(DISTINCT CASE WHEN role.is_sender THEN info.msg_from ELSE info.msg_to END)
        AS participant_count,
    CURRENT_TIMESTAMP
FROM dv.h_chats AS chat
JOIN dv.s_chat_info AS info ON info.hk_msg_id = chat.hk_msg_id
LEFT JOIN dv.l_groups AS message_group ON message_group.hk_msg_id = chat.hk_msg_id
CROSS JOIN (SELECT TRUE AS is_sender UNION ALL SELECT FALSE) AS role
GROUP BY CAST(chat.msg_time AS DATE);

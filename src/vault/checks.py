"""Data Vault constraints that are checked explicitly during loading."""


class VaultQualityError(RuntimeError):
    def __init__(self, code: str, detail: str):
        self.code = code
        super().__init__(f"{code}: {detail}")


REFERENCES = (
    ("l_chat_owners", "hk_person_id", "h_people", "hk_person_id"),
    ("l_chat_owners", "hk_group_id", "h_groups", "hk_group_id"),
    ("l_person_chat", "hk_person_id", "h_people", "hk_person_id"),
    ("l_person_chat", "hk_msg_id", "h_chats", "hk_msg_id"),
    ("l_groups", "hk_msg_id", "h_chats", "hk_msg_id"),
    ("l_groups", "hk_group_id", "h_groups", "hk_group_id"),
    ("s_person_info", "hk_person_id", "h_people", "hk_person_id"),
    ("s_group_info", "hk_group_id", "h_groups", "hk_group_id"),
    ("s_chat_info", "hk_msg_id", "h_chats", "hk_msg_id"),
)

UNIQUE_KEYS = {
    "h_people": "person_id",
    "h_groups": "group_id",
    "h_chats": "msg_id",
    "l_chat_owners": "hk_person_id, hk_group_id",
    "l_person_chat": "hk_person_id, hk_msg_id",
    "l_groups": "hk_msg_id",
    "s_person_info": "hk_person_id, load_date",
    "s_group_info": "hk_group_id, load_date",
    "s_chat_info": "hk_msg_id",
}


def _require_empty(cursor, sql: str, code: str, detail: str) -> None:
    cursor.execute(sql)
    if cursor.fetchone() is not None:
        raise VaultQualityError(code, detail)


def _missing_description(cursor, hub: str, satellite: str, key: str) -> int:
    cursor.execute(f"""
        SELECT COUNT(*)
        FROM dv.{hub} h
        WHERE NOT EXISTS (SELECT 1 FROM dv.{satellite} s WHERE s.{key} = h.{key})
    """)
    return cursor.fetchone()[0]


def validate_vault(connection) -> dict[str, int]:
    """Validate visible Vault rows and report hubs with incomplete descriptions."""
    cursor = connection.cursor()
    for table, columns in UNIQUE_KEYS.items():
        _require_empty(
            cursor,
            f"SELECT 1 FROM dv.{table} GROUP BY {columns} HAVING COUNT(*) > 1 LIMIT 1",
            "DUPLICATE_KEY", f"dv.{table} ({columns})",
        )
    for child, child_key, parent, parent_key in REFERENCES:
        _require_empty(
            cursor, f"""
                SELECT 1 FROM dv.{child} c
                WHERE NOT EXISTS (
                    SELECT 1 FROM dv.{parent} p WHERE p.{parent_key} = c.{child_key}
                )
                LIMIT 1
            """,
            "UNRESOLVED_REFERENCE", f"dv.{child}.{child_key} -> dv.{parent}.{parent_key}",
        )
    for table in ("l_groups", "s_chat_info"):
        _require_empty(
            cursor, f"""
                SELECT 1 FROM dv.h_chats h
                WHERE NOT EXISTS (SELECT 1 FROM dv.{table} t WHERE t.hk_msg_id = h.hk_msg_id)
                LIMIT 1
            """,
            "MISSING_MESSAGE_DATA", f"dv.{table}",
        )
    for role in ("msg_from", "msg_to"):
        _require_empty(
            cursor, f"""
                SELECT 1 FROM dv.s_chat_info c
                WHERE NOT EXISTS (
                    SELECT 1 FROM dv.l_person_chat l
                    JOIN dv.h_people p ON p.hk_person_id = l.hk_person_id
                    WHERE l.hk_msg_id = c.hk_msg_id AND p.person_id = c.{role}
                )
                LIMIT 1
            """,
            "MISSING_PARTICIPANT", role,
        )
    return {
        "people_without_profile": _missing_description(
            cursor, "h_people", "s_person_info", "hk_person_id"
        ),
        "groups_without_description": _missing_description(
            cursor, "h_groups", "s_group_info", "hk_group_id"
        ),
    }

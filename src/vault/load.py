"""Publish one committed staging batch to the Vault in a single transaction."""

from dataclasses import dataclass
from datetime import datetime, timezone

from .checks import VaultQualityError, validate_vault
from .keys import RECORD_SOURCE, hash_key
from .staging import Chat, Group, Person, read_new_rows


@dataclass(frozen=True)
class VaultLoadResult:
    batch_id: str
    load_date: datetime
    files_loaded: int
    already_loaded: bool
    people_without_profile: int
    groups_without_description: int


def _execute(cursor, sql, *params):
    cursor.execute(sql, params, use_prepared_statements=True)


def _one(cursor, sql, *params):
    _execute(cursor, sql, *params)
    row = cursor.fetchone()
    return tuple(row) if row is not None else None


def _insert(cursor, table, columns, *values):
    parameters = ", ".join("?" for _ in values)
    _execute(cursor, f"INSERT INTO {table} ({columns}) VALUES ({parameters})", *values)


def _load_hubs(cursor, people, groups, chats, batch_id, load_date):
    person_ids = {person.person_id for person in people}
    person_ids.update(group.owner_id for group in groups)
    for chat in chats:
        person_ids.update((chat.msg_from, chat.msg_to))
    for person_id in sorted(person_ids):
        key = hash_key("person", person_id)
        if _one(cursor, "SELECT 1 FROM dv.h_people WHERE hk_person_id = ?", key) is None:
            _insert(cursor, "dv.h_people", "hk_person_id, person_id, source, load_date",
                    key, person_id, RECORD_SOURCE, load_date)

    group_dates = {chat.group_id: None for chat in chats}
    group_dates.update((group.group_id, group.created_date) for group in groups)
    for group_id, created_date in sorted(group_dates.items()):
        key = hash_key("group", group_id)
        existing = _one(cursor, "SELECT created_date FROM dv.h_groups WHERE hk_group_id = ?", key)
        if existing is None:
            _insert(cursor, "dv.h_groups", "hk_group_id, group_id, created_date, source, load_date",
                    key, group_id, created_date, RECORD_SOURCE, load_date)
        elif created_date is not None and existing[0] != created_date:
            if existing[0] is not None:
                raise VaultQualityError("GROUP_CREATED_DATE_CONFLICT", f"group_id={group_id}")
            _execute(cursor, "UPDATE dv.h_groups SET created_date = ? WHERE hk_group_id = ?",
                     created_date, key)
            _insert(cursor, "ops.dv_group_created_date_audit",
                    "hk_group_id, batch_id, load_date, previous_created_date, created_date",
                    key, batch_id, load_date, existing[0], created_date)

    for chat in chats:
        key = hash_key("message", chat.msg_id)
        existing = _one(cursor, "SELECT msg_time FROM dv.h_chats WHERE hk_msg_id = ?", key)
        if existing is None:
            _insert(cursor, "dv.h_chats", "hk_msg_id, msg_id, msg_time, source, load_date",
                    key, chat.msg_id, chat.msg_time, RECORD_SOURCE, load_date)
        elif existing[0] != chat.msg_time:
            raise VaultQualityError("MESSAGE_TIME_CONFLICT", f"msg_id={chat.msg_id}")


def _load_links(cursor, groups, chats, load_date):
    for group in groups:
        key = hash_key("chat_owner", group.owner_id, group.group_id)
        if _one(cursor, "SELECT 1 FROM dv.l_chat_owners WHERE hk_l_owner_id = ?", key) is None:
            _insert(cursor, "dv.l_chat_owners",
                    "hk_l_owner_id, hk_person_id, hk_group_id, source, load_date",
                    key, hash_key("person", group.owner_id), hash_key("group", group.group_id),
                    RECORD_SOURCE, load_date)

    for chat in chats:
        msg_key = hash_key("message", chat.msg_id)
        _execute(cursor, "SELECT hk_person_id FROM dv.l_person_chat WHERE hk_msg_id = ?", msg_key)
        current_people = {row[0] for row in cursor.fetchall()}
        for person_id in sorted({chat.msg_from, chat.msg_to}):
            person_key = hash_key("person", person_id)
            if person_key not in current_people:
                _insert(cursor, "dv.l_person_chat",
                        "hk_l_person_chat, hk_person_id, hk_msg_id, source, load_date",
                        hash_key("person_chat", person_id, chat.msg_id), person_key, msg_key,
                        RECORD_SOURCE, load_date)

        group_key = hash_key("group", chat.group_id)
        current_group = _one(cursor, "SELECT hk_group_id FROM dv.l_groups WHERE hk_msg_id = ?",
                             msg_key)
        if current_group is None:
            _insert(cursor, "dv.l_groups",
                    "hk_l_group_id, hk_msg_id, hk_group_id, source, load_date",
                    hash_key("message_group", chat.msg_id, chat.group_id), msg_key, group_key,
                    RECORD_SOURCE, load_date)
        elif current_group[0] != group_key:
            raise VaultQualityError("MESSAGE_GROUP_CONFLICT", f"msg_id={chat.msg_id}")


def _require_newer(load_date, previous_date, table, key):
    if load_date <= previous_date:
        raise VaultQualityError("OUT_OF_ORDER_VERSION", f"{table} key={key}")


def _append_version(cursor, table, key_column, key, attributes, values, load_date):
    previous = _one(cursor, f"""
        SELECT {attributes}, load_date FROM {table}
        WHERE {key_column} = ? ORDER BY load_date DESC LIMIT 1
    """, key)
    if previous is not None:
        if previous[:-1] == values:
            return
        _require_newer(load_date, previous[-1], table, key)
    _insert(cursor, table, f"{key_column}, {attributes}, source, load_date",
            key, *values, RECORD_SOURCE, load_date)


def _load_chat_satellite(cursor, chat, batch_id, load_date):
    key = hash_key("message", chat.msg_id)
    group_key = hash_key("group", chat.group_id)
    values = (chat.text_msg, chat.msg_from, chat.msg_to, None)
    current = _one(cursor, """
        SELECT text_msg, msg_from, msg_to, status FROM dv.s_chat_info WHERE hk_msg_id = ?
    """, key)
    latest = _one(cursor, """
        SELECT hk_group_id, load_date FROM ops.dv_chat_history
        WHERE hk_msg_id = ? ORDER BY load_date DESC LIMIT 1
    """, key)
    if latest is not None:
        if current == values and latest[0] == group_key:
            return
        _require_newer(load_date, latest[1], "dv.s_chat_info", key)
    if current is None:
        _insert(cursor, "dv.s_chat_info", "hk_msg_id, text_msg, msg_from, msg_to, status, source",
                key, *values, RECORD_SOURCE)
    elif current != values:
        _execute(cursor, """
            UPDATE dv.s_chat_info SET text_msg = ?, msg_from = ?, msg_to = ?, status = ?
            WHERE hk_msg_id = ?
        """, *values, key)
    _insert(cursor, "ops.dv_chat_history",
            "hk_msg_id, batch_id, load_date, hk_group_id, text_msg, msg_from, msg_to, status, source",
            key, batch_id, load_date, group_key, *values, RECORD_SOURCE)


def _load_satellites(cursor, people, groups, chats, batch_id, load_date):
    for person in people:
        _append_version(cursor, "dv.s_person_info", "hk_person_id",
                        hash_key("person", person.person_id),
                        'name, date_of_birthday, country, phone, "e-mail"', person[1:], load_date)
    for group in groups:
        _append_version(cursor, "dv.s_group_info", "hk_group_id", hash_key("group", group.group_id),
                        "title, status", (group.title, None), load_date)
    for chat in chats:
        _load_chat_satellite(cursor, chat, batch_id, load_date)


def pending_batches(connection) -> list[str]:
    """Return staged batches that are ready to apply, oldest first."""
    cursor = connection.cursor()
    cursor.execute("""
        SELECT b.batch_id FROM stg.load_batches b
        WHERE NOT EXISTS (SELECT 1 FROM ops.dv_batches d WHERE d.batch_id = b.batch_id)
        ORDER BY b.load_date, b.batch_id
    """, use_prepared_statements=False)
    return [batch_id for (batch_id,) in cursor.fetchall()]


def _check_file_dependencies(cursor, batch_id):
    dependency = _one(cursor, """
        SELECT f.original_batch_id
        FROM stg.source_files f
        JOIN stg.source_files original
          ON original.batch_id = f.original_batch_id
         AND original.file_name = f.file_name
         AND original.file_sha256 = f.file_sha256
        WHERE f.batch_id = ? AND f.status = 'DUPLICATE'
          AND original.accepted_count > 0
          AND NOT EXISTS (SELECT 1 FROM ops.dv_batches b WHERE b.batch_id = f.original_batch_id)
        ORDER BY f.original_batch_id
        LIMIT 1
    """, batch_id)
    if dependency is not None:
        raise VaultQualityError(
            "UNAPPLIED_ORIGINAL_BATCH", f"batch_id={batch_id}, original_batch_id={dependency[0]}"
        )


def load_vault(connection, batch_id: str) -> VaultLoadResult:
    """Load a staged batch using a dedicated Vertica connection with autocommit off."""
    if connection.autocommit:
        raise ValueError("load_vault requires autocommit=False")
    cursor = connection.cursor()
    files = set()
    try:
        cursor.execute(
            "SET SESSION CHARACTERISTICS AS TRANSACTION ISOLATION LEVEL READ COMMITTED",
            use_prepared_statements=False,
        )
        # Serialize the replay check, writes and validation across loader sessions.
        cursor.execute("LOCK TABLE ops.dv_batches IN EXCLUSIVE MODE", use_prepared_statements=False)
        staged = _one(cursor, "SELECT load_date FROM stg.load_batches WHERE batch_id = ?", batch_id)
        if staged is None:
            raise VaultQualityError("UNKNOWN_BATCH", batch_id)
        load_date = staged[0].astimezone(timezone.utc)
        replay = _one(cursor, "SELECT load_date FROM ops.dv_batches WHERE batch_id = ?", batch_id)
        if replay is not None and replay != staged:
            raise VaultQualityError("BATCH_LOAD_DATE_CHANGED", batch_id)

        if replay is None:
            _check_file_dependencies(cursor, batch_id)
            people = read_new_rows(cursor, batch_id, "people",
                                   "person_id, name, date_of_birthday, country, phone, email",
                                   Person, files)
            groups = read_new_rows(cursor, batch_id, "groups",
                                   "group_id, owner_id, title, created_date", Group, files)
            chats = read_new_rows(cursor, batch_id, "chats",
                                  "msg_id, msg_time, msg_from, msg_to, text_msg, msg_group_id",
                                  Chat, files)
            _load_hubs(cursor, people, groups, chats, batch_id, load_date)
            _load_links(cursor, groups, chats, load_date)
            _load_satellites(cursor, people, groups, chats, batch_id, load_date)

        coverage = validate_vault(connection)
        if replay is None:
            _insert(cursor, "ops.dv_batches", "batch_id, load_date", batch_id, load_date)
            for file_name, digest in sorted(files):
                _insert(cursor, "ops.dv_files", "file_name, file_sha256, batch_id",
                        file_name, digest, batch_id)
        connection.commit()
        return VaultLoadResult(batch_id, load_date, len(files), replay is not None, **coverage)
    except BaseException:
        connection.rollback()
        raise

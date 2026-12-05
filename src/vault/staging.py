"""Read accepted staging rows according to contracts/source_mapping.yaml."""

from datetime import date, datetime
from typing import NamedTuple

from .checks import VaultQualityError


class Person(NamedTuple):
    person_id: int
    name: str | None
    birthday: date | None
    country: str | None
    phone: str | None
    email: str | None


class Group(NamedTuple):
    group_id: int
    owner_id: int
    title: str | None
    created_date: datetime | None


class Chat(NamedTuple):
    msg_id: int
    msg_time: datetime
    msg_from: int
    msg_to: int
    text_msg: str
    group_id: int


def read_new_rows(cursor, batch_id, table, columns, row_type, files):
    cursor.execute(f"""
        SELECT s.file_name, s.file_sha256, {columns}
        FROM stg.{table} s
        WHERE s.batch_id = ?
          AND NOT EXISTS (
              SELECT 1 FROM ops.dv_files f
              WHERE f.file_name = s.file_name AND f.file_sha256 = s.file_sha256
          )
        ORDER BY s.file_name, s.file_sha256, s.record_number
    """, (batch_id,), use_prepared_statements=True)
    records = {}
    for file_name, digest, *values in cursor.fetchall():
        record = row_type(*values)
        business_id = record[0]
        if records.setdefault(business_id, record) != record:
            raise VaultQualityError("CONFLICTING_STAGED_ROWS", f"stg.{table} ID {business_id}")
        files.add((file_name, digest))
    return records.values()

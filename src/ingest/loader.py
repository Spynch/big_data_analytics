"""Persist a staging batch and its intake audit in one Vertica transaction."""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime, timezone

from .csv_parser import SOURCES, ParsedFile


RECORD_SOURCE = "social_network"
RESULT_COLUMNS = """
    file_name, file_sha256, status, accepted_count, rejected_count,
    duplicate_count, wrapped_count, rejection_reason, original_batch_id
"""


@dataclass(frozen=True)
class FileResult:
    file_name: str
    file_sha256: str
    status: str
    accepted_count: int
    rejected_count: int
    duplicate_count: int
    wrapped_count: int
    rejection_reason: str | None = None
    original_batch_id: str | None = None


def _insert_records(cursor, batch_id: str, file: ParsedFile) -> None:
    audit_rows = []
    accepted_rows = []
    for record in file.records:
        key = (batch_id, file.file_name, file.file_sha256, record.record_number)
        audit_rows.append((*key, record.line_number, file.received_at,
                           record.status, record.reason, record.was_wrapped))
        if record.status == "ACCEPTED":
            accepted_rows.append((*key, *record.values))

    if audit_rows:
        cursor.executemany("""
            INSERT INTO stg.source_records (
                batch_id, file_name, file_sha256, record_number, line_number,
                received_at, outcome, rejection_reason, was_wrapped
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, audit_rows, use_prepared_statements=True)
    if accepted_rows:
        source = SOURCES[file.file_name]
        columns = ["batch_id", "file_name", "file_sha256", "record_number"]
        columns.extend(column for _, column, _ in source.fields)
        if file.file_name == "chats.csv":
            columns.append("msg_time_raw")
        cursor.executemany(
            f"INSERT INTO {source.table} ({', '.join(columns)}) "
            f"VALUES ({', '.join(['?'] * len(columns))})",
            accepted_rows,
            use_prepared_statements=True,
        )


def _load_file(cursor, batch_id: str, file: ParsedFile) -> FileResult:
    cursor.execute("""
        SELECT batch_id, accepted_count + rejected_count + duplicate_count, wrapped_count
        FROM stg.source_files
        WHERE record_source = ? AND file_name = ? AND file_sha256 = ? AND status = 'LOADED'
        """, (RECORD_SOURCE, file.file_name, file.file_sha256), use_prepared_statements=True)
    original = cursor.fetchone()
    if original is not None:
        original_batch_id, total_count, wrapped_count = original
        result = FileResult(file.file_name, file.file_sha256, "DUPLICATE", 0, 0,
                            total_count, wrapped_count, original_batch_id=original_batch_id)
        cursor.execute("""
            INSERT INTO stg.source_records (
                batch_id, file_name, file_sha256, record_number, line_number,
                received_at, outcome, was_wrapped
            )
            SELECT ?::VARCHAR(36), file_name, file_sha256, record_number, line_number,
                   ?::TIMESTAMPTZ(6), 'DUPLICATE', was_wrapped
            FROM stg.source_records
            WHERE batch_id = ? AND file_name = ? AND file_sha256 = ?
            """, (batch_id, file.received_at, original_batch_id, file.file_name, file.file_sha256),
            use_prepared_statements=True)
    else:
        accepted, rejected, duplicates = file.counts()
        result = FileResult(
            file.file_name, file.file_sha256, "LOADED" if file.error is None else "REJECTED",
            accepted, rejected, duplicates, sum(record.was_wrapped for record in file.records),
            file.error,
        )
        _insert_records(cursor, batch_id, file)

    cursor.execute(f"""
        INSERT INTO stg.source_files (batch_id, record_source, received_at, {RESULT_COLUMNS})
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (batch_id, RECORD_SOURCE, file.received_at, result.file_name, result.file_sha256,
              result.status, result.accepted_count, result.rejected_count, result.duplicate_count,
              result.wrapped_count, result.rejection_reason, result.original_batch_id),
        use_prepared_statements=True)
    return result


def load_batch(connection, files: Iterable[ParsedFile], *, batch_id: str) -> list[FileResult]:
    """Use a dedicated non-autocommit connection and a stable batch ID for retries."""
    if not batch_id.strip() or len(batch_id.encode("utf-8")) > 36:
        raise ValueError("batch_id must be nonempty and fit VARCHAR(36)")
    ordered = sorted(files, key=lambda file: file.file_name)
    if len({file.file_name for file in ordered}) != len(ordered):
        raise ValueError("a batch may contain each source file name only once")
    if connection.autocommit:
        raise ValueError("staging requires autocommit=False")

    cursor = connection.cursor()
    try:
        cursor.execute(
            "SET SESSION CHARACTERISTICS AS TRANSACTION ISOLATION LEVEL READ COMMITTED",
            use_prepared_statements=False,
        )
        # Serialize the replay lookup with insertion, including across different batch IDs.
        cursor.execute("LOCK TABLE stg.load_batches IN EXCLUSIVE MODE", use_prepared_statements=False)
        cursor.execute("SELECT batch_id FROM stg.load_batches WHERE batch_id = ?",
                       (batch_id,), use_prepared_statements=True)
        if cursor.fetchone() is not None:
            cursor.execute(f"""
                SELECT {RESULT_COLUMNS}
                FROM stg.source_files WHERE batch_id = ? ORDER BY file_name
                """, (batch_id,), use_prepared_statements=True)
            results = [FileResult(*row) for row in cursor.fetchall()]
            existing = [(result.file_name, result.file_sha256) for result in results]
            requested = [(file.file_name, file.file_sha256) for file in ordered]
            if existing != requested:
                raise ValueError(f"different files already registered for batch {batch_id}")
        else:
            cursor.execute("INSERT INTO stg.load_batches (batch_id, load_date) VALUES (?, ?)",
                           (batch_id, datetime.now(timezone.utc)), use_prepared_statements=True)
            results = [_load_file(cursor, batch_id, file) for file in ordered]
        connection.commit()
        return results
    except BaseException:
        connection.rollback()
        raise

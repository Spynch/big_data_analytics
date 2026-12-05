"""Read and validate the three social-network CSV feeds."""

import csv
import hashlib
import io
import re
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime, timezone
from functools import partial
from pathlib import Path


Value = int | str | date | datetime | None
MAX_BIGINT = 2**63 - 1
DATE_PATTERN = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
TIMESTAMP_PATTERN = re.compile(
    r"(?P<seconds>[0-9]{4}-[0-9]{2}-[0-9]{2} [0-9]{2}:[0-9]{2}:[0-9]{2})"
    r"(?:\.(?P<fraction>[0-9]{1,9}))?"
)


def _identifier(value: str) -> int:
    value = value.strip()
    if not re.fullmatch(r"[0-9]+", value):
        raise ValueError("expected an unsigned ASCII decimal identifier")
    digits = value.lstrip("0") or "0"
    if len(digits) > 19 or int(digits) > MAX_BIGINT:
        raise ValueError("identifier exceeds BIGINT")
    return int(digits)


def _date(value: str) -> date | None:
    if value == "":
        return None
    if not DATE_PATTERN.fullmatch(value):
        raise ValueError("expected a date in YYYY-MM-DD format")
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise ValueError("invalid calendar date") from None


def _timestamp(value: str, *, message: bool = False) -> datetime | None:
    if value == "" and not message:
        return None
    match = TIMESTAMP_PATTERN.fullmatch(value)
    if match is None:
        raise ValueError("expected a timestamp in YYYY-MM-DD HH:MM:SS[.fraction] format")
    fraction = match["fraction"] or ""
    if not message and len(fraction) > 6:
        raise ValueError("expected at most six fractional digits")
    try:
        return datetime.fromisoformat(match["seconds"]).replace(
            microsecond=int(fraction[:6].ljust(6, "0"))
        )
    except ValueError:
        raise ValueError("invalid calendar date or time") from None


def _text(value: str, *, width: int, nullable: bool = True) -> str | None:
    if len(value.encode("utf-8")) > width:
        raise ValueError(f"value exceeds {width} UTF-8 bytes")
    return None if nullable and value == "" else value


@dataclass(frozen=True)
class Source:
    table: str
    fields: tuple[tuple[str, str, Callable[[str], Value]], ...]


SOURCES = {
    "people.csv": Source(
        "stg.people",
        (
            ("id", "person_id", _identifier),
            ("name", "name", partial(_text, width=512)),
            ("registration_date", "registration_date", _timestamp),
            ("country", "country", partial(_text, width=256)),
            ("date_of_birthday", "date_of_birthday", _date),
            ("phone", "phone", partial(_text, width=64)),
            ("e-mail", "email", partial(_text, width=320)),
        ),
    ),
    "groups.csv": Source(
        'stg."groups"',
        (
            ("id", "group_id", _identifier),
            ("owner_id", "owner_id", _identifier),
            ("group_name", "title", partial(_text, width=512)),
            ("created_date", "created_date", _timestamp),
        ),
    ),
    "chats.csv": Source(
        "stg.chats",
        (
            ("msg_id", "msg_id", _identifier),
            ("msg_time", "msg_time", partial(_timestamp, message=True)),
            ("msg_from", "msg_from", _identifier),
            ("msg_to", "msg_to", _identifier),
            ("text_message", "text_msg", partial(_text, width=65000, nullable=False)),
            ("msg_group_id", "msg_group_id", _identifier),
        ),
    ),
}


@dataclass(frozen=True)
class ParsedRecord:
    record_number: int
    line_number: int
    status: str
    was_wrapped: bool
    reason: str | None = None
    values: tuple[Value, ...] = ()


@dataclass(frozen=True)
class ParsedFile:
    file_name: str
    file_sha256: str
    received_at: datetime
    records: tuple[ParsedRecord, ...] = ()
    error: str | None = None

    def counts(self) -> tuple[int, int, int]:
        statuses = Counter(record.status for record in self.records)
        return statuses["ACCEPTED"], statuses["REJECTED"], statuses["DUPLICATE"]


def discover_files(source_dir: Path) -> list[Path]:
    """Return known CSVs currently present in the input directory."""
    if not source_dir.is_dir():
        raise NotADirectoryError(source_dir)
    return [source_dir / name for name in SOURCES if (source_dir / name).is_file()]


def _parse_values(file_name: str, fields: list[str], was_wrapped: bool) -> tuple[Value, ...]:
    if was_wrapped:
        try:
            unwrapped = list(csv.reader(io.StringIO(fields[0], newline=""), strict=True))
        except csv.Error as exc:
            raise ValueError(f"invalid wrapped CSV: {exc}") from exc
        if len(unwrapped) != 1:
            raise ValueError("the wrapped field must contain one CSV record")
        fields = unwrapped[0]

    columns = SOURCES[file_name].fields
    if len(fields) != len(columns):
        raise ValueError(f"expected {len(columns)} fields, got {len(fields)}")
    values: list[Value] = []
    for (name, _, convert), field in zip(columns, fields):
        try:
            values.append(convert(field))
        except ValueError as exc:
            raise ValueError(f"{name}: {exc}") from exc
    if file_name == "chats.csv":
        values.append(fields[1])  # Keep the original timestamp, including nanoseconds.
    return tuple(values)


def parse_file(path: Path) -> ParsedFile:
    """Hash and parse a single immutable snapshot of the file's bytes."""
    file_name = path.name
    if file_name not in SOURCES:
        raise ValueError(f"unknown source: {file_name}")
    raw = path.read_bytes()
    sha256 = hashlib.sha256(raw).hexdigest()
    received_at = datetime.now(timezone.utc)
    try:
        source_text = raw.decode("cp1251")
    except UnicodeDecodeError as exc:
        return ParsedFile(file_name, sha256, received_at, error=f"invalid Windows-1251 at byte {exc.start + 1}")

    reader = csv.reader(io.StringIO(source_text, newline=""), strict=True)
    line_number = 1
    records: list[ParsedRecord] = []
    accepted_by_id: dict[Value, tuple[int, tuple[Value, ...]]] = {}
    try:
        expected = [name for name, _, _ in SOURCES[file_name].fields]
        if next(reader, None) != expected:
            return ParsedFile(file_name, sha256, received_at, error=f"expected header: {','.join(expected)}")
        while True:
            line_number = reader.line_num + 1
            fields = next(reader, None)
            if fields is None:
                break
            number = len(records) + 1
            was_wrapped = file_name == "chats.csv" and len(fields) == 1
            try:
                values = _parse_values(file_name, fields, was_wrapped)
            except ValueError as exc:
                records.append(ParsedRecord(number, line_number, "REJECTED", was_wrapped, str(exc)))
                continue
            previous = accepted_by_id.get(values[0])
            if previous is not None:
                previous_number, previous_values = previous
                outcome, reason = (
                    ("DUPLICATE", f"same values as record {previous_number}")
                    if previous_values == values
                    else ("REJECTED", f"conflicting values for the same ID as record {previous_number}")
                )
                records.append(ParsedRecord(number, line_number, outcome, was_wrapped, reason))
                continue
            accepted_by_id[values[0]] = (number, values)
            records.append(ParsedRecord(number, line_number, "ACCEPTED", was_wrapped, values=values))
    except csv.Error as exc:
        # A broken outer CSV can make the boundaries of subsequent records ambiguous.
        return ParsedFile(file_name, sha256, received_at, error=f"CSV syntax at line {line_number}: {exc}")

    return ParsedFile(file_name, sha256, received_at, tuple(records))

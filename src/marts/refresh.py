"""Publish the daily analytics tables from a validated Data Vault."""

from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from vertica_python.vertica.connection import Connection

_SQL_DIR = Path(__file__).resolve().parents[2] / "sql" / "dm" / "analytics" / "refresh"
_TABLES = (
    "group_activity_daily",
    "person_activity_daily",
    "message_activity_daily",
)


def refresh_analytics(connection: "Connection") -> None:
    """Replace all three marts using an idle connection with autocommit off."""
    if connection.autocommit:
        raise ValueError("Analytics refresh requires a connection with autocommit disabled")

    inserts = [
        (table, (_SQL_DIR / f"{table}.sql").read_text(encoding="utf-8"))
        for table in _TABLES
    ]

    try:
        with connection.cursor() as cursor:
            cursor.execute("START TRANSACTION ISOLATION LEVEL SERIALIZABLE")
            for table, insert_sql in inserts:
                cursor.execute(f"DELETE FROM dm.{table}")
                cursor.execute(insert_sql)
        connection.commit()
    except BaseException:
        if not connection.closed():
            connection.rollback()
        raise

import argparse
import os
import sys
from contextlib import closing
from pathlib import Path

import vertica_python


PROJECT_ROOT = Path(__file__).resolve().parents[2]
LAYERS = ("stg", "dv", "ops", "dm/analytics", "dm/system")
LOADER_AUDIT = ("airflow_published_batches", "dv_batches", "dv_files", "dv_group_created_date_audit", "dv_chat_history")
MONITOR_AUDIT = ("monitor_poll_state", "monitor_schedule_snapshot", "monitor_execution_snapshot")
ANALYTICS = ("group_activity_daily", "person_activity_daily", "message_activity_daily")
SYSTEM_MARTS = ("sys_schedule_audit", "sys_execution_status")
ACCOUNTS = {
    "social_loader": "VERTICA_LOADER_PASSWORD",
    "social_monitor": "VERTICA_MONITOR_PASSWORD",
    "social_reader": "VERTICA_READER_PASSWORD",
}


def connect(*, user=None, password=None):
    return vertica_python.connect(
        host=os.environ["VERTICA_HOST"],
        port=int(os.environ["VERTICA_PORT"]),
        database=os.environ["VERTICA_DATABASE"],
        user=user if user is not None else os.environ["VERTICA_USER"],
        password=password if password is not None else os.environ["VERTICA_PASSWORD"],
        connection_timeout=10,
        tlsmode="disable",
    )


def apply_sql(connection, path):
    with closing(connection.cursor()) as cursor:
        cursor.execute(path.read_text(encoding="utf-8-sig"))
        while True:
            if cursor.description is not None:
                for row in cursor.iterate():
                    print(*row, sep="\t")
            if not cursor.nextset():
                break
    connection.commit()
    print(f"Applied {path}")


def grant_objects(cursor):
    cursor.execute("SELECT table_schema, table_name FROM v_catalog.tables WHERE table_schema IN ('ops', 'dm')")
    tables = {tuple(row) for row in cursor.fetchall()}
    for schema, names, user in (
        ("ops", LOADER_AUDIT, "social_loader"),
        ("ops", MONITOR_AUDIT, "social_monitor"),
        ("dm", ANALYTICS, "social_loader"),
        ("dm", SYSTEM_MARTS, "social_monitor"),
    ):
        for name in names:
            if (schema, name) in tables:
                cursor.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON {schema}.{name} TO {user}")

    cursor.execute("SELECT table_name FROM v_catalog.views WHERE table_schema = 'dm'")
    views = {name for (name,) in cursor.fetchall()}
    for name in SYSTEM_MARTS:
        if name in views:
            cursor.execute(f"GRANT SELECT ON dm.{name} TO social_monitor")
    cursor.execute("GRANT SELECT ON ALL TABLES IN SCHEMA dm TO social_reader")


def bootstrap(connection):
    sql_paths = sorted((PROJECT_ROOT / "sql/infra").glob("*.sql"))
    for path in sql_paths:
        apply_sql(connection, path)
    with closing(connection.cursor()) as cursor:
        cursor.execute("SELECT user_name FROM v_catalog.users")
        existing = {name for (name,) in cursor.fetchall()}
        for user, variable in ACCOUNTS.items():
            password = os.environ[variable].replace("\\", "\\\\").replace("'", "''")
            action = "ALTER" if user in existing else "CREATE"
            try:
                cursor.execute(f"{action} USER {user} IDENTIFIED BY E'{password}'")
            except vertica_python.errors.QueryError as error:
                # Vertica rejects assigning the current password again.
                if user not in existing or str(error.error_code) != "2301":
                    raise RuntimeError(f"Vertica rejected credentials for {user} (error {error.error_code})") from None

        for schema in ("stg", "dv"):
            cursor.execute(f"GRANT USAGE, SELECT, INSERT, UPDATE, DELETE ON SCHEMA {schema} TO social_loader")
        cursor.execute("GRANT USAGE ON SCHEMA ops TO social_loader, social_monitor")
        cursor.execute("REVOKE SELECT, INSERT, UPDATE, DELETE ON SCHEMA ops FROM social_loader, social_monitor")
        cursor.execute("GRANT USAGE ON SCHEMA dm TO social_loader, social_monitor")
        cursor.execute("GRANT USAGE, SELECT ON SCHEMA dm TO social_reader")
        grant_objects(cursor)
    connection.commit()
    print("Vertica schemas and application accounts are ready.")


def apply_layers(connection, paths):
    if not paths:
        paths = [path for layer in LAYERS for path in sorted((PROJECT_ROOT / "sql" / layer).glob("*.sql"))]
    if not paths:
        raise RuntimeError("No project SQL files found")
    for path in paths:
        apply_sql(connection, path)
    with closing(connection.cursor()) as cursor:
        grant_objects(cursor)
    connection.commit()


def check(connection):
    with closing(connection.cursor()) as cursor:
        cursor.execute("SELECT version(), current_database()")
        print(*cursor.fetchone(), sep=" | ")
        cursor.execute("SELECT schema_name FROM v_catalog.schemata WHERE schema_name IN ('stg','dv','ops','dm')")
        schemas = {name for (name,) in cursor.fetchall()}
        if schemas != set(("stg", "dv", "ops", "dm")):
            raise RuntimeError(f"Unexpected schema list: {sorted(schemas)}")

    for user, variable in ACCOUNTS.items():
        with connect(user=user, password=os.environ[variable]) as session:
            cursor = session.cursor()
            cursor.execute("SELECT current_user")
            print(f"Connected as {cursor.fetchone()[0]}")


def monitor_health(connection):
    with closing(connection.cursor()) as cursor:
        cursor.execute("""
            SELECT DATEDIFF('second', last_poll_at, STATEMENT_TIMESTAMP()) < stale_after_seconds
            FROM ops.monitor_poll_state WHERE singleton = 1
        """)
        row = cursor.fetchone()
        if not row or not row[0]:
            raise RuntimeError("The monitor has no recent poll in Vertica")


def main():
    parser = argparse.ArgumentParser()
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("bootstrap")
    commands.add_parser("check")
    commands.add_parser("monitor-health")
    commands.add_parser("apply").add_argument("paths", nargs="*", type=Path)
    args = parser.parse_args()
    try:
        with connect() as connection:
            if args.command == "bootstrap":
                bootstrap(connection)
            elif args.command == "check":
                check(connection)
            elif args.command == "monitor-health":
                monitor_health(connection)
            else:
                apply_layers(connection, args.paths)
    except (vertica_python.errors.Error, OSError, RuntimeError) as error:
        sys.exit(str(error))


if __name__ == "__main__":
    main()

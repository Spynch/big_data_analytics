"""Scheduled staging, Data Vault load and publication."""

import logging
import os
from datetime import timedelta
from hashlib import file_digest
from pathlib import Path
from uuid import NAMESPACE_URL, uuid5

import pendulum
from airflow.sdk import dag, get_current_context, task
from airflow.sdk.exceptions import AirflowFailException, AirflowSkipException
from airflow.timetables.trigger import CronTriggerTimetable

from scripts.infra.db import connect
from src.ingest import discover_files as csv_files
from src.ingest import load_batch, parse_file
from src.marts import refresh_analytics as publish_analytics
from src.vault import load_vault as apply_vault
from src.vault import validate_vault as check_vault


LOG = logging.getLogger(__name__)
TIMEZONE = "Europe/Moscow"
SCHEDULE = CronTriggerTimetable("*/15 * * * *", timezone=TIMEZONE)
SOURCE_DIR = Path(os.getenv("SOURCE_DIR", Path(__file__).resolve().parents[1] / "task"))


def _unpublished_batches(connection):
    cursor = connection.cursor()
    cursor.execute("""
        SELECT b.batch_id
        FROM stg.load_batches b
        WHERE EXISTS (
            SELECT 1 FROM stg.source_files f
            WHERE f.batch_id = b.batch_id AND f.status = 'LOADED' AND f.accepted_count > 0
        )
        AND NOT EXISTS (
            SELECT 1 FROM ops.airflow_published_batches p WHERE p.batch_id = b.batch_id
        )
        ORDER BY b.load_date, b.batch_id
    """)
    return [batch_id for (batch_id,) in cursor.fetchall()]


def _parse_manifest(files):
    for file in files:
        parsed = parse_file(SOURCE_DIR / file["name"])
        if parsed.file_sha256 != file["sha256"]:
            raise AirflowFailException(f"Source file changed during this run: {parsed.file_name}")
        yield parsed


@dag(
    dag_id="social_network_load",
    schedule=SCHEDULE,
    start_date=pendulum.datetime(2026, 12, 5, tz=TIMEZONE),
    catchup=False,
    max_active_runs=1,
    is_paused_upon_creation=False,
    # REST DAG details expose the DAG timezone, which can be UTC after serialization.
    # Publish the trigger's own settings in the serialized DAG definition.
    params={
        "schedule_audit": {
            "timetable": type(SCHEDULE).__name__,
            "timezone": SCHEDULE.serialize()["timezone"],
        },
    },
    default_args={
        "retries": 2,
        "retry_delay": timedelta(seconds=30),
        "execution_timeout": timedelta(minutes=10),
    },
)
def social_network_load():
    @task
    def discover_files():
        with connect() as connection:
            cursor = connection.cursor()
            cursor.execute("""
                SELECT DISTINCT file_name, file_sha256 FROM stg.source_files
                WHERE record_source = 'social_network'
            """)
            known = {tuple(row) for row in cursor.fetchall()}
            pending = _unpublished_batches(connection)
        files = []
        for path in csv_files(SOURCE_DIR):
            with path.open("rb") as source:
                digest = file_digest(source, "sha256").hexdigest()
            if (path.name, digest) not in known:
                files.append({"name": path.name, "sha256": digest})
        if not files and not pending:
            raise AirflowSkipException("No new source files or unpublished staging batches.")
        return files

    @task
    def parse_and_validate(files):
        for parsed in _parse_manifest(files):
            accepted, rejected, duplicates = parsed.counts()
            LOG.info(
                "%s: accepted=%s rejected=%s duplicates=%s file_rejected=%s",
                parsed.file_name, accepted, rejected, duplicates, parsed.error is not None,
            )
        # Return file names and checksums only. The worker revalidates the bytes before staging.
        return files

    @task
    def load_staging(files):
        with connect() as connection:
            if files:
                context = get_current_context()
                run_id = context["run_id"]
                batch_id = str(uuid5(NAMESPACE_URL, f"social_network_load/{run_id}"))
                results = load_batch(connection, _parse_manifest(files), batch_id=batch_id)
            else:
                results = []
            pending = _unpublished_batches(connection)
        if not pending:
            if any(file.status == "REJECTED" or file.rejected_count for file in results):
                raise AirflowFailException("New source files contain no accepted records.")
            raise AirflowSkipException("No staged data needs publication.")
        return pending

    @task
    def load_vault(batches):
        # Publish all Vault layers together, including the load audit, for each staging batch.
        for batch_id in batches:
            with connect() as connection:
                apply_vault(connection, batch_id)
        return batches

    @task
    def validate_vault(batches):
        with connect() as connection:
            LOG.info("Vault coverage: %s", check_vault(connection))
        return batches

    @task
    def refresh_analytics(batches):
        with connect() as connection:
            publish_analytics(connection)
            cursor = connection.cursor()
            cursor.executemany("""
                INSERT INTO ops.airflow_published_batches (batch_id, published_at)
                SELECT ?::VARCHAR(36), STATEMENT_TIMESTAMP()
                WHERE NOT EXISTS (
                    SELECT 1 FROM ops.airflow_published_batches WHERE batch_id = ?
                )
                """, [(batch, batch) for batch in batches], use_prepared_statements=True)
            connection.commit()

    files = discover_files()
    parsed = parse_and_validate(files)
    staged = load_staging(parsed)
    loaded = load_vault(staged)
    checked = validate_vault(loaded)
    refresh_analytics(checked)


social_network_load()

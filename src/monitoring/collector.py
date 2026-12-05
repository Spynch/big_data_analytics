"""Publish complete Airflow observations atomically in Vertica."""

import logging
from datetime import UTC, datetime, timedelta

import requests

from scripts.infra.db import connect

from .audit import execution_rows, import_error_for, schedule_rows
from .registry import utc_datetime


LOG = logging.getLogger(__name__)
STATE = "ops.monitor_poll_state"
SCHEDULE = "ops.monitor_schedule_snapshot"
EXECUTION = "ops.monitor_execution_snapshot"


def _poll_state(cursor):
    cursor.execute(f"SELECT first_success_at, last_poll_at FROM {STATE} WHERE singleton = 1")
    row = cursor.fetchone()
    return (utc_datetime(row[0]), utc_datetime(row[1])) if row else (None, None)


def _replace(cursor, table, rows):
    cursor.execute(f"DELETE FROM {table}")
    if rows:
        columns = ", ".join(rows[0].keys())
        markers = ", ".join("?" for _ in rows[0])
        cursor.executemany(
            f"INSERT INTO {table} ({columns}) VALUES ({markers})",
            [tuple(row.values()) for row in rows],
            use_prepared_statements=True,
        )


def _publish(now, success, stale_seconds, schedules, executions=None):
    with connect() as connection:
        cursor = connection.cursor()
        try:
            cursor.execute(f"LOCK TABLE {STATE} IN EXCLUSIVE MODE")
            first_success_at, last_poll_at = _poll_state(cursor)
            if last_poll_at is not None and last_poll_at >= now:
                connection.rollback()
                return
            if success:
                first_success_at = first_success_at or now
                _replace(cursor, SCHEDULE, schedules)
                _replace(cursor, EXECUTION, executions)
            elif first_success_at is None:
                _replace(cursor, SCHEDULE, schedules)
            _replace(cursor, STATE, [{
                "singleton": 1,
                "first_success_at": first_success_at,
                "last_poll_at": now,
                "poll_succeeded": success,
                "stale_after_seconds": stale_seconds,
            }])
            connection.commit()
        except BaseException:
            connection.rollback()
            raise


def _snapshot(api, jobs, since, first_success_at, now, public_url):
    dags = api.dags()
    errors = api.import_errors()
    schedules, executions = [], []
    for job in jobs.values():
        dag = dags.get(job.dag_id)
        import_error = import_error_for(job, dag, errors)
        tasks = {}
        if dag is not None and not dag["is_stale"] and not import_error:
            dag = api.dag_details(job.dag_id)
            tasks = api.tasks(job.dag_id)
        runs, instances = api.runs_and_instances(job.dag_id, since)
        schedules.extend(schedule_rows(job, now, dag=dag, tasks=tasks, import_error=import_error))
        executions.extend(
            execution_rows(job, api, runs, instances, since, first_success_at, now, public_url),
        )
    return schedules, executions


def collect_once(api, jobs, public_url, lookback_seconds, stale_seconds):
    now = datetime.now(UTC)
    with connect() as connection:
        first_success_at, _ = _poll_state(connection.cursor())
    since = now - timedelta(seconds=lookback_seconds)
    try:
        schedules, executions = _snapshot(api, jobs, since, first_success_at, now, public_url)
    except (requests.RequestException, ValueError, KeyError, TypeError) as error:
        response = getattr(error, "response", None)
        failure = f"HTTP {response.status_code}" if response is not None else type(error).__name__
        LOG.warning("Airflow poll failed (%s). Keeping previous observations.", failure)
        fallback = [
            row for job in jobs.values() for row in schedule_rows(job, now, observed=False)
        ]
        _publish(now, False, stale_seconds, fallback)
        return False
    _publish(now, True, stale_seconds, schedules, executions)
    LOG.info("Observed %d schedule rows and %d execution rows.", len(schedules), len(executions))
    return True

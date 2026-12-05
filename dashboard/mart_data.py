import os
from contextlib import contextmanager

import pandas as pd
import streamlit as st
import vertica_python
from vertica_python import errors


EXECUTION_LIMIT = 500


class VerticaUnavailable(RuntimeError):
    pass


class MartUnavailable(RuntimeError):
    pass


@contextmanager
def _read_cursor(*, consistent_snapshot=False):
    try:
        connection = vertica_python.connect(
            host=os.getenv("VERTICA_HOST", "127.0.0.1"),
            port=int(os.getenv("VERTICA_PORT", "5433")),
            database=os.getenv("VERTICA_DATABASE", "social_network"),
            user=os.environ["VERTICA_USER"],
            password=os.environ["VERTICA_PASSWORD"],
            connection_timeout=5,
            read_timeout=10,
        )
    except (errors.Error, OSError, KeyError, ValueError) as exc:
        raise VerticaUnavailable from exc

    try:
        with connection:
            cursor = connection.cursor()
            if consistent_snapshot:
                cursor.execute("BEGIN ISOLATION LEVEL SERIALIZABLE READ ONLY")
            yield cursor
    except (errors.ConnectionError, errors.TimedOutError, OSError) as exc:
        raise VerticaUnavailable from exc
    except errors.Error as exc:
        raise MartUnavailable from exc


def _frame(cursor, query, params=None):
    cursor.execute(query, params)
    return pd.DataFrame.from_records(
        cursor.fetchall(), columns=[column.name for column in cursor.description]
    )


@st.cache_data(ttl=30, max_entries=1, show_spinner=False)
def analytics_range():
    with _read_cursor() as cursor:
        cursor.execute("SELECT MIN(activity_date), MAX(activity_date) FROM dm.message_activity_daily")
        return tuple(cursor.fetchone())


@st.cache_data(ttl=30, max_entries=16, show_spinner=False)
def analytics_rows(first, last):
    with _read_cursor(consistent_snapshot=True) as cursor:
        days = _frame(
            cursor,
            """
            SELECT activity_date, message_count, active_group_count AS group_count,
                   sender_count, participant_count
            FROM dm.message_activity_daily
            WHERE activity_date BETWEEN %s AND %s
            ORDER BY activity_date
            """,
            (first, last),
        )
        groups = _frame(
            cursor,
            """
            SELECT activity_date, group_id, group_title, message_count,
                   sender_count, recipient_count, participant_count
            FROM dm.group_activity_daily
            WHERE activity_date BETWEEN %s AND %s
            ORDER BY activity_date DESC, message_count DESC, group_id
            """,
            (first, last),
        )
        people = _frame(
            cursor,
            """
            SELECT activity_date, person_id, person_name, sent_count, received_count,
                   active_group_count AS group_count
            FROM dm.person_activity_daily
            WHERE activity_date BETWEEN %s AND %s
            ORDER BY activity_date DESC, sent_count + received_count DESC, person_id
            """,
            (first, last),
        )
        cursor.execute("SELECT MAX(refreshed_at) FROM dm.message_activity_daily")
        refreshed_at = cursor.fetchone()[0]
    return days, groups, people, refreshed_at


@st.cache_data(ttl=30, max_entries=1, show_spinner=False)
def schedule_rows():
    with _read_cursor() as cursor:
        return _frame(
            cursor,
            """
            SELECT dag_id, task_id, status, expected_cron, actual_cron, expected_timezone,
                   actual_timezone, expected_enabled, actual_is_paused, dag_exists, task_exists,
                   dependencies_match, expected_cron_valid, actual_cron_valid, settings_match,
                   NULLIF(import_error, '') IS NOT NULL AS has_import_error,
                   next_expected_run_at, observed_at, is_stale, last_poll_at, poll_succeeded
            FROM dm.sys_schedule_audit
            ORDER BY dag_id, task_id
            """,
        )


@st.cache_data(ttl=30, max_entries=1, show_spinner=False)
def execution_rows():
    with _read_cursor() as cursor:
        return _frame(
            cursor,
            """
            SELECT dag_id, task_id, run_id, expected_run_id, run_type, map_index, try_number,
                   scheduled_at, queued_at, started_at, finished_at, duration_seconds, delay_seconds,
                   airflow_state, status, log_url, observed_at, is_stale, last_poll_at,
                   poll_succeeded,
                   MAX(observed_at) OVER () AS latest_observation
            FROM dm.sys_execution_status
            ORDER BY COALESCE(scheduled_at, queued_at, started_at, finished_at, observed_at) IS NULL,
                     COALESCE(scheduled_at, queued_at, started_at, finished_at, observed_at) DESC,
                     dag_id, task_id, run_id, expected_run_id, map_index,
                     try_number DESC
            LIMIT %s
            """,
            (EXECUTION_LIMIT,),
        )

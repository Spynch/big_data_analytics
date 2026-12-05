import os
from urllib.parse import urljoin, urlsplit

import pandas as pd
import streamlit as st

from mart_data import EXECUTION_LIMIT, execution_rows, schedule_rows
from presentation import read_mart, show_table, utc_stamp


SCHEDULE_COLUMNS = {
    "dag_id": "DAG",
    "task_id": "Задача",
    "status": "Статус проверки",
    "description": "Результат сверки",
    "expected_cron": "Ожидаемый CRON",
    "actual_cron": "Фактический CRON",
    "next_expected_run_at": "Следующий запуск",
    "expected_timezone": "Ожидаемый часовой пояс",
    "actual_timezone": "Фактический часовой пояс",
    "expected_enabled": "Должен быть включён",
    "actual_is_paused": "DAG на паузе",
    "dag_exists": "DAG найден",
    "task_exists": "Задача найдена",
    "dependencies_match": "Зависимости совпадают",
    "expected_cron_valid": "Ожидаемый CRON валиден",
    "actual_cron_valid": "Фактический CRON валиден",
    "settings_match": "Настройки совпадают",
    "has_import_error": "Ошибка импорта DAG",
    "observed_at": "Наблюдение",
}
EXECUTION_COLUMNS = {
    "dag_id": "DAG",
    "task_id": "Задача",
    "status": "Статус контроля",
    "log_url": "Журнал Airflow",
    "scheduled_at": "Плановое время",
    "try_number": "Попытка",
    "delay_seconds": "Задержка, с",
    "duration_seconds": "Длительность, с",
    "airflow_state": "Статус Airflow",
    "description": "Состояние попытки",
    "run_id": "ID запуска",
    "expected_run_id": "ID ожидаемого запуска",
    "run_type": "Тип запуска",
    "map_index": "Индекс Airflow",
    "queued_at": "Постановка в очередь",
    "started_at": "Начало",
    "finished_at": "Завершение",
    "observed_at": "Наблюдение",
}

SCHEDULE_DESCRIPTIONS = {
    "OK": "Настройки совпадают",
    "INVALID_CRON": "Некорректное выражение CRON",
    "MISSING_DAG": "DAG отсутствует в Airflow",
    "MISSING_TASK": "Задача отсутствует в Airflow",
    "UNEXPECTED_TASK": "Задача отсутствует в реестре",
    "SCHEDULE_MISMATCH": "Отличаются CRON, catchup или интервал триггера",
    "TIMEZONE_MISMATCH": "Часовой пояс отличается от ожидаемого",
    "UNEXPECTED_PAUSE": "DAG на паузе",
    "UNEXPECTED_ENABLE": "DAG включён в период отключения",
    "DEPENDENCY_MISMATCH": "Зависимости отличаются от ожидаемых",
    "IMPORT_ERROR": "Airflow не смог импортировать DAG",
    "UNKNOWN": "Актуальное состояние неизвестно",
}
ORDINARY_EXECUTION_STATUSES = {"WAITING", "RUNNING", "SUCCESS", "SKIPPED"}
EXECUTION_DESCRIPTIONS = {
    "WAITING": "Ожидает запуска",
    "RUNNING": "Выполняется",
    "SUCCESS": "Завершилась успешно",
    "FAILED": "Завершилась ошибкой",
    "UP_FOR_RETRY": "Ожидает повторной попытки",
    "SKIPPED": "Пропущена",
    "UPSTREAM_FAILED": "Заблокирована ошибкой вышестоящей задачи",
    "LONG_RUNNING": "Превышен порог длительности",
    "MISSING_RUN": "Плановый запуск отсутствует",
    "UNKNOWN": "Актуальное состояние неизвестно",
}


def _show_freshness(rows, timestamp_column="observed_at"):
    observed_at = pd.to_datetime(rows[timestamp_column], utc=True).max()
    if pd.isna(observed_at):
        st.warning("UNKNOWN · Успешных наблюдений пока нет.")
        return

    age = max(0, int((pd.Timestamp.now(tz="UTC") - observed_at).total_seconds()))
    minutes, seconds = divmod(age, 60)
    st.caption(f"Последнее наблюдение · {utc_stamp(observed_at)} · {minutes} мин {seconds:02d} с назад")
    if not rows["poll_succeeded"].eq(True).any():
        last_poll = pd.to_datetime(rows["last_poll_at"], utc=True).max()
        st.warning(f"UNKNOWN · Сбой опроса Airflow · {utc_stamp(last_poll)}")
    elif rows["is_stale"].eq(True).any():
        st.warning("UNKNOWN · Наблюдения мониторинга устарели.")
    elif rows["status"].eq("UNKNOWN").any():
        st.warning("UNKNOWN · Для части записей текущее состояние недоступно.")


def _filtered_rows(rows, ordinary_statuses, *, key):
    problems, dag, statuses = st.columns([1, 2, 3], vertical_alignment="bottom")
    only_problems = problems.toggle("Только проблемные", key=f"{key}_problems")
    selected_dag = dag.selectbox(
        "DAG",
        [None, *sorted(rows["dag_id"].unique())],
        format_func=lambda value: "Все DAG" if value is None else value,
        key=f"{key}_dag",
    )
    selected_statuses = statuses.multiselect(
        "Статусы", sorted(rows["status"].unique()), key=f"{key}_statuses"
    )
    if only_problems:
        rows = rows[~rows["status"].isin(ordinary_statuses)]
    if selected_dag is not None:
        rows = rows[rows["dag_id"] == selected_dag]
    if selected_statuses:
        rows = rows[rows["status"].isin(selected_statuses)]
    if rows.empty:
        st.info("По выбранным фильтрам записей нет.")
    return rows


def _airflow_link(value):
    if not isinstance(value, str) or not value:
        return None
    try:
        if value.startswith("/") and not value.startswith("//"):
            value = urljoin(os.getenv("AIRFLOW_PUBLIC_URL", ""), value)
        parsed = urlsplit(value)
    except ValueError:
        return None
    if parsed.scheme in {"http", "https"} and parsed.hostname and parsed.username is None:
        return value
    return None


@st.fragment(run_every="60s")
def _schedules():
    rows = read_mart(schedule_rows)
    if rows is None:
        return
    if rows.empty:
        st.info("В витрине расписаний пока нет задач.")
        return

    _show_freshness(rows)
    known = rows["status"].ne("UNKNOWN")
    tasks, mismatches, unknown = st.columns(3)
    tasks.metric("Задачи", len(rows))
    mismatches.metric("Расхождения", int((known & rows["status"].ne("OK")).sum()))
    unknown.metric("Неизвестный статус", int((~known).sum()))

    rows = _filtered_rows(rows, {"OK"}, key="schedule")
    if not rows.empty:
        rows = rows.assign(description=rows["status"].map(SCHEDULE_DESCRIPTIONS))
        show_table(rows, SCHEDULE_COLUMNS, time_columns=("next_expected_run_at", "observed_at"))


@st.fragment(run_every="60s")
def _executions():
    rows = read_mart(execution_rows)
    if rows is None:
        return
    if rows.empty:
        st.info("В витрине выполнений пока нет записей.")
        return

    _show_freshness(rows, "latest_observation")
    st.caption(f"До {EXECUTION_LIMIT} последних записей. Все времена указаны в UTC.")
    rows = _filtered_rows(rows, ORDINARY_EXECUTION_STATUSES, key="execution")
    if not rows.empty:
        rows = rows.assign(
            log_url=rows["log_url"].map(_airflow_link),
            description=rows["status"].map(EXECUTION_DESCRIPTIONS),
            try_number=rows["try_number"].astype("Int64"),
            map_index=rows["map_index"].astype("Int64"),
        )
        show_table(
            rows,
            EXECUTION_COLUMNS,
            time_columns=("scheduled_at", "queued_at", "started_at", "finished_at", "observed_at"),
            log_column="log_url",
        )


def show_schedules():
    st.title("Расписания задач")
    _schedules()


def show_executions():
    st.title("Выполнения задач")
    _executions()

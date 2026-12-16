"""Ежедневная загрузка снимка staging в якорную модель."""

from contextlib import closing
from datetime import date, timedelta
import logging
from zoneinfo import ZoneInfo

from airflow.sdk import dag, get_current_context, task
from airflow.timetables.trigger import CronTriggerTimetable
import pendulum

TIMEZONE = "Europe/Moscow"


@dag(
    dag_id="tours_daily",
    description="Снимок за день → якоря → атрибуты → связи",
    start_date=pendulum.datetime(2025, 1, 1, tz=TIMEZONE),
    schedule=CronTriggerTimetable("15 0 * * *", timezone=TIMEZONE),
    catchup=False,
    max_active_runs=1,
    tags=["tours", "scd2"],
)
def tours_daily():
    @task(retries=2, retry_delay=timedelta(minutes=1))
    def load_day():
        import psycopg2

        run = get_current_context()["dag_run"]
        # В ручном запуске Airflow 3 logical_date может отсутствовать.
        when = run.logical_date or run.run_after
        day = when.astimezone(ZoneInfo(TIMEZONE)).date()
        if "load_date" in (run.conf or {}):
            day = date.fromisoformat(run.conf["load_date"])

        logging.info("Начало загрузки за %s, запуск %s", day, run.run_id)
        with closing(psycopg2.connect(application_name="tours_daily")) as conn:
            with conn, conn.cursor() as cur:
                cur.execute("CALL etl.load_day(%s)", (day,))
                cur.execute(
                    """SELECT status, anchors_inserted, versions_inserted, versions_closed
                       FROM etl.load_log WHERE load_date = %s
                       ORDER BY run_id DESC LIMIT 1""",
                    (day,),
                )
                stats = cur.fetchone()
        logging.info(
            "День %s, статус %s, новых якорей %d, версий добавлено %d, закрыто %d",
            day, *stats,
        )

    load_day()


tours_daily()

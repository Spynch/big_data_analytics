"""Run the scheduler-independent monitoring service."""

import argparse
import logging
import os
from pathlib import Path
from time import monotonic, sleep

import requests
from vertica_python.errors import Error as VerticaError

from .airflow_api import AirflowAPI
from .collector import collect_once
from .registry import load_jobs


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--once", action="store_true", help="poll once and exit")
    parser.add_argument(
        "--jobs", type=Path,
        default=Path(__file__).resolve().parents[2] / "config" / "jobs.yaml",
    )
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    poll = int(os.getenv("MONITOR_POLL_SECONDS", "60"))
    stale = int(os.getenv("MONITOR_STALE_SECONDS", "180"))
    lookback = int(os.getenv("MONITOR_LOOKBACK_SECONDS", "86400"))
    if not 0 < poll < stale or lookback <= 0:
        parser.error("Require 0 < MONITOR_POLL_SECONDS < MONITOR_STALE_SECONDS and positive lookback")
    base_url = os.environ["AIRFLOW_API_URL"]
    public_url = os.getenv("AIRFLOW_PUBLIC_URL", base_url).rstrip("/")
    with requests.Session() as session:
        api = AirflowAPI(
            session, base_url, token=os.getenv("AIRFLOW_API_TOKEN"),
            username=os.getenv("AIRFLOW_API_USERNAME"), password=os.getenv("AIRFLOW_API_PASSWORD"),
        )
        while True:
            started = monotonic()
            try:
                success = collect_once(api, load_jobs(args.jobs), public_url, lookback, stale)
            except (OSError, VerticaError) as error:
                logging.error("Unable to publish Airflow observations (%s).", type(error).__name__)
                success = False
            if args.once:
                return int(not success)
            sleep(max(0, poll - (monotonic() - started)))


if __name__ == "__main__":
    raise SystemExit(main())

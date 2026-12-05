"""Build and control an isolated copy of the production DAG for demonstrations."""

import argparse
import os
import shutil
from pathlib import Path

from .__main__ import ROOT
from .source import Source, write_fixtures


def prepare(path):
    path.mkdir(parents=True, exist_ok=False)
    for folder in ("dags", "config", "inbox"):
        (path / folder).mkdir()
    write_fixtures(Source(ROOT / "task"), path / "fixtures")
    shutil.copyfile(ROOT / "config" / "jobs.yaml", path / "config" / "jobs.yaml")
    configure_dag(path, "normal", "*/15 * * * *")


def configure_dag(path, mode, cron):
    dag = (ROOT / "dags" / "social_network_load.py").read_text(encoding="utf-8")

    def replace_once(old, new):
        nonlocal dag
        if dag.count(old) != 1:
            raise ValueError(f"Production DAG interface changed around {old!r}")
        dag = dag.replace(old, new, 1)

    # Faults use a marker in the mounted inbox, so a running retry needs no redeployment.
    replace_once("    def load_vault(batches):\n", """    def load_vault(batches):
        if (SOURCE_DIR / "slow-vault").is_file() and get_current_context()["ti"].try_number == 1:
            from time import sleep
            sleep(35)
        if (SOURCE_DIR / "fail-vault").is_file():
            raise AirflowFailException("A7 staged batch must survive failed Vault task")
        if (SOURCE_DIR / "retry-vault").is_file() and get_current_context()["ti"].try_number == 1:
            raise RuntimeError("A7 transient failure on first Vault attempt")
""")
    replace_once("            publish_analytics(connection)\n", """            if (SOURCE_DIR / "fail-before-publish").is_file():
                raise AirflowFailException("A7 fault after Vault commit and before mart publication")
            publish_analytics(connection)
            if (SOURCE_DIR / "fail-after-publish").is_file():
                raise AirflowFailException("A7 fault after mart commit and before publication acknowledgement")
""")
    replace_once('CronTriggerTimetable("*/15 * * * *", timezone=TIMEZONE)',
                 f"CronTriggerTimetable({cron!r}, timezone=TIMEZONE)")
    if mode == "missing-task":
        replace_once("    @task\n    def validate_vault(batches):", "    @task(task_id='a7_validate_vault')\n    def validate_vault(batches):")
    target = path / "dags" / "social_network_load.py"
    temp = target.with_suffix(".tmp")
    temp.write_text(dag, encoding="utf-8")
    os.replace(temp, target)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("prepare")
    dag = commands.add_parser("dag")
    dag.add_argument("--mode", choices=("normal", "invalid-cron", "missing-task"), default="normal")
    dag.add_argument("--cron", default="*/15 * * * *")
    args = parser.parse_args()
    if args.command == "prepare":
        prepare(args.directory)
    else:
        configure_dag(args.directory, args.mode, "invalid" if args.mode == "invalid-cron" else args.cron)


if __name__ == "__main__":
    main()

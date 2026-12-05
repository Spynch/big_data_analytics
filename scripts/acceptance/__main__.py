"""Run from the repository root with ``python -m scripts.acceptance``."""

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path
from time import monotonic, sleep

from . import checks
from .source import Source, assert_reference, write_fixtures


ROOT = Path(__file__).resolve().parents[2]
JOURNAL = (
    "stg.load_batches", "stg.source_files", "stg.source_records", "ops.dv_batches", "ops.dv_files",
    "ops.airflow_published_batches",
)


def timestamp(value):
    try:
        result = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as error:
        raise argparse.ArgumentTypeError("use an ISO 8601 timestamp with timezone") from error
    if result.tzinfo is None:
        raise argparse.ArgumentTypeError("timestamp must include timezone")
    return checks.utc(result)


def parser():
    root = argparse.ArgumentParser(description=__doc__)
    root.add_argument("--source-dir", type=Path, default=ROOT / "task")
    commands = root.add_subparsers(dest="command", required=True)
    commands.add_parser("source", help="compare the CSVs with the acceptance reference")
    commands.add_parser("fixtures", help="write isolated change and fault fixtures").add_argument("directory", type=Path)
    commands.add_parser("catalog", help="compare the Vertica catalog with the DV contract")
    verify = commands.add_parser("verify", help="compare the warehouse with the CSV oracle")
    verify.add_argument("--scope", choices=("all", "stage", "vault", "marts"), default="all")
    verify.add_argument("--history", choices=("initial", "changed", "restored"), default="initial")
    verify.add_argument("--extra-chats", type=Path, action="append", default=[])

    snapshot = commands.add_parser("snapshot", help="print or compare a data fingerprint")
    snapshot.add_argument("scope", choices=("business", "publication", "persistence"))
    snapshot.add_argument("--compare", type=Path, help="compare with a saved JSON fingerprint")

    status = commands.add_parser("status", help="wait for a status in the system marts")
    status.add_argument("kind", choices=("schedule", "execution"))
    status.add_argument("--task", required=True)
    status.add_argument("--expect", nargs="+", required=True, metavar="STATUS")
    status.add_argument("--since", type=timestamp, help="require a successful observation at or after this time")
    status.add_argument("--wait", type=int, default=0, metavar="SECONDS")
    target = status.add_mutually_exclusive_group()
    target.add_argument("--run-id")
    target.add_argument("--slot", help="UTC scheduled tick in YYYY-MM-DDTHH:MM:SSZ format")
    status.add_argument("--min-attempt", type=int)
    status.add_argument("--prior-retry", action="store_true", help="require a retained failed/retry attempt")
    status.add_argument("--require-log", action="store_true")
    return root


def read_contract():
    import yaml

    with (ROOT / "contracts" / "dv_schema.yaml").open(encoding="utf-8") as stream:
        return yaml.safe_load(stream)


def poll_status(connect, args):
    deadline = monotonic() + args.wait
    while True:
        try:
            with connect() as connection:
                return checks.check_status(connection, args)
        except checks.CheckFailure:
            remaining = deadline - monotonic()
            if remaining <= 0:
                raise
            sleep(min(5, remaining))


def validate_args(root, args):
    if args.command == "verify" and args.scope in {"all", "stage"} and (args.history != "initial" or args.extra_chats):
        root.error("select --scope vault or marts for incremental fixtures")
    if args.command != "status":
        return
    execution_options = any((args.run_id, args.slot, args.prior_retry, args.require_log)) or args.min_attempt is not None
    if args.kind == "schedule" and execution_options:
        root.error("execution options require status execution")
    if args.kind == "execution" and not (args.run_id or args.slot):
        root.error("status execution requires --run-id or --slot")
    if args.slot is not None:
        canonical = timestamp(args.slot).strftime("%Y-%m-%dT%H:%M:%SZ")
        if args.slot != canonical or args.prior_retry or args.require_log or args.min_attempt is not None:
            root.error("--slot requires canonical UTC format and options for a run attempt require --run-id")
    if args.wait < 0 or (args.min_attempt is not None and args.min_attempt < 0):
        root.error("--wait and --min-attempt must be non-negative")


def run(args):
    if args.command in {"source", "fixtures", "verify"}:
        source = Source(args.source_dir)
        assert_reference(source)
        if args.command == "source":
            return source.summary()
        if args.command == "fixtures":
            return write_fixtures(source, args.directory)
        for path in args.extra_chats:
            source.add_messages(path)

    from scripts.infra.db import connect

    if args.command == "status":
        return poll_status(connect, args)
    with connect() as connection:
        with connection.cursor() as cursor:
            cursor.execute("SET TIME ZONE TO 'UTC'")
            cursor.execute("START TRANSACTION ISOLATION LEVEL SERIALIZABLE")
        if args.command == "catalog":
            return checks.catalog(connection, read_contract())
        if args.command == "snapshot":
            observed = checks.snapshot(connection, read_contract(), args.scope, JOURNAL)
            if args.compare:
                expected = json.loads(args.compare.read_text(encoding="utf-8-sig"))
                checks.require(observed["scope"] == expected["scope"], "snapshot scopes differ")
                differences = sorted(
                    name for name in observed["relations"].keys() | expected["relations"].keys()
                    if observed["relations"].get(name) != expected["relations"].get(name)
                )
                checks.require(not differences, "snapshot differs for " + ", ".join(differences))
                print("Snapshot matches", file=sys.stderr)
            return observed
        result = {"expected_incompleteness": source.summary()["expected_incompleteness"]}
        if args.scope in {"all", "stage"}:
            result["staging"] = checks.staging(connection, source, args.source_dir)
        if args.scope in {"all", "vault"}:
            result["vault"] = checks.vault(connection, source, args.history)
        if args.scope in {"all", "marts"}:
            result["marts"] = checks.marts(connection, source)
        return result


def main():
    root = parser()
    args = root.parse_args()
    try:
        validate_args(root, args)
        result = run(args)
    except (checks.CheckFailure, argparse.ArgumentTypeError, OSError, ValueError, KeyError, ImportError) as error:
        print(f"Acceptance failed: {error}", file=sys.stderr)
        return 1
    print(json.dumps(result, indent=2, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())

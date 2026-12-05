"""Command-line entry point for validation and staging."""

import argparse
import json
from dataclasses import asdict
from pathlib import Path
from uuid import uuid4

from . import discover_files, load_batch, parse_file


def main() -> int:
    parser = argparse.ArgumentParser(description="Validate and stage social-network CSV files")
    parser.add_argument("--source-dir", type=Path, default=Path("task"))
    parser.add_argument("--batch-id", default=str(uuid4()))
    parser.add_argument("--dry-run", action="store_true", help="validate CSVs without Vertica")
    args = parser.parse_args()
    files = [parse_file(path) for path in discover_files(args.source_dir)]

    if args.dry_run:
        report = []
        for file in files:
            accepted, rejected, duplicates = file.counts()
            report.append({
                "file_name": file.file_name,
                "file_sha256": file.file_sha256,
                "status": "REJECTED" if file.error else "VALIDATED",
                "accepted_count": accepted,
                "rejected_count": rejected,
                "duplicate_count": duplicates,
                "wrapped_count": sum(record.was_wrapped for record in file.records),
                "rejection_reason": file.error,
            })
    else:
        from scripts.infra.db import connect

        with connect() as connection:
            report = [asdict(result) for result in load_batch(connection, files, batch_id=args.batch_id)]

    print(json.dumps({"batch_id": args.batch_id, "files": report}, indent=2))
    return int(any(file["status"] == "REJECTED" for file in report))


if __name__ == "__main__":
    raise SystemExit(main())

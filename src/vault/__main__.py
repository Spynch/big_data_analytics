"""Load pending staging batches or run the Vault checks from the command line."""

import argparse
import json
from dataclasses import asdict

from scripts.infra.db import connect

from . import VaultQualityError, load_vault, pending_batches, validate_vault


def main() -> None:
    parser = argparse.ArgumentParser(description="Load and validate the Vertica Data Vault")
    commands = parser.add_mutually_exclusive_group()
    commands.add_argument("--batch-id", help="load one committed staging batch")
    commands.add_argument("--validate", action="store_true", help="check the Vault without loading")
    args = parser.parse_args()

    try:
        with connect() as connection:
            if args.validate:
                print(json.dumps(validate_vault(connection)))
                return
            if args.batch_id is None:
                batch_ids = pending_batches(connection)
                connection.rollback()
            else:
                batch_ids = [args.batch_id]
            results = [asdict(load_vault(connection, batch_id)) for batch_id in batch_ids]
    except VaultQualityError as error:
        parser.exit(1, f"{error}\n")
    print(json.dumps(results, default=str, indent=2))


if __name__ == "__main__":
    main()

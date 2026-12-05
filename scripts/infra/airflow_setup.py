import json
import os
import sys
from pathlib import Path
from urllib.parse import quote


def seed_users():
    passwords = {
        "admin": os.environ["AIRFLOW_ADMIN_PASSWORD"],
        "monitor": os.environ["AIRFLOW_MONITOR_PASSWORD"],
    }
    destination = Path(os.environ["AIRFLOW__CORE__SIMPLE_AUTH_MANAGER_PASSWORDS_FILE"])
    temporary = destination.with_suffix(".tmp")
    os.umask(0o077)
    temporary.write_text(json.dumps(passwords), encoding="utf-8")
    temporary.replace(destination)


if __name__ == "__main__":
    if sys.argv[1:] == ["database-uri"]:
        password = quote(os.environ["POSTGRES_PASSWORD"], safe="")
        print(f"postgresql+psycopg2://airflow:{password}@postgres:5432/airflow", end="")
    elif sys.argv[1:] == ["seed-users"]:
        seed_users()
    else:
        sys.exit("usage: airflow_setup.py {database-uri,seed-users}")

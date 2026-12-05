from scripts.infra.db import connect

from . import refresh_analytics


if __name__ == "__main__":
    with connect() as connection:
        refresh_analytics(connection)

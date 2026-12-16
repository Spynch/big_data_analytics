"""Локальный HTTP-сервер. Единственный запрос к данным задан на диске."""

from contextlib import closing
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

import psycopg2

STATIC = Path(__file__).parent
FILES = {
    "/": ("index.html", "text/html"),
    "/app.js": ("app.js", "text/javascript"),
    "/style.css": ("style.css", "text/css"),
}
QUERY = Path("/reports/dashboard.sql")


def query(health):
    with closing(psycopg2.connect(application_name="tours_dashboard")) as conn:
        with conn.cursor() as cur:
            # Передаём JSON как текст, сохраняя точность numeric PostgreSQL.
            sql = QUERY.read_text(encoding="utf-8")
            # План проверяет доступность всех представлений без чтения их строк.
            cur.execute("EXPLAIN " + sql if health else sql)
            if health:
                return b'{"ok":true}'
            return cur.fetchone()[0].encode("utf-8")


class Dashboard(BaseHTTPRequestHandler):
    def do_GET(self):
        path = urlsplit(self.path).path
        if path in FILES:
            name, mime = FILES[path]
            body = (STATIC / name).read_bytes()
        elif path in ("/api/data", "/health"):
            mime = "application/json"
            try:
                body = query(path == "/health")
            except (psycopg2.Error, OSError) as exc:
                self.log_error("Ошибка чтения данных: %s", exc)
                self.send_error(503)
                return
        else:
            self.send_error(404)
            return
        self.send_response(200)
        self.send_header("Content-Type", mime + "; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)


if __name__ == "__main__":
    ThreadingHTTPServer(("0.0.0.0", 8090), Dashboard).serve_forever()

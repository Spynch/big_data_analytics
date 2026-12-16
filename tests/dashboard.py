"""Проверка работающего HTTP-сервера на исходной демонстрационной БД."""

from contextlib import closing
from json import load
from urllib.request import urlopen

import psycopg2


def get(path):
    return urlopen("http://127.0.0.1:8090" + path, timeout=15)


with get("/") as response:
    html = response.read().decode()
    for tab in ("#overview", "#hotels", "#trends"):
        assert tab in html, tab
for path in ("/app.js", "/style.css", "/health"):
    with get(path) as response:
        assert response.status == 200 and response.read(), path

with get("/api/data") as response:
    data = load(response)

# Сопоставляем каждую строку API с прямым SELECT, включая порядок в массивах.
with closing(psycopg2.connect()) as conn, conn.cursor() as cur:
    def rows(sql):
        cur.execute(f"SELECT row_to_json(t) FROM ({sql}) t")
        return [row[0] for row in cur]

    assert [data["booking_kpis"]] == rows("SELECT * FROM dashboard.booking_kpis")
    assert [data["hotel_kpis"]] == rows("SELECT * FROM dashboard.hotel_kpis")
    assert data["bookings"] == rows("SELECT * FROM dashboard.bookings ORDER BY booked_on DESC, booking_id")
    assert data["daily"] == rows("SELECT * FROM dashboard.daily_bookings ORDER BY day")
    assert data["destinations"] == rows("SELECT * FROM dashboard.top_destinations ORDER BY n DESC, destination")
    assert data["seasons"] == rows("SELECT * FROM dashboard.seasonality ORDER BY quarter")
    assert data["tickets"] == rows("SELECT * FROM dashboard.flight_prices ORDER BY month")
    assert data["history"] == rows("SELECT * FROM dashboard.tour_prices ORDER BY tour_id, validfrom")
    hotels = rows("SELECT * FROM dashboard.hotels ORDER BY nights DESC, hotel_id")
    months = rows("SELECT * FROM dashboard.hotel_months ORDER BY month")
    assert len(hotels) == len(data["hotels"])
    for hotel, result in zip(hotels, data["hotels"]):
        hotel["months"] = {
            m["month"][:7]: m["nights"] for m in months if m["hotel_id"] == hotel["hotel_id"]
        }
        assert hotel == result and list(hotel["months"]) == list(result["months"])

assert len(data["bookings"]) == 10 and data["average"] == data["booking_kpis"]["average_price"] == 64240
assert sum(d["n"] for d in data["daily"]) == 10
assert len(data["destinations"]) == 5
assert data["destinations"][0] == {"destination": "Италия", "n": 3}
assert sum(h["nights"] for h in data["hotels"]) == 68
assert all(h["nights"] == sum(h["months"].values()) for h in data["hotels"])
assert [h["nights"] for h in data["hotels"][:5]] == [12, 11, 10, 10, 9]
assert [s["quarter"] for s in data["seasons"]] == [1, 2, 3, 4]
assert sum(s["n"] for s in data["seasons"]) == 10
assert len(data["tickets"]) > 1
assert len({p["tour_id"] for p in data["history"]}) == 10
print("Данные трёх страниц совпадают с десятью представлениями PostgreSQL")

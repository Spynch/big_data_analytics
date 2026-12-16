-- Обычные представления для трёх страниц дашборда. Зависимости создаёт 90_views.sql.
BEGIN;
CREATE SCHEMA IF NOT EXISTS dashboard;

-- Бронирования. Все суммы и состав тура восстановлены на дату заказа.
CREATE OR REPLACE VIEW dashboard.bookings AS
SELECT booking_id, booked_on, tour_id, destination, starts_on,
       flights, hotels, visas, total
FROM report.booking_cost
WHERE booked_on <= current_date;

CREATE OR REPLACE VIEW dashboard.booking_kpis AS
SELECT count(*) AS booking_count,
       coalesce(sum(total), 0) AS total_amount,
       round(avg(total), 2) AS average_price
FROM dashboard.bookings;

-- Нулевые дни заполняют промежутки от первой до последней брони включительно.
CREATE OR REPLACE VIEW dashboard.daily_bookings AS
WITH counts AS (
    SELECT booked_on, count(*) AS n
    FROM dashboard.bookings
    GROUP BY booked_on
)
SELECT d::date AS day, coalesce(c.n, 0) AS n
FROM generate_series(
    (SELECT min(booked_on)::timestamp FROM counts),
    (SELECT max(booked_on)::timestamp FROM counts),
    interval '1 day'
) AS d
LEFT JOIN counts c ON c.booked_on = d::date;

CREATE OR REPLACE VIEW dashboard.top_destinations AS
SELECT destination, count(*) AS n
FROM dashboard.bookings
WHERE destination IS NOT NULL
GROUP BY destination
ORDER BY n DESC, destination
LIMIT 5;

-- Загрузка отелей за последний год. В календаре остаются и месяцы без ночей.
CREATE OR REPLACE VIEW dashboard.hotel_months AS
SELECT hotel_id, hotel, month, nights
FROM report.hotel_months;

CREATE OR REPLACE VIEW dashboard.hotels AS
WITH stays AS (
    SELECT hotel_id, count(*) AS stays, round(avg(nights), 1) AS duration
    FROM report.recent_stays
    GROUP BY hotel_id
)
SELECT h.hotel_id, h.hotel, sum(h.nights) AS nights,
       coalesce(s.stays, 0) AS stays, s.duration
FROM dashboard.hotel_months h
LEFT JOIN stays s USING (hotel_id)
GROUP BY h.hotel_id, h.hotel, s.stays, s.duration;

-- Вес каждого отеля равен числу проживаний. Без проживаний среднее не определено.
CREATE OR REPLACE VIEW dashboard.hotel_kpis AS
SELECT coalesce(sum(nights), 0) AS nights,
       coalesce(sum(stays), 0) AS stays,
       round(sum(nights) / nullif(sum(stays), 0), 2) AS average_nights
FROM dashboard.hotels;

-- История цен. Сезон определяется кварталом начала поездки на момент брони.
CREATE OR REPLACE VIEW dashboard.seasonality AS
SELECT q AS quarter, count(b.total) AS n, round(avg(b.total), 2) AS price
FROM generate_series(1, 4) AS q
LEFT JOIN dashboard.bookings b ON q = extract(quarter FROM b.starts_on)
GROUP BY q;

-- Тариф на последний день месяца, а в текущем месяце — на сегодня.
CREATE OR REPLACE VIEW dashboard.flight_prices AS
WITH months AS (
    SELECT m::date AS month, least(current_date, (m + interval '1 month')::date - 1) AS as_of
    FROM generate_series(
        (SELECT date_trunc('month', min(validfrom)::timestamp) FROM am.attr_flight_price),
        current_date::timestamp, interval '1 month'
    ) AS m
)
SELECT m.month, round(avg(p.value), 2) AS price
FROM months m
JOIN am.attr_flight_price p ON m.as_of <@ daterange(p.validfrom, p.validto, '[]')
GROUP BY m.month;

-- У первой цены каждого тура нет предыдущего значения, поэтому change_rub равен NULL.
CREATE OR REPLACE VIEW dashboard.tour_prices AS
SELECT tour_id, validfrom, validto, total,
       total - lag(total) OVER (PARTITION BY tour_id ORDER BY validfrom) AS change_rub
FROM report.tour_price_history
WHERE validfrom <= current_date;

COMMIT;

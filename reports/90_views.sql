-- Интервалы записей включают обе границы. PostgreSQL канонизирует
-- daterange(..., '[]') в [начало, день после конца), NULL даёт +∞.
BEGIN;
CREATE SCHEMA IF NOT EXISTS report;
SET LOCAL search_path = am, public;

CREATE OR REPLACE VIEW report.customer_profile AS
SELECT c.customer_id, n.value AS full_name, p.value AS passport,
       count(DISTINCT t.tour_id) FILTER (WHERE s.value = 'completed') AS completed_tours
FROM anchor_customer c
LEFT JOIN attr_customer_full_name n ON n.customer_id = c.customer_id
    AND current_date <@ daterange(n.validfrom, n.validto, '[]')
LEFT JOIN attr_customer_passport p ON p.customer_id = c.customer_id
    AND current_date <@ daterange(p.validfrom, p.validto, '[]')
LEFT JOIN tie_customer_booking b ON b.customer_id = c.customer_id
    AND current_date <@ daterange(b.validfrom, b.validto, '[]')
LEFT JOIN tie_tour_booking t ON t.booking_id = b.booking_id
    AND current_date <@ daterange(t.validfrom, t.validto, '[]')
LEFT JOIN attr_booking_status s ON s.booking_id = b.booking_id
    AND current_date <@ daterange(s.validfrom, s.validto, '[]')
GROUP BY c.customer_id, n.value, p.value;

-- Одна строка на услугу и пересечение версий связи и тарифа.
-- UNION ALL сохраняет оба билета и все позиции проживания, без декартова
-- произведения билетов, проживаний и виз.
CREATE OR REPLACE VIEW report.service_prices AS
SELECT t.tour_id, 'hotel' AS kind, t.hotel_id AS service_id,
       daterange(t.validfrom, t.validto, '[]') *
       daterange(p.validfrom, p.validto, '[]') AS period,
       (t.checkout - t.checkin) * p.value AS amount
FROM tie_tour_hotel t JOIN attr_hotel_price p USING (hotel_id)
WHERE daterange(t.validfrom, t.validto, '[]') && daterange(p.validfrom, p.validto, '[]')
UNION ALL
SELECT t.tour_id, 'flight', t.flight_id,
       daterange(t.validfrom, t.validto, '[]') * daterange(p.validfrom, p.validto, '[]'),
       p.value
FROM tie_tour_flight t JOIN attr_flight_price p USING (flight_id)
WHERE daterange(t.validfrom, t.validto, '[]') && daterange(p.validfrom, p.validto, '[]')
UNION ALL
SELECT t.tour_id, 'visa', t.visa_id,
       daterange(t.validfrom, t.validto, '[]') * daterange(p.validfrom, p.validto, '[]'),
       p.value
FROM tie_tour_visa t JOIN attr_visa_price p USING (visa_id)
WHERE daterange(t.validfrom, t.validto, '[]') && daterange(p.validfrom, p.validto, '[]');

-- Исправленную дату создания берём из текущей версии. Всё остальное,
-- включая путешественника, тур, дату поездки и страну, узнаём на эту дату.
CREATE OR REPLACE VIEW report.booking_cost AS
SELECT b.booking_id, b.value AS booked_on, c.customer_id, t.tour_id,
       country.name AS destination, departure.value AS starts_on,
       costs.flights, costs.hotels, costs.visas, costs.total
FROM attr_booking_created_date b
LEFT JOIN tie_customer_booking c ON c.booking_id = b.booking_id
    AND b.value <@ daterange(c.validfrom, c.validto, '[]')
LEFT JOIN tie_tour_booking t ON t.booking_id = b.booking_id
    AND b.value <@ daterange(t.validfrom, t.validto, '[]')
LEFT JOIN attr_tour_start_date departure ON departure.tour_id = t.tour_id
    AND b.value <@ daterange(departure.validfrom, departure.validto, '[]')
LEFT JOIN attr_tour_country dest ON dest.tour_id = t.tour_id
    AND b.value <@ daterange(dest.validfrom, dest.validto, '[]')
LEFT JOIN knot_country country ON country.code = dest.value
CROSS JOIN LATERAL (
    SELECT coalesce(sum(amount) FILTER (WHERE kind = 'flight'), 0) AS flights,
           coalesce(sum(amount) FILTER (WHERE kind = 'hotel'), 0) AS hotels,
           coalesce(sum(amount) FILTER (WHERE kind = 'visa'), 0) AS visas,
           sum(amount) AS total
    FROM report.service_prices p
    WHERE p.tour_id = t.tour_id AND b.value <@ p.period
) costs
WHERE current_date <@ daterange(b.validfrom, b.validto, '[]');

-- Дата проверки определяется отдельно для каждого рейса туда. Для будущих
-- вылетов это прогноз по состоянию на сегодня. Для состоявшихся — срез на вылет.
CREATE OR REPLACE VIEW report.expired_visas AS
WITH departures AS (
    SELECT f.tour_id, f.flight_id, d.value AS flight_date,
           least(current_date, d.value) AS as_of
    FROM tie_tour_flight f JOIN attr_flight_date d USING (flight_id)
    WHERE f.leg = 'outbound'
      AND least(current_date, d.value) <@ daterange(f.validfrom, f.validto, '[]')
      AND least(current_date, d.value) <@ daterange(d.validfrom, d.validto, '[]')
)
SELECT b.booking_id, c.customer_id, n.value AS full_name, f.tour_id,
       country.name AS destination, f.flight_id, f.flight_date, f.as_of,
       v.visa_id, e.value AS expires_on, f.flight_date - e.value AS days_expired
FROM departures f
JOIN tie_tour_booking b ON b.tour_id = f.tour_id
    AND f.as_of <@ daterange(b.validfrom, b.validto, '[]')
JOIN attr_booking_status s ON s.booking_id = b.booking_id AND s.value <> 'cancelled'
    AND f.as_of <@ daterange(s.validfrom, s.validto, '[]')
JOIN tie_customer_booking c ON c.booking_id = b.booking_id
    AND f.as_of <@ daterange(c.validfrom, c.validto, '[]')
JOIN attr_customer_full_name n ON n.customer_id = c.customer_id
    AND f.as_of <@ daterange(n.validfrom, n.validto, '[]')
JOIN attr_tour_country a ON a.tour_id = f.tour_id
    AND f.as_of <@ daterange(a.validfrom, a.validto, '[]')
JOIN knot_country country ON country.code = a.value
JOIN tie_tour_visa v ON v.tour_id = f.tour_id
    AND f.as_of <@ daterange(v.validfrom, v.validto, '[]')
JOIN tie_customer_visa owner ON owner.visa_id = v.visa_id AND owner.customer_id = c.customer_id
    AND f.as_of <@ daterange(owner.validfrom, owner.validto, '[]')
JOIN attr_visa_country vc ON vc.visa_id = v.visa_id AND vc.value = a.value
    AND f.as_of <@ daterange(vc.validfrom, vc.validto, '[]')
JOIN attr_visa_status vs ON vs.visa_id = v.visa_id AND vs.value = 'issued'
    AND f.as_of <@ daterange(vs.validfrom, vs.validto, '[]')
JOIN attr_visa_expiry_date e ON e.visa_id = v.visa_id
    AND f.as_of <@ daterange(e.validfrom, e.validto, '[]')
WHERE e.value < f.flight_date;

-- Разложение по ночам позволяет учесть переселения, отмены и стыки
-- соседних версий. Ночь выезда всегда исключена.
CREATE OR REPLACE VIEW report.hotel_nights AS
SELECT h.hotel_id, h.tour_id, b.booking_id, h.slot, h.checkin + i AS night
FROM tie_tour_hotel h
CROSS JOIN LATERAL generate_series(0, h.checkout - h.checkin - 1) i
JOIN tie_tour_booking b ON b.tour_id = h.tour_id
    AND h.checkin + i <@ daterange(b.validfrom, b.validto, '[]')
JOIN attr_booking_status s ON s.booking_id = b.booking_id
    AND h.checkin + i <@ daterange(s.validfrom, s.validto, '[]')
WHERE h.checkin + i <@ daterange(h.validfrom, h.validto, '[]')
  AND h.checkin + i < current_date
  AND s.value IN ('confirmed', 'completed');

-- Восстанавливаем непрерывные проживания даже после смены версии записи.
CREATE OR REPLACE VIEW report.recent_stays AS
WITH nights AS (
    SELECT *, night - row_number() OVER (
        PARTITION BY hotel_id, booking_id, tour_id, slot ORDER BY night
    )::integer AS island
    FROM report.hotel_nights
    WHERE night >= (current_date - interval '1 year')::date
)
SELECT hotel_id, booking_id, tour_id, slot, min(night) AS checkin,
       max(night) + 1 AS checkout, count(*) AS nights
FROM nights
GROUP BY hotel_id, booking_id, tour_id, slot, island;

CREATE OR REPLACE VIEW report.hotel_months AS
WITH months AS (
    SELECT m::date AS month
    FROM generate_series(
        date_trunc('month', current_date - interval '1 year'),
        date_trunc('month', (current_date - 1)::timestamp),
        interval '1 month'
    ) m
), occupancy AS (
    SELECT hotel_id, date_trunc('month', night)::date AS month, count(*) AS nights
    FROM report.hotel_nights
    WHERE night >= (current_date - interval '1 year')::date
    GROUP BY 1, 2
)
SELECT h.hotel_id, h.value AS hotel, m.month, coalesce(o.nights, 0) AS nights
FROM attr_hotel_name h CROSS JOIN months m
LEFT JOIN occupancy o ON o.hotel_id = h.hotel_id AND o.month = m.month
WHERE current_date <@ daterange(h.validfrom, h.validto, '[]');

-- Каждая граница цены или состава тура даёт точку пересчёта.
-- Следующая граница служит исключённым концом текущего периода.
CREATE OR REPLACE VIEW report.tour_price_history AS
WITH prices AS (
    SELECT * FROM report.service_prices
), points AS (
    SELECT tour_id, lower(period) AS day FROM prices
    UNION
    SELECT tour_id, upper(period) FROM prices WHERE NOT upper_inf(period)
), spans AS (
    SELECT tour_id, day,
           lead(day) OVER (PARTITION BY tour_id ORDER BY day) AS next_day
    FROM points
), totals AS (
    SELECT t.tour_id, t.day, t.next_day, sum(p.amount) AS total
    FROM spans t
    LEFT JOIN prices p ON p.tour_id = t.tour_id AND t.day <@ p.period
    GROUP BY t.tour_id, t.day, t.next_day
), changes AS (
    SELECT *, total IS DISTINCT FROM lag(total) OVER (
        PARTITION BY tour_id ORDER BY day
    ) AS changed
    FROM totals
), islands AS (
    SELECT *, count(*) FILTER (WHERE changed) OVER (
        PARTITION BY tour_id ORDER BY day
    ) AS island
    FROM changes
)
SELECT tour_id, min(day) AS validfrom,
       CASE WHEN bool_and(next_day IS NOT NULL) THEN max(next_day) - 1 END AS validto,
       total
FROM islands
WHERE total IS NOT NULL
GROUP BY tour_id, island, total;

COMMIT;

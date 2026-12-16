-- Одна выборка для трёх страниц. Только форматирование JSON и порядок строк.
WITH months AS (
    SELECT hotel_id,
           json_object_agg(to_char(month, 'YYYY-MM'), nights ORDER BY month) AS months
    FROM dashboard.hotel_months
    GROUP BY hotel_id
), hotels AS (
    SELECT h.*, m.months
    FROM dashboard.hotels h
    JOIN months m USING (hotel_id)
)
SELECT json_build_object(
    'today', current_date,
    'since', (current_date - interval '1 year')::date,
    'average', bk.average_price,
    'booking_kpis', row_to_json(bk),
    'hotel_kpis', row_to_json(hk),
    'bookings', (SELECT json_agg(b ORDER BY booked_on DESC, booking_id) FROM dashboard.bookings b),
    'daily', (SELECT json_agg(d ORDER BY day) FROM dashboard.daily_bookings d),
    'destinations', (SELECT json_agg(d ORDER BY n DESC, destination) FROM dashboard.top_destinations d),
    'hotels', (SELECT json_agg(h ORDER BY nights DESC, hotel_id) FROM hotels h),
    'seasons', (SELECT json_agg(s ORDER BY quarter) FROM dashboard.seasonality s),
    'tickets', (SELECT json_agg(t ORDER BY month) FROM dashboard.flight_prices t),
    'history', (SELECT json_agg(p ORDER BY tour_id, validfrom) FROM dashboard.tour_prices p)
)::text
FROM dashboard.booking_kpis bk CROSS JOIN dashboard.hotel_kpis hk;

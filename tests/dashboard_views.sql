-- На исходных демоданных. Состояние веб-сервера не имеет значения.
\set ON_ERROR_STOP on
BEGIN;
DO $checks$
DECLARE
    first_day date;
    last_day date;
BEGIN
    IF (SELECT count(*) FROM information_schema.views
        WHERE table_schema = 'dashboard' AND table_name IN (
            'bookings', 'booking_kpis', 'daily_bookings', 'top_destinations',
            'hotel_months', 'hotels', 'hotel_kpis',
            'seasonality', 'flight_prices', 'tour_prices'
        )) <> 10 THEN
        RAISE EXCEPTION 'Ожидалось десять обычных представлений dashboard';
    END IF;

    SELECT min(booked_on), max(booked_on) INTO first_day, last_day FROM dashboard.bookings;
    IF NOT EXISTS (SELECT FROM dashboard.booking_kpis
                   WHERE booking_count = 10 AND total_amount = 642400 AND average_price = 64240)
       OR NOT EXISTS (SELECT FROM dashboard.daily_bookings
                      HAVING count(DISTINCT day) = last_day - first_day + 1
                         AND min(day) = first_day AND max(day) = last_day
                         AND min(n) = 0 AND sum(n) = 10)
       OR (SELECT count(*) FROM dashboard.top_destinations) <> 5
       OR NOT EXISTS (SELECT FROM dashboard.top_destinations WHERE destination = 'Италия' AND n = 3)
    THEN
        RAISE EXCEPTION 'Бронирования, календарь и популярные направления';
    END IF;

    IF NOT EXISTS (SELECT FROM dashboard.hotel_kpis
                   WHERE nights = 68 AND stays = 9 AND average_nights = 7.56)
       OR NOT EXISTS (SELECT FROM dashboard.hotels
                      WHERE hotel_id = 4 AND stays = 2 AND duration = 5.0)
       OR (SELECT sum(nights) FROM dashboard.hotel_months) IS DISTINCT FROM 68::numeric
    THEN
        RAISE EXCEPTION 'Ночи и средняя длительность с учётом числа проживаний';
    END IF;

    IF NOT EXISTS (SELECT FROM dashboard.seasonality
                   HAVING count(*) = 4 AND sum(n) = 10)
       OR NOT EXISTS (SELECT FROM dashboard.flight_prices
                      WHERE month = date_trunc('month', current_date)::date
                        AND price = (SELECT round(avg(value), 2) FROM am.attr_flight_price
                                     WHERE current_date <@ daterange(validfrom, validto, '[]')))
       OR (SELECT count(*) FROM dashboard.tour_prices WHERE change_rub IS NULL) <> 10
       OR EXISTS (
           SELECT FROM dashboard.tour_prices p
           LEFT JOIN dashboard.tour_prices prev ON prev.tour_id = p.tour_id
               AND prev.validto = p.validfrom - 1
           WHERE p.validfrom > current_date OR p.change_rub IS DISTINCT FROM p.total - prev.total
       )
    THEN
        RAISE EXCEPTION 'Сезонность, месячные тарифы или изменения по каждому туру';
    END IF;
END
$checks$;

-- Для брони № 1 действовало пять ночей в отеле № 2. Проверяем чтение
-- изменённых данных в той же транзакции, без REFRESH, ETL или перезапуска.
UPDATE am.attr_hotel_price
SET value = value + 100
WHERE hotel_id = 2
  AND (SELECT booked_on FROM dashboard.bookings WHERE booking_id = 1)
      <@ daterange(validfrom, validto, '[]');

DO $checks$
BEGIN
    IF NOT EXISTS (SELECT FROM dashboard.booking_kpis
                   WHERE total_amount = 642900 AND average_price = 64290)
       OR NOT EXISTS (
           SELECT FROM dashboard.bookings b
           JOIN dashboard.tour_prices p ON p.tour_id = b.tour_id
             AND b.booked_on <@ daterange(p.validfrom, p.validto, '[]')
           WHERE b.booking_id = 1 AND b.hotels = 20000 AND b.total = 44420 AND p.total = b.total
       )
    THEN
        RAISE EXCEPTION 'Изменение тарифа не отразилось на брони, KPI или цене тура';
    END IF;
END
$checks$;

-- Нет броней на дату среза и нет состоявшихся проживаний.
UPDATE am.attr_booking_created_date SET value = current_date + 1 WHERE validto IS NULL;
UPDATE am.attr_booking_status SET value = 'cancelled';
DO $checks$
BEGIN
    IF NOT EXISTS (SELECT FROM dashboard.booking_kpis
                   WHERE booking_count = 0 AND total_amount = 0 AND average_price IS NULL)
       OR EXISTS (SELECT FROM dashboard.daily_bookings)
       OR EXISTS (SELECT FROM dashboard.top_destinations)
       OR (SELECT count(*) FROM dashboard.seasonality WHERE n = 0 AND price IS NULL) <> 4
       OR NOT EXISTS (SELECT FROM dashboard.hotel_kpis
                      WHERE nights = 0 AND stays = 0 AND average_nights IS NULL)
       OR EXISTS (SELECT FROM dashboard.hotels
                  WHERE nights <> 0 OR stays <> 0 OR duration IS NOT NULL)
    THEN
        RAISE EXCEPTION 'Нули и неопределённые средние при отсутствии данных';
    END IF;
    RAISE NOTICE 'Все десять представлений, пересчёт и пустые выборки проверены';
END
$checks$;
ROLLBACK;

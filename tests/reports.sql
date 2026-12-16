-- Контрольные значения рассчитаны для исходных данных 30_demo.sql.
\set ON_ERROR_STOP on
\ir /reports/01_customer_profile.sql
\ir /reports/02_booking_cost.sql
\ir /reports/03_hotel_price.sql
\ir /reports/04_expired_visas.sql
\ir /reports/05_hotel_occupancy.sql
\ir /reports/06_tour_price.sql

DO $checks$
BEGIN
    IF (SELECT count(*) FROM report.customer_profile) <> 10
       OR (SELECT sum(completed_tours) FROM report.customer_profile) <> 8
       OR (SELECT count(*) FROM report.customer_profile WHERE completed_tours = 0) <> 2 THEN
        RAISE EXCEPTION 'Профили или завершённые туры';
    END IF;

    -- Бронь № 1 относится к туру № 3 в момент создания и № 1 после подтверждения.
    IF NOT EXISTS (SELECT FROM report.booking_cost
                  WHERE booking_id = 1 AND tour_id = 3 AND customer_id = 3
                    AND flights = 21220 AND hotels = 19500 AND visas = 3200 AND total = 43920)
       OR (SELECT count(DISTINCT booking_id) FROM report.booking_cost) <> 10
       OR (SELECT count(*) FROM report.booking_cost) <> 10
       OR (SELECT avg(total) FROM report.booking_cost) IS DISTINCT FROM 64240::numeric
       OR EXISTS (
           SELECT FROM report.booking_cost b
           LEFT JOIN am.attr_booking_total expected ON b.booking_id = expected.booking_id
             AND b.booked_on <@ daterange(expected.validfrom, expected.validto, '[]')
           WHERE b.total IS NULL OR b.total IS DISTINCT FROM expected.value
       ) THEN
        RAISE EXCEPTION 'Сумма услуг на дату создания брони';
    END IF;

    IF (SELECT array_agg(value ORDER BY validfrom) FROM am.attr_hotel_price WHERE hotel_id = 1)
         IS DISTINCT FROM ARRAY[3550, 4150, 4500]::numeric[] THEN
        RAISE EXCEPTION 'Динамика тарифа отеля № 1';
    END IF;
    IF (SELECT array_agg(customer_id ORDER BY customer_id) FROM report.expired_visas)
         IS DISTINCT FROM ARRAY[3, 6, 9] THEN
        RAISE EXCEPTION 'Список просроченных виз, виза № 2 действует в день вылета';
    END IF;

    IF (SELECT sum(nights) FROM report.hotel_months) IS DISTINCT FROM 68::numeric
       OR (SELECT count(*) FROM report.recent_stays) <> 9
       OR (SELECT array_agg(nights ORDER BY month) FROM report.hotel_months
           WHERE hotel_id = 1 AND nights > 0) IS DISTINCT FROM ARRAY[2,1]::bigint[]
       OR (SELECT sum(nights) FROM report.recent_stays WHERE booking_id = 1)
          IS DISTINCT FROM 8::numeric THEN
        RAISE EXCEPTION 'Разбиение ночей на границе месяца и при переселении';
    END IF;

    IF EXISTS (
        SELECT FROM (
            SELECT *, lead(validfrom) OVER w AS next_start, lead(total) OVER w AS next_total
            FROM report.tour_price_history
            WINDOW w AS (PARTITION BY tour_id ORDER BY validfrom)
        ) p
        WHERE validto + 1 IS DISTINCT FROM next_start OR total = next_total
    ) OR (SELECT count(*) FROM report.tour_price_history WHERE validto IS NULL) <> 10
       OR NOT EXISTS (SELECT FROM report.tour_price_history
                      WHERE tour_id = 1 AND validto IS NULL AND total = 53140)
       OR EXISTS (
           SELECT FROM report.booking_cost b
           LEFT JOIN report.tour_price_history t ON t.tour_id = b.tour_id
             AND b.booked_on <@ daterange(t.validfrom, t.validto, '[]')
           WHERE b.total IS DISTINCT FROM t.total
       ) THEN
        RAISE EXCEPTION 'Интервалы полной стоимости не совпадают со стоимостью в момент брони';
    END IF;
    RAISE NOTICE 'Шесть отчётов проверены';
END
$checks$;

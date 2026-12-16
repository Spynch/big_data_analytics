-- Временный пакет для следующего дня. После проверки откатываем данные
-- и журнал. Последовательность номеров запусков может иметь пропуски.
\set ON_ERROR_STOP on
BEGIN;
SELECT max(load_date) + 1 AS new_day FROM etl.load_log WHERE status = 'loaded' \gset

-- У отеля № 4 меняется только цена, на 100 рублей за ночь.
INSERT INTO staging.hotel (load_date, hotel_id, name, address, stars, price)
SELECT :'new_day'::date, hotel_id, name, address, stars, price + 100
FROM staging.hotel WHERE hotel_id = 4
ORDER BY load_date DESC LIMIT 1;

CALL etl.load_day(:'new_day'::date);
CALL etl.load_day(:'new_day'::date);
SELECT run_id, load_date, status, anchors_inserted, versions_inserted, versions_closed
FROM etl.load_log WHERE load_date = :'new_day'::date ORDER BY run_id;

SELECT * FROM report.tour_price_history WHERE tour_id = 1 ORDER BY validfrom;
DO $checks$
DECLARE
    day date := (SELECT max(load_date) FROM etl.load_log WHERE status = 'loaded');
BEGIN
    IF NOT EXISTS (SELECT FROM etl.load_log WHERE load_date = day AND status = 'loaded'
                   AND versions_inserted = 1 AND versions_closed = 1 AND anchors_inserted = 0)
       OR NOT EXISTS (SELECT FROM etl.load_log WHERE load_date = day AND status = 'skipped'
                      AND versions_inserted = 0 AND versions_closed = 0 AND anchors_inserted = 0)
       OR NOT EXISTS (SELECT FROM report.tour_price_history
                      WHERE tour_id = 1 AND validfrom = day AND total = 53640)
       OR NOT EXISTS (SELECT FROM report.tour_price_history
                      WHERE tour_id = 1 AND validto = day - 1 AND total = 53140)
       OR (SELECT avg(total) FROM report.booking_cost) IS DISTINCT FROM 64240::numeric THEN
        RAISE EXCEPTION 'Новая цена или повторная загрузка нарушили историю';
    END IF;
END
$checks$;
ROLLBACK;

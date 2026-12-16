-- Восстанавливаем хронологию через тот же интерфейс, что и у DAG.
-- День с событиями только в связях тоже должен попасть в загрузку.
DO $backfill$
DECLARE
    dates_sql text;
    d date;
BEGIN
    SELECT string_agg(format('SELECT load_date FROM staging.%I', source), ' UNION ')
    INTO dates_sql
    FROM (SELECT DISTINCT source FROM etl.history_map) AS sources;

    FOR d IN EXECUTE format('SELECT load_date FROM (%s) days
                             WHERE load_date <= current_date ORDER BY load_date', dates_sql)
    LOOP
        CALL etl.load_day(d);
    END LOOP;
END
$backfill$;

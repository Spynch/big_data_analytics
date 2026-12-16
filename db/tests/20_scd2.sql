-- Все контрольные изменения, включая записи журнала, откатываем.
BEGIN;

CREATE FUNCTION pg_temp.model_snapshot() RETURNS jsonb
LANGUAGE plpgsql AS $snapshot$
DECLARE
    tab text;
    records jsonb;
    snapshot jsonb := '{}';
BEGIN
    FOR tab IN SELECT tablename FROM pg_tables WHERE schemaname = 'am' LOOP
        EXECUTE format('SELECT jsonb_agg(to_jsonb(t) ORDER BY to_jsonb(t)) FROM am.%I t', tab)
            INTO records;
        snapshot := snapshot || jsonb_build_object(tab, records);
    END LOOP;
    RETURN snapshot;
END
$snapshot$;

DO $test$
DECLARE
    first_day date;
    last_day date;
    d date;
    baseline jsonb := pg_temp.model_snapshot();
    src text;
    cols text;
    keys text;
    before_run bigint;
    initial am.tie_tour_hotel%ROWTYPE;
BEGIN
    SELECT min(load_date), max(load_date) INTO first_day, last_day
    FROM etl.load_log WHERE status = 'loaded';
    d := last_day + 1;
    SELECT max(run_id) INTO before_run FROM etl.load_log;
    CALL etl.load_day(last_day);
    CALL etl.load_day(first_day);
    CALL etl.load_day(d);
    IF pg_temp.model_snapshot() IS DISTINCT FROM baseline OR
       (SELECT array_agg(status ORDER BY run_id) FROM etl.load_log WHERE run_id > before_run)
           IS DISTINCT FROM ARRAY['skipped', 'skipped', 'empty'] THEN
        RAISE EXCEPTION 'Ошибка повторного запуска или пустого дня';
    END IF;

    -- Повторяем последние значения всех 12 источников в новый день.
    FOR src, keys IN
        SELECT DISTINCT source, array_to_string(key_cols, ', ') FROM etl.history_map
    LOOP
        SELECT string_agg(quote_ident(column_name), ', ' ORDER BY ordinal_position) INTO cols
        FROM information_schema.columns
        WHERE table_schema = 'staging' AND table_name = src AND column_name <> 'load_date';
        EXECUTE format('INSERT INTO staging.%1$I
                        SELECT DISTINCT ON (%2$s) $1, %3$s FROM staging.%1$I
                        WHERE load_date < $1 ORDER BY %2$s, load_date DESC', src, keys, cols)
            USING d;
    END LOOP;
    CALL etl.load_day(d);
    IF pg_temp.model_snapshot() IS DISTINCT FROM baseline OR NOT EXISTS (
        SELECT FROM etl.load_log WHERE load_date = d AND status = 'loaded'
          AND anchors_inserted = 0 AND versions_inserted = 0 AND versions_closed = 0
    ) THEN
        RAISE EXCEPTION 'Неизменённый дневной снимок создал новые версии';
    END IF;

    -- Новый отель и его привязка в один день, даты не меняются.
    SELECT * INTO STRICT initial FROM am.tie_tour_hotel
    WHERE tour_id = 9 AND slot = 1 AND validto IS NULL;
    INSERT INTO staging.hotel VALUES (d+1, 90001, 'Контроль', 'Вена, ул. Сада, 1', 4, 5400);
    INSERT INTO staging.tie_tour_hotel VALUES (d+1, 9, 1, 90001, initial.checkin, initial.checkout);
    CALL etl.load_day(d+1);
    IF NOT EXISTS (SELECT FROM etl.load_log WHERE load_date = d+1 AND anchors_inserted = 1
                   AND versions_inserted = 5 AND versions_closed = 1)
       OR NOT EXISTS (SELECT FROM am.tie_tour_hotel WHERE tour_id = 9 AND slot = 1
                      AND hotel_id = initial.hotel_id AND validto = d) THEN
        RAISE EXCEPTION 'Не закрыто прежнее размещение при замене объекта';
    END IF;

    -- Меняем только цену и выезд. Предыдущая версия действует ровно день.
    INSERT INTO staging.hotel VALUES (d+2, 90001, 'Контроль', 'Вена, ул. Сада, 1', 4, 5650);
    INSERT INTO staging.tie_tour_hotel VALUES (d+2, 9, 1, 90001, initial.checkin, initial.checkout+1);
    CALL etl.load_day(d+2);
    IF NOT EXISTS (SELECT FROM etl.load_log WHERE load_date = d+2 AND anchors_inserted = 0
                   AND versions_inserted = 2 AND versions_closed = 2)
       OR NOT EXISTS (SELECT FROM am.attr_hotel_price WHERE hotel_id = 90001
                      AND validfrom = d+1 AND validto = d+1 AND value = 5400)
       OR NOT EXISTS (SELECT FROM am.attr_hotel_price WHERE hotel_id = 90001
                      AND validfrom = d+2 AND validto IS NULL AND value = 5650)
       OR NOT EXISTS (SELECT FROM am.tie_tour_hotel WHERE tour_id = 9 AND slot = 1
                      AND validfrom = d+1 AND validto = d+1 AND checkout = initial.checkout)
       OR NOT EXISTS (SELECT FROM am.tie_tour_hotel WHERE tour_id = 9 AND slot = 1
                      AND validfrom = d+2 AND validto IS NULL AND checkout = initial.checkout+1) THEN
        RAISE EXCEPTION 'Неверные границы версий после смены цены и даты выезда';
    END IF;

    -- Проверка защиты на уровне БД от пересечения на одном конце интервала.
    BEGIN
        INSERT INTO am.attr_hotel_price VALUES (90001, 4000, d, d+1);
        RAISE EXCEPTION 'Принята пересекающаяся версия';
    EXCEPTION WHEN exclusion_violation THEN
        NULL;
    END;

    -- Ссылка на несуществующий отель должна отменить и предыдущие шаги пакета.
    baseline := pg_temp.model_snapshot();
    INSERT INTO staging.hotel VALUES (d+3, 90002, 'Контроль', 'Вена, ул. Сада, 2', 4, 5300);
    INSERT INTO staging.tie_tour_hotel VALUES (d+3, 9, 1, 90003, initial.checkin, initial.checkout);
    BEGIN
        CALL etl.load_day(d+3);
        RAISE EXCEPTION 'Неизвестный отель принят';
    EXCEPTION WHEN foreign_key_violation THEN
        NULL;
    END;
    IF pg_temp.model_snapshot() IS DISTINCT FROM baseline OR
       EXISTS (SELECT FROM etl.load_log WHERE load_date = d+3) THEN
        RAISE EXCEPTION 'После ошибки сохранилась часть пакета';
    END IF;
    RAISE NOTICE 'Повтор, пустой день, неизменный снимок, замена, границы и откат проверены';
END
$test$;

ROLLBACK;

-- Выполняется после 40_backfill.sql на исходной демонстрационной базе.
-- Выводим ожидаемые интервалы из дневных снимков независимо от процедуры.
DO $coverage$
DECLARE
    e text;
    h record;
    keys text;
    actual_cols text;
    n integer;
    n_keys integer;
    bad_keys integer;
    differences integer;
    anchors integer := 0;
    positions integer := 0;
    versions integer := 0;
BEGIN
    IF (SELECT count(*) FROM etl.entities) <> 6 OR
       (SELECT count(*) FROM etl.history_map) <> 30 THEN
        RAISE EXCEPTION 'Неполное описание модели';
    END IF;

    FOR e IN SELECT entity FROM etl.entities LOOP
        EXECUTE format('SELECT count(*) FROM am.anchor_%I', e) INTO n;
        IF n NOT BETWEEN 10 AND 20 THEN
            RAISE EXCEPTION 'Якорь % содержит % записей', e, n;
        END IF;
        IF (SELECT count(*) FROM information_schema.columns
            WHERE table_schema = 'am' AND table_name = 'anchor_' || e) <> 1 THEN
            RAISE EXCEPTION 'Якорь % должен содержать только бизнес-ключ', e;
        END IF;
        anchors := anchors + n;
    END LOOP;

    FOR h IN SELECT * FROM etl.history_map ORDER BY target LOOP
        keys := array_to_string(h.key_cols, ', ');
        actual_cols := CASE WHEN h.source = h.target THEN array_to_string(h.value_cols, ', ')
                            ELSE 'value' END;
        EXECUTE format($test$
            WITH input AS (
                SELECT %1$s, load_date, jsonb_build_array(%2$s) AS payload
                FROM staging.%3$I WHERE load_date <= current_date
            ), marked AS (
                SELECT *, lag(payload) OVER (PARTITION BY %1$s ORDER BY load_date) AS previous
                FROM input
            ), expected AS (
                SELECT %1$s, payload, load_date AS validfrom,
                       lead(load_date) OVER (PARTITION BY %1$s ORDER BY load_date) - 1 AS validto
                FROM marked WHERE previous IS DISTINCT FROM payload
            ), actual AS (
                SELECT %1$s, jsonb_build_array(%4$s) AS payload, validfrom, validto
                FROM am.%5$I
            ), diff AS (
                (TABLE expected EXCEPT ALL TABLE actual)
                UNION ALL
                (TABLE actual EXCEPT ALL TABLE expected)
            ), counts AS (
                SELECT %1$s, count(*) AS n, count(*) FILTER (WHERE validto IS NULL) AS opened
                FROM actual GROUP BY %1$s
            )
            SELECT (SELECT count(*) FROM diff), (SELECT count(*) FROM actual), count(*),
                   count(*) FILTER (WHERE n NOT BETWEEN 2 AND 3 OR opened <> 1)
            FROM counts
        $test$, keys, array_to_string(h.value_cols, ', '), h.source, actual_cols, h.target)
        INTO differences, n, n_keys, bad_keys;

        IF differences > 0 OR bad_keys > 0 OR
           n_keys <> (CASE WHEN h.source IN ('flight', 'tie_tour_flight') THEN 20 ELSE 10 END) THEN
            RAISE EXCEPTION '% — расхождений %, ключей %, неверных цепочек %',
                h.target, differences, n_keys, bad_keys;
        END IF;
        positions := positions + n_keys;
        versions := versions + n;
    END LOOP;

    IF NOT EXISTS (
        SELECT FROM etl.load_log WHERE status = 'loaded'
        HAVING sum(anchors_inserted) = anchors AND sum(versions_inserted) = versions
           AND sum(versions_closed) = versions - positions AND count(*) > 1
    ) THEN
        RAISE EXCEPTION 'Счётчики журнала расходятся с историей';
    END IF;
    RAISE NOTICE 'Проверены 30 таблиц, % якорей, % цепочек, % версий', anchors, positions, versions;
END
$coverage$;

-- Контрольные примеры проверяются непосредственно по данным модели.
DO $examples$
DECLARE
    d date;
    as_of date := (SELECT max(load_date) FROM etl.load_log WHERE status = 'loaded');
    nights integer;
    old_nights integer;
    expired integer[];
    on_boundary integer[];
    n integer;
BEGIN
    SELECT value INTO STRICT d FROM am.attr_booking_created_date
    WHERE booking_id = 1 AND validto IS NULL;
    IF NOT EXISTS (
        SELECT FROM am.tie_tour_booking b
        JOIN am.tie_tour_hotel h USING (tour_id)
        JOIN am.attr_hotel_price p USING (hotel_id)
        JOIN am.attr_hotel_price today USING (hotel_id)
        WHERE b.booking_id = 1 AND b.tour_id = 3 AND h.hotel_id = 2 AND h.slot = 1
          AND d <@ daterange(b.validfrom, b.validto, '[]')
          AND d <@ daterange(h.validfrom, h.validto, '[]')
          AND d <@ daterange(p.validfrom, p.validto, '[]')
          AND today.validto IS NULL AND p.value <> today.value
          AND (h.checkout - h.checkin) * p.value = 19500
    ) THEN
        RAISE EXCEPTION 'Не удалось восстановить проживание по первой брони';
    END IF;

    SELECT count(*), count(*) FILTER (WHERE h.validto IS NOT NULL)
    INTO nights, old_nights
    FROM am.tie_tour_hotel h
    CROSS JOIN LATERAL generate_series(0, checkout - checkin - 1) AS i
    WHERE checkin + i < as_of
      AND checkin + i <@ daterange(h.validfrom, h.validto, '[]');
    IF nights <> 68 OR old_nights <> 3 THEN
        RAISE EXCEPTION 'Из 68 ночей три должны приходиться на закрытое проживание, получено % и %',
            nights, old_nights;
    END IF;

    SELECT count(*),
           array_agg(v.visa_id ORDER BY v.visa_id) FILTER (WHERE e.value < f.value),
           array_agg(v.visa_id ORDER BY v.visa_id) FILTER (WHERE e.value = f.value)
    INTO n, expired, on_boundary
    FROM am.tie_tour_booking b
    JOIN am.tie_customer_booking c USING (booking_id)
    JOIN am.tie_tour_flight t USING (tour_id)
    JOIN am.attr_flight_date f USING (flight_id)
    JOIN am.tie_tour_visa v USING (tour_id)
    JOIN am.tie_customer_visa o USING (customer_id, visa_id)
    JOIN am.attr_tour_country dest USING (tour_id)
    JOIN am.attr_visa_country country USING (visa_id)
    JOIN am.attr_visa_expiry_date e USING (visa_id)
    WHERE t.leg = 'outbound' AND dest.value = country.value
      AND b.validto IS NULL AND c.validto IS NULL AND t.validto IS NULL AND f.validto IS NULL
      AND v.validto IS NULL AND o.validto IS NULL AND dest.validto IS NULL AND country.validto IS NULL
      AND least(f.value, as_of) <@ daterange(e.validfrom, e.validto, '[]');
    IF n <> 10 OR expired IS DISTINCT FROM ARRAY[3,6,9] OR on_boundary IS DISTINCT FROM ARRAY[2] THEN
        RAISE EXCEPTION 'Нарушена привязка виз или срок действия, проверено %, просрочены %, на границе %',
            n, expired, on_boundary;
    END IF;
END
$examples$;

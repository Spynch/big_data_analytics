-- Один пакет обрабатывается в транзакции вызывающей стороны.
CREATE PROCEDURE etl.load_day(p_day date)
LANGUAGE plpgsql AS $load$
DECLARE
    started timestamptz := clock_timestamp();
    result text := 'empty';
    changes jsonb := '{}';
    n_anchors integer := 0;
    n_inserted integer := 0;
    n_closed integer := 0;
    added integer;
    closed integer;
    src text;
    sources text[] := '{}';
    has_rows boolean;
    h record;
    keys text;
    key_match text;
    target_cols text[];
BEGIN
    IF p_day IS NULL OR NOT isfinite(p_day) THEN
        RAISE EXCEPTION 'Требуется конечная дата загрузки';
    END IF;

    -- Ручной вызов и DAG не должны одновременно закрыть одну версию.
    LOCK TABLE etl.load_log IN SHARE ROW EXCLUSIVE MODE;
    IF EXISTS (SELECT FROM etl.load_log WHERE status = 'loaded' AND load_date >= p_day) THEN
        result := 'skipped';
    ELSE
        -- Фиксируем состав пакета до конца транзакции. Пустые таблицы
        -- не участвуют ни в загрузке якорей, ни в сравнении версий.
        FOR src IN SELECT DISTINCT source FROM etl.history_map ORDER BY source LOOP
            EXECUTE format('LOCK TABLE staging.%I IN SHARE MODE', src);
            EXECUTE format('SELECT EXISTS (SELECT FROM staging.%I WHERE load_date = $1)', src)
                INTO has_rows USING p_day;
            IF has_rows THEN
                sources := array_append(sources, src);
                result := 'loaded';
            END IF;
        END LOOP;

        -- Сначала все якоря. Участники связей должны быть известны модели
        -- до запуска или присутствовать в снимках сущностей этого дня.
        FOR src IN SELECT entity FROM etl.entities WHERE entity = ANY(sources) LOOP
            EXECUTE format('INSERT INTO am.%1$I (%2$I)
                            SELECT %2$I FROM staging.%3$I WHERE load_date = $1
                            ON CONFLICT DO NOTHING', 'anchor_' || src, src || '_id', src)
                USING p_day;
            GET DIAGNOSTICS added = ROW_COUNT;
            n_anchors := n_anchors + added;
            IF added > 0 THEN
                changes := changes || jsonb_build_object('anchor_' || src,
                    jsonb_build_object('inserted', added));
            END IF;
        END LOOP;

        FOR h IN SELECT * FROM etl.history_map WHERE source = ANY(sources) ORDER BY target LOOP
            -- Имена берутся только из статического описания в 10_schema.sql.
            keys := array_to_string(h.key_cols, ', ');
            SELECT string_agg(format('v.%1$I = s.%1$I', k), ' AND ')
            INTO key_match FROM unnest(h.key_cols) AS col(k);

            -- У атрибута целевое поле всегда value. У связи сравниваем
            -- все поля вне ключа, включая объект и даты проживания.
            target_cols := CASE WHEN h.source = h.target THEN h.value_cols ELSE ARRAY['value'] END;

            EXECUTE format('
                UPDATE am.%I v SET validto = $1 - 1
                FROM staging.%I s
                WHERE s.load_date = $1 AND v.validto IS NULL AND %s
                  AND ROW(v.%s) IS DISTINCT FROM ROW(s.%s)',
                h.target, h.source, key_match,
                array_to_string(target_cols, ', v.'), array_to_string(h.value_cols, ', s.'))
                USING p_day;
            GET DIAGNOSTICS closed = ROW_COUNT;

            -- После UPDATE открытой версии нет только у новых и изменённых
            -- ключей. Неизменившиеся строки сохраняют исходный validfrom.
            EXECUTE format('
                INSERT INTO am.%I (%s, %s, validfrom)
                SELECT %s, %s, $1 FROM staging.%I s
                WHERE s.load_date = $1 AND NOT EXISTS (
                    SELECT FROM am.%I v WHERE v.validto IS NULL AND %s
                )', h.target, keys, array_to_string(target_cols, ', '), keys,
                array_to_string(h.value_cols, ', '), h.source, h.target, key_match)
                USING p_day;
            GET DIAGNOSTICS added = ROW_COUNT;

            n_closed := n_closed + closed;
            n_inserted := n_inserted + added;
            IF added > 0 OR closed > 0 THEN
                changes := changes || jsonb_build_object(h.target,
                    jsonb_build_object('inserted', added, 'closed', closed));
            END IF;
        END LOOP;
    END IF;

    INSERT INTO etl.load_log (load_date, started_at, finished_at, status,
                              anchors_inserted, versions_inserted, versions_closed, details)
    VALUES (p_day, started, clock_timestamp(), result, n_anchors, n_inserted, n_closed, changes);
    RAISE NOTICE 'За % — %, добавлено якорей %, открыто версий %, закрыто версий %',
        p_day, result, n_anchors, n_inserted, n_closed;
END
$load$;

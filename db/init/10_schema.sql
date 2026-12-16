-- Физическая модель и описание соответствия источников историям.
CREATE EXTENSION IF NOT EXISTS btree_gist;
CREATE SCHEMA am;
CREATE SCHEMA staging;
CREATE SCHEMA etl;

-- Статические справочники.
CREATE TABLE am.knot_country (code text PRIMARY KEY, name text NOT NULL);
CREATE TABLE am.knot_booking_status (code text PRIMARY KEY, name text NOT NULL);
CREATE TABLE am.knot_visa_status (code text PRIMARY KEY, name text NOT NULL);
CREATE TABLE am.knot_visa_type (code text PRIMARY KEY, name text NOT NULL);
CREATE TABLE am.knot_flight_class (code text PRIMARY KEY, name text NOT NULL);
CREATE TABLE am.knot_airline (code text PRIMARY KEY, name text NOT NULL);

INSERT INTO am.knot_country VALUES
    ('IT', 'Италия'), ('FR', 'Франция'), ('ES', 'Испания'),
    ('PT', 'Португалия'), ('GR', 'Греция'), ('AT', 'Австрия');
INSERT INTO am.knot_booking_status VALUES
    ('pending', 'Заявка'), ('confirmed', 'Подтверждена'),
    ('completed', 'Завершена'), ('cancelled', 'Отменена');
INSERT INTO am.knot_visa_status VALUES
    ('pending', 'На рассмотрении'), ('issued', 'Выдана'), ('revoked', 'Отозвана');
INSERT INTO am.knot_visa_type VALUES
    ('single', 'Однократная'), ('multiple', 'Многократная');
INSERT INTO am.knot_flight_class VALUES
    ('economy', 'Эконом'), ('comfort', 'Комфорт'), ('business', 'Бизнес');
INSERT INTO am.knot_airline VALUES
    ('AL', 'Альпийские линии'), ('SK', 'Скай Вояж'), ('MT', 'Меридиан');

-- Якорь хранит только бизнес-ключ.
CREATE TABLE am.anchor_customer (customer_id integer PRIMARY KEY);
CREATE TABLE am.anchor_booking (booking_id integer PRIMARY KEY);
CREATE TABLE am.anchor_tour (tour_id integer PRIMARY KEY);
CREATE TABLE am.anchor_hotel (hotel_id integer PRIMARY KEY);
CREATE TABLE am.anchor_flight (flight_id integer PRIMARY KEY);
CREATE TABLE am.anchor_visa (visa_id integer PRIMARY KEY);

-- Атрибуты. Столбцы периода и ограничения историчности для всех таблиц
-- добавляются одним блоком в конце файла.
CREATE TABLE am.attr_customer_full_name (
    customer_id integer NOT NULL REFERENCES am.anchor_customer,
    value text NOT NULL CHECK (btrim(value) <> '')
);
CREATE TABLE am.attr_customer_passport (
    customer_id integer NOT NULL REFERENCES am.anchor_customer,
    value text NOT NULL CHECK (btrim(value) <> '')
);

CREATE TABLE am.attr_booking_created_date (
    booking_id integer NOT NULL REFERENCES am.anchor_booking,
    value date NOT NULL
);
CREATE TABLE am.attr_booking_status (
    booking_id integer NOT NULL REFERENCES am.anchor_booking,
    value text NOT NULL REFERENCES am.knot_booking_status
);
CREATE TABLE am.attr_booking_total (
    booking_id integer NOT NULL REFERENCES am.anchor_booking,
    value numeric(12,2) NOT NULL CHECK (value >= 0)
);

CREATE TABLE am.attr_tour_country (
    tour_id integer NOT NULL REFERENCES am.anchor_tour,
    value text NOT NULL REFERENCES am.knot_country
);
CREATE TABLE am.attr_tour_start_date (
    tour_id integer NOT NULL REFERENCES am.anchor_tour,
    value date NOT NULL
);
CREATE TABLE am.attr_tour_end_date (
    tour_id integer NOT NULL REFERENCES am.anchor_tour,
    value date NOT NULL
);

CREATE TABLE am.attr_hotel_name (
    hotel_id integer NOT NULL REFERENCES am.anchor_hotel,
    value text NOT NULL CHECK (btrim(value) <> '')
);
CREATE TABLE am.attr_hotel_address (
    hotel_id integer NOT NULL REFERENCES am.anchor_hotel,
    value text NOT NULL CHECK (btrim(value) <> '')
);
CREATE TABLE am.attr_hotel_stars (
    hotel_id integer NOT NULL REFERENCES am.anchor_hotel,
    value smallint NOT NULL CHECK (value BETWEEN 1 AND 5)
);
CREATE TABLE am.attr_hotel_price (
    hotel_id integer NOT NULL REFERENCES am.anchor_hotel,
    value numeric(12,2) NOT NULL CHECK (value >= 0)
);

CREATE TABLE am.attr_flight_number (
    flight_id integer NOT NULL REFERENCES am.anchor_flight,
    value text NOT NULL CHECK (btrim(value) <> '')
);
CREATE TABLE am.attr_flight_date (
    flight_id integer NOT NULL REFERENCES am.anchor_flight,
    value date NOT NULL
);
CREATE TABLE am.attr_flight_class (
    flight_id integer NOT NULL REFERENCES am.anchor_flight,
    value text NOT NULL REFERENCES am.knot_flight_class
);
CREATE TABLE am.attr_flight_price (
    flight_id integer NOT NULL REFERENCES am.anchor_flight,
    value numeric(12,2) NOT NULL CHECK (value >= 0)
);
CREATE TABLE am.attr_flight_seat (
    flight_id integer NOT NULL REFERENCES am.anchor_flight,
    value text NOT NULL CHECK (btrim(value) <> '')
);
CREATE TABLE am.attr_flight_airline (
    flight_id integer NOT NULL REFERENCES am.anchor_flight,
    value text NOT NULL REFERENCES am.knot_airline
);

CREATE TABLE am.attr_visa_country (
    visa_id integer NOT NULL REFERENCES am.anchor_visa,
    value text NOT NULL REFERENCES am.knot_country
);
CREATE TABLE am.attr_visa_type (
    visa_id integer NOT NULL REFERENCES am.anchor_visa,
    value text NOT NULL REFERENCES am.knot_visa_type
);
CREATE TABLE am.attr_visa_issue_date (
    visa_id integer NOT NULL REFERENCES am.anchor_visa,
    value date NOT NULL
);
CREATE TABLE am.attr_visa_expiry_date (
    visa_id integer NOT NULL REFERENCES am.anchor_visa,
    value date NOT NULL
);
CREATE TABLE am.attr_visa_status (
    visa_id integer NOT NULL REFERENCES am.anchor_visa,
    value text NOT NULL REFERENCES am.knot_visa_status
);
CREATE TABLE am.attr_visa_price (
    visa_id integer NOT NULL REFERENCES am.anchor_visa,
    value numeric(12,2) NOT NULL CHECK (value >= 0)
);

-- У связей составная позиция позволяет менять объект независимо от дат.
CREATE TABLE am.tie_customer_booking (
    customer_id integer NOT NULL REFERENCES am.anchor_customer,
    booking_id integer NOT NULL REFERENCES am.anchor_booking
);
CREATE TABLE am.tie_tour_booking (
    tour_id integer NOT NULL REFERENCES am.anchor_tour,
    booking_id integer NOT NULL REFERENCES am.anchor_booking
);
CREATE TABLE am.tie_tour_hotel (
    tour_id integer NOT NULL REFERENCES am.anchor_tour,
    slot integer NOT NULL CHECK (slot > 0),
    hotel_id integer NOT NULL REFERENCES am.anchor_hotel,
    checkin date NOT NULL,
    checkout date NOT NULL CHECK (checkout > checkin)
);
CREATE TABLE am.tie_tour_flight (
    tour_id integer NOT NULL REFERENCES am.anchor_tour,
    leg text NOT NULL CHECK (leg IN ('outbound', 'return')),
    flight_id integer NOT NULL REFERENCES am.anchor_flight
);
CREATE TABLE am.tie_tour_visa (
    tour_id integer NOT NULL REFERENCES am.anchor_tour,
    slot integer NOT NULL CHECK (slot > 0),
    visa_id integer NOT NULL REFERENCES am.anchor_visa
);
CREATE TABLE am.tie_customer_visa (
    customer_id integer NOT NULL REFERENCES am.anchor_customer,
    visa_id integer NOT NULL REFERENCES am.anchor_visa
);

-- Источник. За один день допускается только один снимок сущности или позиции.
CREATE TABLE staging.customer (
    load_date date NOT NULL,
    customer_id integer NOT NULL,
    full_name text NOT NULL,
    passport text NOT NULL,
    PRIMARY KEY (load_date, customer_id)
);
CREATE TABLE staging.booking (
    load_date date NOT NULL,
    booking_id integer NOT NULL,
    created_date date NOT NULL,
    status text NOT NULL,
    total numeric(12,2) NOT NULL,
    PRIMARY KEY (load_date, booking_id)
);
CREATE TABLE staging.tour (
    load_date date NOT NULL,
    tour_id integer NOT NULL,
    country text NOT NULL,
    start_date date NOT NULL,
    end_date date NOT NULL,
    CHECK (end_date >= start_date),
    PRIMARY KEY (load_date, tour_id)
);
CREATE TABLE staging.hotel (
    load_date date NOT NULL,
    hotel_id integer NOT NULL,
    name text NOT NULL,
    address text NOT NULL,
    stars smallint NOT NULL,
    price numeric(12,2) NOT NULL,
    PRIMARY KEY (load_date, hotel_id)
);
CREATE TABLE staging.flight (
    load_date date NOT NULL,
    flight_id integer NOT NULL,
    number text NOT NULL,
    date date NOT NULL,
    class text NOT NULL,
    price numeric(12,2) NOT NULL,
    seat text NOT NULL,
    airline text NOT NULL,
    PRIMARY KEY (load_date, flight_id)
);
CREATE TABLE staging.visa (
    load_date date NOT NULL,
    visa_id integer NOT NULL,
    country text NOT NULL,
    type text NOT NULL,
    issue_date date NOT NULL,
    expiry_date date NOT NULL,
    status text NOT NULL,
    price numeric(12,2) NOT NULL,
    CHECK (expiry_date >= issue_date),
    PRIMARY KEY (load_date, visa_id)
);

-- Единое описание ключей для DDL, загрузчика и тестов.
CREATE VIEW etl.entities (entity, properties) AS VALUES
    ('customer', ARRAY['full_name', 'passport']),
    ('booking', ARRAY['created_date', 'status', 'total']),
    ('tour', ARRAY['country', 'start_date', 'end_date']),
    ('hotel', ARRAY['name', 'address', 'stars', 'price']),
    ('flight', ARRAY['number', 'date', 'class', 'price', 'seat', 'airline']),
    ('visa', ARRAY['country', 'type', 'issue_date', 'expiry_date', 'status', 'price']);

CREATE VIEW etl.history_map (target, source, key_cols, value_cols) AS
SELECT 'attr_' || entity || '_' || property, entity,
       ARRAY[entity || '_id'], ARRAY[property]
FROM etl.entities CROSS JOIN LATERAL unnest(properties) AS p(property)
UNION ALL
SELECT source, source, key_cols, value_cols
FROM (VALUES
    ('tie_customer_booking', ARRAY['booking_id'], ARRAY['customer_id']),
    ('tie_tour_booking',     ARRAY['booking_id'], ARRAY['tour_id']),
    ('tie_tour_hotel',       ARRAY['tour_id', 'slot'], ARRAY['hotel_id', 'checkin', 'checkout']),
    ('tie_tour_flight',      ARRAY['tour_id', 'leg'], ARRAY['flight_id']),
    ('tie_tour_visa',        ARRAY['tour_id', 'slot'], ARRAY['visa_id']),
    ('tie_customer_visa',    ARRAY['visa_id'], ARRAY['customer_id'])
) AS ties(source, key_cols, value_cols);

DO $schema$
DECLARE
    h record;
    keys text;
BEGIN
    FOR h IN SELECT * FROM etl.history_map LOOP
        keys := array_to_string(h.key_cols, ', ');
        IF h.target = h.source THEN
            -- Копируем только поля связи без внешних ключей и периода.
            EXECUTE format('CREATE TABLE staging.%I (
                load_date date NOT NULL, LIKE am.%I, PRIMARY KEY (load_date, %s)
            )', h.source, h.target, keys);
        END IF;

        -- GiST не допускает пересечений, в том числе двух открытых версий.
        EXECUTE format('ALTER TABLE am.%I
            ADD COLUMN validfrom date NOT NULL,
            ADD COLUMN validto date,
            ADD CHECK (validto IS NULL OR validto >= validfrom),
            ADD PRIMARY KEY (%s, validfrom),
            ADD EXCLUDE USING gist (%s, daterange(validfrom, validto, ''[]'') WITH &&)',
            h.target, keys, array_to_string(h.key_cols, ' WITH =, ') || ' WITH =');
        EXECUTE format('CREATE UNIQUE INDEX ON am.%I (%s) WHERE validto IS NULL',
                       h.target, keys);
    END LOOP;
END
$schema$;

CREATE TABLE etl.load_log (
    run_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    load_date date NOT NULL,
    started_at timestamptz NOT NULL,
    finished_at timestamptz NOT NULL,
    status text NOT NULL CHECK (status IN ('loaded', 'empty', 'skipped')),
    anchors_inserted integer NOT NULL,
    versions_inserted integer NOT NULL,
    versions_closed integer NOT NULL,
    details jsonb NOT NULL
);
CREATE UNIQUE INDEX ON etl.load_log (load_date) WHERE status = 'loaded';

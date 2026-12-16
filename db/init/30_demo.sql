-- Учебные данные. Три групповых заказа по 3, 3 и 4 человека. В черновиках
-- места участников в списках заявок, туров и виз сдвинуты. При сверке
-- менеджер исправляет привязки и подтверждает новые даты и тарифы.
-- Все сдвиги ограничены одной группой.
CREATE TEMP TABLE demo_order AS
WITH people (id, grp, person, patronymic, country, hotel, street, months_ago, nights) AS (
    VALUES
    (1,  1, 'Лебедева Анна',   'Игоревна',    'IT', 'Трастевере',    'Рим, ул. Сада, 4',        9,  8),
    (2,  1, 'Орлов Денис',     'Сергеевич',   'FR', 'Монпарнас',     'Париж, ул. Роз, 7',       8,  6),
    (3,  1, 'Романова Софья',  'Олеговна',    'ES', 'Марина',        'Валенсия, наб. Моря, 1',  7, 11),
    (4,  2, 'Павлов Матвей',   'Олегович',    'IT', 'Пантеон',       'Рим, пл. Солнца, 2',      6,  5),
    (5,  2, 'Зайцева Алина',   'Петровна',    'PT', 'Атлантика',     'Порту, ул. Моста, 9',     5, 12),
    (6,  2, 'Соколов Виктор',  'Ильич',       'GR', 'Олива',         'Афины, ул. Театра, 11',   4,  7),
    (7,  3, 'Иванова Полина',  'Алексеевна',  'FR', 'Лазурь',        'Ницца, наб. Порта, 12',   3, 10),
    (8,  3, 'Волков Андрей',   'Николаевич',  'IT', 'Лагуна',        'Венеция, ул. Лодок, 3',   1,  9),
    (9,  3, 'Ершова Вера',     'Владимировна','AT', 'Бельведер',     'Вена, ул. Парка, 5',   NULL,  4),
    (10, 3, 'Козлов Глеб',     'Андреевич',   'ES', 'Алькасар',      'Мадрид, пл. Оперы, 8', NULL,  7)
), travel AS (
    SELECT *,
        CASE WHEN months_ago IS NOT NULL
             THEN (date_trunc('month', current_date) - make_interval(months => months_ago))::date - 2
             WHEN id = 9 THEN current_date + 6 ELSE current_date + 12 END AS departure,
        min(id) OVER (PARTITION BY grp) AS first_id,
        max(id) OVER (PARTITION BY grp) AS last_id
    FROM people
), groups AS (
    SELECT *,
        coalesce(lag(id) OVER w, last_id) AS prev_id,
        coalesce(lead(id) OVER w, first_id) AS next_id,
        min(departure) OVER (PARTITION BY grp) - 60 AS draft
    FROM travel WINDOW w AS (PARTITION BY grp ORDER BY id)
)
SELECT *, departure + nights AS arrival,
       draft + CASE WHEN grp = 1 THEN (id - first_id) * 4
                    WHEN grp = 2 THEN (id - first_id) / 2
                    ELSE (id - first_id) / 3 END AS booked,
       draft + 10 AS confirmed,
       3200 + 350 * id AS base_night,
       9000 + 630 * id AS base_fare,
       3100 + 100 * id AS base_fee
FROM groups;

-- Часть профилей изначально без отчества, при сверке добавлен новый паспорт.
INSERT INTO staging.customer
SELECT draft, id, person, '71 ' || (5000000 + id) FROM demo_order
UNION ALL
SELECT confirmed, id, person || ' ' || patronymic, '78 ' || (6000000 + id) FROM demo_order;

-- Все отели доступны уже к первому размещению, включая второй отель тура 1.
-- Обновление категории после ремонта и отдельная сезонная корректировка.
INSERT INTO staging.hotel
SELECT (SELECT min(draft) FROM demo_order), id, 'Пансион ' || hotel, street,
       2 + id % 3, base_night FROM demo_order
UNION ALL
SELECT confirmed, id, 'Отель ' || hotel, street || ', корпус Б',
       3 + id % 3, base_night + 600 FROM demo_order
UNION ALL
SELECT departure - 12, id, 'Отель ' || hotel, street || ', корпус Б',
       3 + id % 3, base_night + CASE WHEN id % 2 = 0 THEN 350 ELSE 950 END FROM demo_order;

-- У билета на обратный рейс ключ увеличен на 10. Изменение перевозчика
-- сопровождается сменой класса и места. Позднее уточняется расписание.
INSERT INTO staging.flight
SELECT d, id + offset_id, airline || (200 + id + offset_id), flight_day,
       cabin, base_fare + surcharge + offset_id * 70, seat, airline
FROM demo_order
CROSS JOIN (VALUES (0), (10)) AS leg(offset_id)
CROSS JOIN LATERAL (VALUES
    (draft, 'AL', CASE WHEN offset_id = 0 THEN departure - 4 ELSE arrival - 5 END,
        'economy', 0, '18A'),
    (confirmed, 'SK', (CASE WHEN offset_id = 0 THEN departure ELSE arrival END)
        + CASE WHEN id = 1 THEN 0 ELSE 1 END, 'comfort', 2200, '7B'),
    (departure - 14, 'SK', CASE WHEN offset_id = 0 THEN departure ELSE arrival END,
        'comfort', 1800 + id * 90, '7B')
) AS fare(d, airline, flight_day, cabin, surcharge, seat);

-- Заявка pending хранит запрошенные даты, issued — даты выданной визы.
-- При сверке меняются направление, заявитель и тип визы. Участники
-- 3, 6 и 9 не продлили визу, у 2 срок истекает точно в день вылета.
INSERT INTO staging.visa
SELECT v.draft, v.id, destination.country, 'single', v.confirmed + 2,
       destination.arrival + 15, 'pending', v.base_fee
FROM demo_order v
JOIN demo_order t ON t.id = v.prev_id
JOIN demo_order destination ON destination.id = t.prev_id
UNION ALL
SELECT confirmed, id, country, 'multiple', confirmed,
       departure - CASE WHEN id = 2 THEN 0 ELSE 8 END, 'issued', base_fee + 1200
FROM demo_order
UNION ALL
SELECT renewal, id, country, 'multiple', renewal, arrival + 60, 'issued', base_fee + 1450
FROM demo_order
CROSS JOIN LATERAL (SELECT CASE WHEN id = 10 THEN current_date ELSE departure - 10 END AS renewal) r
WHERE id NOT IN (2, 3, 6, 9);

-- Даты и состав пакетов. Туры, кроме первого, сдвинуты на сутки
-- после уточнения расписания, при этом отель остаётся тем же.
CREATE TEMP TABLE demo_package AS
SELECT t.draft AS load_date, t.id, p.country, p.departure - 4 AS checkin,
       p.arrival - 5 AS checkout, p.id AS hotel_id, p.id AS ticket, t.next_id AS visa_id
FROM demo_order t JOIN demo_order p ON p.id = t.prev_id
UNION ALL
SELECT confirmed, id, country, departure + (id <> 1)::integer,
       arrival + (id <> 1)::integer, id, id, id
FROM demo_order
UNION ALL
SELECT departure - 14, id, country, departure, arrival, id, id, id
FROM demo_order WHERE id <> 1;

INSERT INTO staging.tour SELECT load_date, id, country, checkin, checkout FROM demo_package;
INSERT INTO staging.tie_tour_hotel
SELECT load_date, id, 1, hotel_id, checkin, checkout FROM demo_package
UNION ALL
-- В середине тура клиент переезжает в другой отель Рима. Первые три ночи
-- считаются по уже закрытой записи, оставшиеся пять — по новой.
SELECT departure + 3, id, 1, 4, departure + 3, arrival FROM demo_order WHERE id = 1;

INSERT INTO staging.tie_tour_flight
SELECT load_date, id, 'outbound', ticket FROM demo_package
UNION ALL
SELECT load_date, id, 'return', ticket + 10 FROM demo_package;

INSERT INTO staging.tie_tour_visa SELECT load_date, id, 1, visa_id FROM demo_package;
INSERT INTO staging.tie_customer_visa
SELECT draft, prev_id, id FROM demo_order
UNION ALL
SELECT confirmed, id, id FROM demo_order;

INSERT INTO staging.tie_customer_booking
SELECT booked, prev_id, id FROM demo_order
UNION ALL
SELECT confirmed, id, id FROM demo_order;
INSERT INTO staging.tie_tour_booking
SELECT booked, prev_id, id FROM demo_order
UNION ALL
SELECT confirmed, id, id FROM demo_order;

-- Дата в первой выгрузке сдвинута из-за часового пояса. На следующий
-- день приходит исправление. Сумму пересогласовывают только при подтверждении.
INSERT INTO staging.booking
SELECT b.booked + correction, b.id, b.booked - 1 + correction, 'pending',
       (p.nights - 1) * p.base_night + 2 * p.base_fare + 700 + b.base_fee
FROM demo_order b
JOIN demo_order t ON t.id = b.prev_id
JOIN demo_order p ON p.id = t.prev_id
CROSS JOIN (VALUES (0), (1)) AS revisions(correction)
UNION ALL
SELECT d, id, booked, state,
       nights * (base_night + 600) + 2 * (base_fare + 2200) + 700 + base_fee + 1200
FROM demo_order
CROSS JOIN LATERAL (VALUES (confirmed, 'confirmed'), (arrival, 'completed')) AS states(d, state)
WHERE d <= current_date;

DROP TABLE demo_package, demo_order;

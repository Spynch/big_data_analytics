-- Для другого отеля измените номер в WHERE.
SELECT hotel_id, validfrom, validto, value AS rub_per_night,
       value - lag(value) OVER (PARTITION BY hotel_id ORDER BY validfrom) AS change_rub
FROM am.attr_hotel_price
WHERE hotel_id = 1
ORDER BY validfrom;

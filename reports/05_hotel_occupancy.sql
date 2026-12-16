-- Все отели по месяцам и их места за последние 12 месяцев.
WITH ranked AS (
    SELECT hotel_id, hotel, month, nights,
           sum(nights) OVER (PARTITION BY hotel_id) AS year_nights
    FROM report.hotel_months
)
SELECT *, dense_rank() OVER (ORDER BY year_nights DESC, hotel_id) AS place
FROM ranked
ORDER BY place, month;

-- Топ-5 за тот же скользящий год. При равенстве ночей приоритет у меньшего ключа.
SELECT hotel_id, hotel, sum(nights) AS year_nights
FROM report.hotel_months
GROUP BY hotel_id, hotel
ORDER BY year_nights DESC, hotel_id
LIMIT 5;

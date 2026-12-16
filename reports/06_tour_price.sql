-- Непрерывные интервалы одной и той же итоговой стоимости в рублях.
SELECT tour_id, validfrom, validto, total,
       total - lag(total) OVER (ORDER BY validfrom) AS change_rub
FROM report.tour_price_history
WHERE tour_id = 1
ORDER BY validfrom;

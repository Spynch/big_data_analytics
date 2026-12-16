-- Состав и стоимость услуг в рублях на дату создания каждой брони.
SELECT booking_id, booked_on, customer_id, tour_id, destination, starts_on,
       flights, hotels, visas, total
FROM report.booking_cost
ORDER BY booked_on, booking_id;

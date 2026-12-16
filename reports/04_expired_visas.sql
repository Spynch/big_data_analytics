-- Выданный документ действителен включительно по expires_on.
SELECT booking_id, customer_id, full_name, destination, flight_id, flight_date,
       visa_id, expires_on, days_expired, as_of
FROM report.expired_visas
ORDER BY flight_date, booking_id;

-- Актуальный профиль, включая клиентов без завершённых туров.
SELECT customer_id, full_name, passport, completed_tours
FROM report.customer_profile
ORDER BY customer_id;

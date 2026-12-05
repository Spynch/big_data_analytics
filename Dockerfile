FROM apache/airflow:3.2.2-python3.12@sha256:bbe58e3204d550ab98dbf738a42c0e6663c455357ecd0e2d1440ef9cb6a75f00 AS airflow
COPY requirements/vertica.txt /tmp/requirements/vertica.txt
RUN pip install --no-cache-dir 'apache-airflow==3.2.2' -r /tmp/requirements/vertica.txt \
    && pip check \
    && mkdir -p /opt/airflow/auth

FROM python:3.12.12-slim-bookworm@sha256:593bd06efe90efa80dc4eee3948be7c0fde4134606dd40d8dd8dbcade98e669c AS runtime
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
WORKDIR /project
COPY requirements/vertica.txt requirements/monitoring.txt requirements/constraints.txt /tmp/requirements/
RUN pip install --no-cache-dir -c /tmp/requirements/constraints.txt -r /tmp/requirements/monitoring.txt \
    && pip check

FROM runtime AS dashboard
COPY requirements/dashboard.txt /tmp/requirements/dashboard.txt
RUN pip install --no-cache-dir -c /tmp/requirements/constraints.txt -r /tmp/requirements/dashboard.txt \
    && pip check

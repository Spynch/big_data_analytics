# Запуск стенда в Windows

Откройте PowerShell в корне проекта. Запустите Docker Desktop с движком Linux-контейнеров. Стенд проверяется на `linux/amd64`.

```powershell
if (-not (Test-Path -LiteralPath .env)) { Copy-Item .env.example .env }
```

Заполните пароли и ключи в `.env` перед первым запуском. Задайте свободные порты в `VERTICA_HOST_PORT`, `AIRFLOW_HOST_PORT` и `DASHBOARD_HOST_PORT`, если порты по умолчанию заняты. Для нового ключа Fernet можно использовать следующую команду.

```powershell
docker run --rm python:3.12.12-slim-bookworm python -c 'import secrets; print(secrets.token_urlsafe(32) + chr(61))'
```

## Развёртывание

```powershell
docker compose --profile apps config --quiet
docker compose up -d --wait --wait-timeout 180 vertica postgres
docker compose run --rm --build --no-deps vertica-init
docker compose run --rm --no-deps vertica-init python -m scripts.infra.db check
docker compose run --rm --no-deps vertica-init python -m scripts.infra.db apply
docker compose --profile apps up -d --build --wait --wait-timeout 180
docker compose --profile apps ps -a
```

Одноразовые сервисы `airflow-init` и `vertica-init` завершаются с кодом `0`. Первый готовит метаданные Airflow и учётные записи его API, второй создаёт схемы `stg`, `dv`, `ops`, `dm` и пользователей Vertica. `apply` применяет SQL из `sql/stg`, `sql/dv`, `sql/ops`, `sql/dm/analytics`, `sql/dm/system` в указанном порядке, внутри каждого каталога по имени файла. Для выбранных файлов передайте их пути после `apply`.

Airflow запускается с `LocalExecutor`. API-сервер, планировщик и обработчик DAG работают в отдельных контейнерах. Профиль `apps` запускает независимый сборщик мониторинга и Streamlit. Мониторинг опрашивает API каждые 60 секунд по умолчанию. Интерфейс Airflow открывается на `http://localhost:8080` с пользователем `admin` и паролем из `AIRFLOW_ADMIN_PASSWORD`. Streamlit открывается на `http://localhost:8501`. Подключение с Windows к Vertica использует `127.0.0.1:5433`, база называется `social_network`.

| Компонент | Учётная запись Vertica | Доступ |
|---|---|---|
| Загрузчик Airflow | `social_loader` | Данные `stg`, `dv`, аудит загрузки `ops`, запись в три аналитические таблицы |
| Мониторинг | `social_monitor` | Наблюдения мониторинга `ops`, чтение системных представлений |
| Дашборд | `social_reader` | Чтение витрин `dm` |

Внутри Compose приложения получают `VERTICA_HOST`, `VERTICA_PORT`, `VERTICA_DATABASE`, `VERTICA_USER` и `VERTICA_PASSWORD`. Сборщик получает отдельную учётную запись `monitor` для чтения Airflow API v2. Airflow и Vertica используют именованные тома для метаданных, журналов, конфигурации и данных.

Основные версии закреплены в `compose.yaml`, `Dockerfile` и `requirements/`. Образ `opentext/vertica-k8s:25.4.0-0` используется для локальной одноузловой Vertica. Скрипт запуска поднимает Node Management Agent и создаёт базу через `vcluster` при первом старте. При следующем старте `vcluster` использует постоянный каталог базы и адрес узла `127.0.0.1` внутри контейнера. [Образ Vertica](https://hub.docker.com/r/opentext/vertica-k8s), [Airflow 3.2.2 в Docker](https://airflow.apache.org/docs/apache-airflow/3.2.2/howto/docker-compose/).

## Загрузка и проверка примеров

```powershell
docker compose exec -T airflow-scheduler airflow dags trigger social_network_load
```

После успешного завершения запуска в Airflow выполните сверку каталога и данных. Исходные CSV находятся в `task/` и доступны в контейнерах через `/project/task`.

```powershell
docker compose run --rm --no-deps vertica-init python -m scripts.acceptance catalog
docker compose run --rm --no-deps vertica-init python -m scripts.acceptance verify
```

Для проверки сохранности данных снимите контрольные суммы до и после пересоздания контейнеров. Выполняйте команды, когда загрузка завершена.

```powershell
$before = docker compose run --rm --no-deps vertica-init python -m scripts.acceptance snapshot persistence
docker compose --profile apps down
docker compose --profile apps up -d --wait --wait-timeout 180
$after = docker compose run --rm --no-deps vertica-init python -m scripts.acceptance snapshot persistence
if (($before -join "`n") -cne ($after -join "`n")) { throw 'Изменились контрольные суммы данных' }
```

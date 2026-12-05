# Хранилище социальной сети на Vertica

Практическое задание 2 включает Data Vault из девяти таблиц, три витрины активности и две системные витрины для контроля Airflow. Streamlit объединяет аналитику, расписания и статусы выполнения в одном интерфейсе. [Задание](task/task.txt), [исходная схема](task/schema.png).

## Архитектура

Python разбирает CSV и записывает нормализованные строки в `stg`. Airflow в режиме `LocalExecutor` управляет загрузкой `dv`, проверками и публикацией аналитики в `dm`. PostgreSQL хранит служебное состояние Airflow. Отдельный процесс мониторинга сопоставляет реестр ожидаемых задач с Airflow, сохраняет наблюдения в `ops` и обновляет системные витрины `dm`. Дашборд читает пять витрин через отдельное подключение Vertica.

| Интерфейс | Контракт |
|---|---|
| Data Vault и проверка каталога Vertica | [Таблицы, типы, ключи и связи](contracts/dv_schema.yaml) |
| CSV, промежуточный слой и загрузчик | [Поля CSV, правила разбора и назначения](contracts/source_mapping.yaml) |
| Аналитика, мониторинг и дашборд | [Пять витрин и их показатели](contracts/marts.yaml) |
| Повторная загрузка, история и неполные данные | [Решения по модели](docs/decisions.md) |
| Ожидаемые результаты на примерах | [Профиль источников](docs/source_profile.md) |

## Запуск стенда

Выполняйте команды из корня проекта в PowerShell с запущенным Docker Desktop в режиме Linux-контейнеров. При первом запуске создайте `.env` из `.env.example`.

```powershell
if (-not (Test-Path -LiteralPath .env)) { Copy-Item .env.example .env }
```

Заполните пароли и ключи в `.env` перед запуском. Дождитесь готовности Vertica и PostgreSQL, завершите инициализацию Vertica и примените SQL до старта планировщика Airflow.

```powershell
docker compose --profile apps config --quiet
docker compose up -d --wait --wait-timeout 180 vertica postgres
docker compose run --rm --build --no-deps vertica-init
docker compose run --rm --no-deps vertica-init python -m scripts.infra.db check
docker compose run --rm --no-deps vertica-init python -m scripts.infra.db apply
docker compose --profile apps up -d --build --wait --wait-timeout 180
docker compose --profile apps ps -a
```

По умолчанию Airflow доступен на `http://localhost:8080`, а Streamlit на `http://localhost:8501`. Настройка портов и повторный запуск с проверкой сохранности данных описаны в инструкции A1. [Запуск стенда в Windows](scripts/infra/README.md)

DAG `social_network_load` запускается каждые 15 минут по `Europe/Moscow`. Команда запуска вручную доступна после регистрации DAG в Airflow.

```powershell
docker compose exec -T airflow-scheduler airflow dags trigger social_network_load
```

При отсутствии новых файлов и ожидающих партий обработка завершается на стадии обнаружения. Если предыдущий запуск оставил партию в `stg` или остановился до публикации аналитики, DAG возобновляет обработку исходной партии. [Правила восстановления](docs/decisions.md#партии-и-время).

## Проверка

Независимая сверка исходных файлов выполняется без сервисов и внешних библиотек.

```powershell
py -m src.ingest --dry-run
py -m scripts.acceptance source
```

После первого успешного запуска DAG проверьте каталог Vertica и данные по исходным CSV. На примерах ожидаются 4 профиля, 9 описаний групп и 10 сообщений. В аналитике за весь период ожидаются 9 групп с сообщениями, 6 отправителей, 5 получателей и 11 участников переписки. Повторный запуск тех же файлов даёт те же количества бизнес-строк. [Контрольные числа](docs/source_profile.md#ожидания-для-первой-загрузки).

```powershell
docker compose run --rm --no-deps vertica-init python -m scripts.acceptance catalog
docker compose run --rm --no-deps vertica-init python -m scripts.acceptance verify
```

При сквозной проверке проследите один запуск от CSV до Streamlit. Затем проверьте отображение ошибки и повторной попытки, расхождения в расписании, отсутствующего планового запуска при остановленном планировщике и состояния `UNKNOWN` при сбое опроса. [Сценарии приёмки](task/AGENT_IMPLEMENTATION_PLAN_TASK_2.md).

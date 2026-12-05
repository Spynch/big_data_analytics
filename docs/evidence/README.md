# Приёмка задания 2

## Воспроизведение

Команды выполняются из корня проекта в PowerShell. Команда `source` строит контрольные результаты непосредственно из CSV с помощью стандартной библиотеки Python.

```powershell
py -3 -m scripts.acceptance source
py -3 -m unittest discover -s tests/e2e -v
```

Тест с `ACCEPTANCE_VERTICA=1` заполняет пустую Vertica и проверяет каталог, первую загрузку, точный повтор, историю и оба отката. Используйте отдельный Compose-проект с подготовленными таблицами. Пустоту тест проверяет перед записью. Пример портов и команды развёртывания приведены ниже. [Развёртывание проекта](../../README.md#запуск-стенда).

```powershell
$env:VERTICA_HOST_PORT = '15437'
docker compose --env-file .env -p bda-a7-warehouse up -d --wait vertica-init
docker compose --env-file .env -p bda-a7-warehouse run --rm --no-deps vertica-init python scripts/infra/db.py apply
$testVolume = $PWD.Path + '/tests:/project/tests:ro'
docker compose --env-file .env -p bda-a7-warehouse run --rm --no-deps -v $testVolume -e ACCEPTANCE_VERTICA=1 vertica-init python -m unittest discover -s tests/e2e -v
```

`snapshot persistence` выдаёт количество строк и SHA-256 по отсортированным строкам таблиц DV, трёх аналитических витрин и журналов загрузки. Сравните результаты до и после `docker compose --env-file .env -p bda-a7-warehouse restart vertica`. Для проверки повторной загрузки используйте `snapshot business`, который исключает время обновления аналитики. Для проверки отката витрин используйте `snapshot publication`, который включает время обновления и подписи. Каталог проверяется через `v_catalog.tables`, `columns`, `primary_keys` и `foreign_keys`. [Системный каталог Vertica](https://docs.vertica.com/25.4.x/en/sql-reference/system-tables/v-catalog-schema/).

## Демонстрация с Airflow и Streamlit

Подготовьте `.env` по инструкции проекта. Приведённые порты относятся к отдельному демонстрационному стенду. `sandbox` создаёт временные копии DAG, реестра и тестовых CSV. Compose монтирует их в отдельные контейнеры, поэтому проверки меняют только этот стенд. Интервал опроса на демонстрации составляет 5 секунд, порог устаревания составляет 30 секунд.

```powershell
$env:ACCEPTANCE_DIR = Join-Path ([System.IO.Path]::GetTempPath()) ('bda-a7-' + [guid]::NewGuid())
$env:VERTICA_HOST_PORT = '15438'
$env:AIRFLOW_HOST_PORT = '18088'
$env:DASHBOARD_HOST_PORT = '18508'
py -3 -m scripts.acceptance.sandbox $env:ACCEPTANCE_DIR prepare
$a7 = @('--env-file', '.env', '-p', 'bda-a7-demo', '-f', 'compose.yaml', '-f', 'scripts/acceptance/compose.yaml', '--profile', 'apps')
$inbox = Join-Path $env:ACCEPTANCE_DIR 'inbox'
function Verify-A7 { docker compose @a7 run --rm --no-deps vertica-init python -m scripts.acceptance @args; if ($LASTEXITCODE) { throw 'Проверка A7 завершилась ошибкой' } }
function Trigger-A7($id) { docker compose @a7 exec -T airflow-scheduler airflow dags trigger -r $id social_network_load; if ($LASTEXITCODE) { throw 'Не удалось запустить DAG' } }
docker compose @a7 up -d --wait vertica-init airflow-api-server airflow-dag-processor
docker compose @a7 run --rm --no-deps vertica-init python scripts/infra/db.py apply
docker compose @a7 up -d --wait airflow-scheduler monitoring dashboard
```

Для демонстрации первичной загрузки и восстановления после коммита staging поместите исходные файлы в папку приёма между плановыми запусками. Флаг `fail-vault` завершает задачу `load_vault` ошибкой. После удаления флага не меняйте байты файлов. Новый запуск должен опубликовать исходную партию.

```powershell
New-Item -ItemType File -Path (Join-Path $inbox 'fail-vault') | Out-Null
Copy-Item -LiteralPath 'task/people.csv','task/groups.csv','task/chats.csv' -Destination $inbox
Trigger-A7 'manual__a7_b1'
Verify-A7 status execution --task load_staging --run-id 'manual__a7_b1' --expect SUCCESS --wait 90
Verify-A7 status execution --task load_vault --run-id 'manual__a7_b1' --expect FAILED --require-log --wait 90
Verify-A7 status execution --task refresh_analytics --run-id 'manual__a7_b1' --expect UPSTREAM_FAILED --wait 90
Verify-A7 verify --scope stage
Remove-Item -LiteralPath (Join-Path $inbox 'fail-vault')
Trigger-A7 'manual__a7_b2'
Verify-A7 status execution --task refresh_analytics --run-id 'manual__a7_b2' --expect SUCCESS --wait 90
Verify-A7 catalog
Verify-A7 verify
$baseline = Verify-A7 snapshot business
Trigger-A7 'manual__a7_replay'
Verify-A7 status execution --task discover_files --run-id 'manual__a7_replay' --expect SKIPPED --wait 90
$replay = Verify-A7 snapshot business
if (($baseline -join "`n") -cne ($replay -join "`n")) { throw 'Данные изменились при повторе' }
```

Для проверки повторной попытки скопируйте `fixtures/partial/chats.csv` в `$inbox` под именем `chats.csv` и создайте там пустой файл `retry-vault`. Запустите `manual__a7_retry`. Задача `load_vault` должна показать `UP_FOR_RETRY` на первой попытке, затем `SUCCESS` с номером попытки не менее двух и сохранённой предыдущей попыткой. После прогона удалите флаг.

```powershell
Verify-A7 status execution --task load_vault --run-id 'manual__a7_retry' --expect UP_FOR_RETRY --require-log --wait 90
Verify-A7 status execution --task load_vault --run-id 'manual__a7_retry' --expect SUCCESS --min-attempt 2 --prior-retry --require-log --wait 90
```

Затем загрузите `fixtures/refresh/chats.csv` с флагом `fail-before-publish`. После `SUCCESS` задачи `load_vault` и `FAILED` задачи `refresh_analytics` сверка `snapshot publication` должна показать прежнюю публикацию. Удалите флаг и запустите новый DAG с теми же файлами. Повторите с `fixtures/after_publish/chats.csv` и `fail-after-publish`. Во втором случае новые строки витрин уже видны, а следующий запуск должен завершить публикацию с тем же содержимым. Для сверки результата используйте `verify --scope marts` и передайте для каждого добавленного CSV `--extra-chats /acceptance/fixtures/<сценарий>/chats.csv`.

На завершение загрузок приходится проверка `fixtures/conflict/chats.csv`. Запомните `snapshot business`, загрузите файл с прежним `msg_id` и другой группой и проверьте ошибку `MESSAGE_GROUP_CONFLICT` в журнале `load_vault`. Убедитесь, что снимок совпадает и `refresh_analytics` имеет статус `UPSTREAM_FAILED`. Стенд хранит проблемную партию для расследования, поэтому выполняйте этот сценарий после успешных загрузок.

Для проверки расписаний изменяйте копию DAG. Перед каждым изменением запоминайте `$since = [DateTime]::UtcNow.ToString('o')`. Дождитесь актуального результата, передав `--since $since --wait 90`.

| Изменение | Команда после изменения |
|---|---|
| `py -3 -m scripts.acceptance.sandbox $env:ACCEPTANCE_DIR dag --cron '*/17 * * * *'` | `Verify-A7 status schedule --task load_vault --expect SCHEDULE_MISMATCH` |
| `py -3 -m scripts.acceptance.sandbox $env:ACCEPTANCE_DIR dag --mode missing-task` | `Verify-A7 status schedule --task validate_vault --expect MISSING_TASK` |
| `py -3 -m scripts.acceptance.sandbox $env:ACCEPTANCE_DIR dag --mode invalid-cron` | `Verify-A7 status schedule --task load_vault --expect INVALID_CRON IMPORT_ERROR` |

Восстановите DAG командой `py -3 -m scripts.acceptance.sandbox $env:ACCEPTANCE_DIR dag`. Для проверки отсутствующего запуска остановите только `airflow-scheduler` после успешного опроса. Укажите ближайший ожидаемый слот UTC и дождитесь окончания задержки `start_grace_seconds`. В демонстрационной копии можно поставить `*/1 * * * *` в DAG и реестре и уменьшить задержку до 5 секунд. API и сборщик должны продолжать работать.

```powershell
docker compose @a7 stop airflow-scheduler
$nextMinute = [long]([Math]::Floor([DateTimeOffset]::UtcNow.ToUnixTimeSeconds() / 60) + 1) * 60
$slot = [DateTimeOffset]::FromUnixTimeSeconds($nextMinute).ToString('yyyy-MM-ddTHH:mm:ssZ')
Verify-A7 status execution --task load_vault --slot $slot --expect MISSING_RUN --wait 100
docker compose @a7 stop airflow-api-server
Verify-A7 status schedule --task load_vault --expect UNKNOWN --wait 60
docker compose @a7 start airflow-api-server
```

После нового успешного опроса остановите `monitoring`. Через 30 секунд `status schedule --task load_vault --expect UNKNOWN --wait 60` должен показать, что данные устарели, а время наблюдения останется прежним. Запустите мониторинг и планировщик после проверки.

Чтобы проверить смену JWT, запустите мониторинг с правильными учётными данными и дождитесь `OK`. Назначьте временное значение `AIRFLOW_JWT_SECRET` в сеансе PowerShell и пересоздайте только API. Сверьте идентификатор и время запуска контейнера `monitoring` до и после. После отказа со старым JWT обе витрины должны показать новые наблюдения. При проверке неверного пароля остановите постоянный сборщик и запустите одну попытку с тестовым паролем. Ожидается код выхода 1 и `UNKNOWN` в обеих витринах. Затем запустите постоянный сборщик с его штатными настройками.

```powershell
$env:AIRFLOW_JWT_SECRET = [guid]::NewGuid().ToString('N') + [guid]::NewGuid().ToString('N')
docker compose @a7 up -d --force-recreate --no-deps --wait airflow-api-server
docker compose @a7 stop monitoring
docker compose @a7 run --rm --no-deps -e AIRFLOW_API_PASSWORD=a7_invalid_probe monitoring python -m src.monitoring --once
docker compose @a7 start monitoring
```

В Streamlit откройте `http://localhost:18508`, `/schedules` и `/executions`. На странице выполнений включите «Только проблемные» и откройте журнал проблемной задачи. Возраст наблюдений виден над таблицами мониторинга.

## Результаты реальных прогонов A7

Сквозные сценарии выполнялись в отдельном Compose-проекте `big-data-analytics-a7-dag`. Четыре автоматических теста прошли на чистой Vertica 25.4.0-0. Для Airflow использовалась версия 3.2.2. Время наблюдений ниже указано в UTC за 4 декабря 2026 года, что соответствует ночи 5 декабря в Москве.

| Сценарий | Результат |
|---|---|
| Каталог Vertica | PASS. 9 таблиц, 48 колонок, 6 колонок первичных ключей, 7 колонок объявленных FK. |
| Первичная загрузка | PASS. `stg` содержит 4 человека, 9 групп и 10 сообщений. DV в порядке хабы, линки, сателлиты содержит `24/15/10`, `9/20/10`, `4/9/10`. В витринах группы, люди, дни соответственно `10/18/9` строк. |
| Обёрнутый CSV и нулевой ID | PASS. Обработаны сообщения `0, 1, 5, 8, 9`. Сверены текст, микросекунды, исходная строка времени, SHA-256 и номера записей. Сохранены сообщение `0` и профиль `0`. |
| Ожидаемая неполнота | PASS. 20 хабов людей без профиля, включая всех 11 участников переписки, и 6 групп с сообщениями без описания. Дневные витрины сохранили все 10 сообщений. |
| Метрики | PASS. 10 сообщений, 9 групп, 6 отправителей, 5 получателей и 11 участников за период. По людям 10 отправленных и 10 полученных. Сверены строки каждого дня. Дашборд считает группы за период по уникальным `group_id`. |
| Повтор и история | PASS. Повторный запуск `manual__a7_replay` дал `SKIPPED` для обнаружения файлов, снимок бизнес-строк совпал. Прямой повтор файла зарегистрирован как `DUPLICATE`. A → B → A добавило две версии профиля при прежнем хабе. |
| Частичная запись DV | PASS. Исключение после записи хабов и линков оставило снимок таблиц и журналов прежним. Повтор той же партии добавил сообщение 10 ровно один раз. |
| Staging COMMIT → отказ DV → новый DAG | PASS. `scheduled__2026-12-04T22:30:00+00:00` дал `load_staging SUCCESS`, `load_vault FAILED`, `refresh_analytics UPSTREAM_FAILED`. Staging был заполнен, DV и аналитика пусты. На тех же байтах `manual__a7_b2` завершил публикацию в 22:44:08. |
| Ошибка пересчёта аналитики | PASS. Ошибка SQL на второй витрине после записи первой привела к откату. Хеши, подписи и `refreshed_at` предыдущей публикации сохранились. Исправление SQL позволило опубликовать обновлённые результаты. |
| DV COMMIT → отказ до публикации | PASS. `manual__a7_before_publish` записал сообщение 11 в DV, оставив предыдущие витрины. В следующем `manual__a7_before_recovery` публикация завершилась в 22:47:13. |
| COMMIT витрин → отказ до отметки партии | PASS. В `manual__a7_after_publish` витрины включали сообщение 12 после отказа задачи. `manual__a7_after_recovery` завершился в 22:47:58 с тем же содержимым бизнес-строк. |
| Реальная повторная попытка | PASS. `manual__a7_retry` показал `UP_FOR_RETRY` для `load_vault` на попытке 1 в 22:45:03 и `SUCCESS` на попытке 2 в 22:45:38. В витрине сохранилась история первой попытки и присутствовала ссылка на журнал. |
| Длительная задача | PASS. `manual__a7_group_conflict` контролируемо задержал первую попытку. Витрина показала `LONG_RUNNING` в 22:49:15 при пороге 10 секунд. |
| Конфликт группы сообщения | PASS. Задача `load_vault` отклонила перенос `msg_id=0`, журнал содержит `MESSAGE_GROUP_CONFLICT`. После третьей попытки `load_vault` получил `FAILED`, а `refresh_analytics` получил `UPSTREAM_FAILED`. Снимок бизнес-строк совпал с предыдущим. |
| CRON и состав задач | PASS. На актуальной версии DAG у всех шести задач был статус `OK` с зоной `Europe/Moscow`. Фактический `*/17` дал `SCHEDULE_MISMATCH`. Переименование `validate_vault` дало `MISSING_TASK` и `UNEXPECTED_TASK`. Недопустимый CRON дал `IMPORT_ERROR`. |
| Остановка планировщика | PASS. Слот `2026-12-04T22:54:00Z` получил `MISSING_RUN` в 22:54:05 при работающих API и сборщике. Поля `run_id` и номера попытки пусты. |
| Недоступность API | PASS. При остановленном API строки расписания и исполнения показали `UNKNOWN` с последним успешным наблюдением 22:54:10. |
| Устаревший сборщик | PASS. При работающем API остановка сборщика перевела обе витрины в `UNKNOWN`. Последняя отметка 22:55:47 сохранилась. Streamlit отобразил предупреждение об устаревании. |
| Пересоздание API со сменой JWT | PASS после исправления A4. До исправления API возвращал HTTP 403 за JWT со старой подписью и состояние оставалось `UNKNOWN` до перезапуска сборщика. После исправления отказ старого JWT сопровождался успешным `POST /auth/token`. Витрины снова получили `OK` в 22:57:46 и `SUCCESS` в 22:57:51 при прежнем контейнере и неизменном времени запуска сборщика. |
| Некорректные учётные данные | PASS. Разовый опрос с неверным паролем получил HTTP 401 и код выхода 1. Обе витрины сохранили факт предыдущего наблюдения и показали `UNKNOWN`. |
| Перезапуск контейнера | PASS. Снимки DV, аналитики, `stg.load_batches`, `stg.source_files`, `stg.source_records`, `ops.dv_batches` и `ops.dv_files` совпали. В журнале сохранились 6 партий и 50 записей обработки. |

Дополнительные прогоны владельцев компонентов. A2 подтвердил сохранение сложного текста и исходных времён, 23 записи `DUPLICATE` при повторной поставке, откат записи и защиту от конкурирующих вставок. Его проверка `B1/B2` показала выбор исходной партии при журнале дублей. A3 подтвердил конкурентный повтор, CLI-восстановление и конфликты группы и времени. A5 подтвердил откат при отказе на третьей витрине, текущие подписи и самопереписку. [Промежуточный слой](../../src/ingest/README.md), [аналитические витрины](../../sql/dm/analytics/README.md).

[Аналитика после публикации трёх контрольных сообщений](a7-analytics.png) · [Расхождение CRON](a7-schedules.png) · [Проблемные выполнения и ссылки на журналы](a7-executions.png) · [Устаревший сборщик](a7-stale.png)

В отдельном прогоне A6 проверены исторический период, группа `0`, пауза DAG, переход из Streamlit в реальный журнал Airflow и автоматическое обновление двух системных страниц. [Визуальный протокол A6 и восемь снимков](a6/protocol.md).

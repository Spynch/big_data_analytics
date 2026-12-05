"""Read-only acceptance checks against the warehouse and monitoring marts."""

import json
from collections import Counter, defaultdict
from datetime import date, datetime, timezone
from hashlib import sha256

from .source import CHANGED_NAME


DAG_ID = "social_network_load"
RECORD_SOURCE = "social_network"
MART_FIELDS = {
    "group_activity_daily": (
        "activity_date", "group_id", "message_count", "sender_count", "recipient_count", "participant_count",
    ),
    "person_activity_daily": ("activity_date", "person_id", "sent_count", "received_count", "active_group_count"),
    "message_activity_daily": (
        "activity_date", "message_count", "active_group_count", "sender_count", "participant_count",
    ),
}


class CheckFailure(Exception):
    pass


def require(condition, detail):
    if not condition:
        raise CheckFailure(detail)


def same_rows(label, actual, expected):
    actual_rows, expected_rows = Counter(actual), Counter(expected)
    missing, extra = expected_rows - actual_rows, actual_rows - expected_rows
    require(not missing and not extra, f"{label}: {missing.total()} missing, {extra.total()} unexpected rows")
    return actual_rows.total()


def query(connection, sql):
    with connection.cursor() as cursor:
        cursor.execute(sql)
        return [tuple(row) for row in cursor.fetchall()]


def identifier(name):
    return '"' + name.replace('"', '""') + '"'


def table(connection, relation, columns=(), suffix=""):
    projection = ", ".join(map(identifier, columns)) if columns else "*"
    relation = ".".join(map(identifier, relation.split(".")))
    return query(connection, f"SELECT {projection} FROM {relation} {suffix}")


def catalog(connection, contract):
    tables = contract["tables"]
    same_rows("dv tables", query(connection, "SELECT table_name FROM v_catalog.tables WHERE table_schema = 'dv'"),
              [(name,) for name in tables])
    columns = query(connection, """
        SELECT table_name, column_name, is_nullable FROM v_catalog.columns WHERE table_schema = 'dv'
    """)
    same_rows("dv columns", columns, [
        (name, column, spec["nullable"])
        for name, definition in tables.items() for column, spec in definition["columns"].items()
    ])
    primary = query(connection, """
        SELECT table_name, column_name, ordinal_position FROM v_catalog.primary_keys WHERE table_schema = 'dv'
    """)
    same_rows("dv primary keys", [(t, c, int(p)) for t, c, p in primary], [
        (name, column, position)
        for name, definition in tables.items() for position, column in enumerate(definition["primary_key"], 1)
    ])
    foreign = query(connection, """
        SELECT table_name, column_name, reference_table_schema, reference_table_name, reference_column_name
        FROM v_catalog.foreign_keys WHERE table_schema = 'dv'
    """)
    same_rows("dv foreign keys", foreign, [
        (*edge["from"].split("."), "dv", *edge["to"].split(".")) for edge in contract["foreign_keys"]
    ])
    return {"tables": len(tables), "columns": len(columns), "primary_key_columns": len(primary),
            "foreign_key_columns": len(foreign)}


def staging(connection, source, directory):
    result = {}
    records = []
    files = []
    for kind, primary in (("people", "person_id"), ("groups", "group_id"), ("chats", "msg_id")):
        filename = f"{kind}.csv"
        digest = sha256((directory / filename).read_bytes()).hexdigest()
        source_id = "msg_id" if kind == "chats" else "id"
        result[kind] = same_rows(f"stg.{kind}", table(connection, f"stg.{kind}", (
            primary, "file_name", "file_sha256", "record_number",
        )), [
            (int(row[source_id]), filename, digest, index)
            for index, row in enumerate(getattr(source, kind), 1)
        ])
        records.extend(
            (filename, digest, index, "ACCEPTED", None,
             kind == "chats" and int(row[source_id]) in source.wrapped_ids)
            for index, row in enumerate(getattr(source, kind), 1)
        )
        wrapped = len(source.wrapped_ids) if kind == "chats" else 0
        files.append((filename, digest, "LOADED", result[kind], 0, 0, wrapped))

    same_rows("stg.source_files", table(connection, "stg.source_files", (
        "file_name", "file_sha256", "status", "accepted_count", "rejected_count", "duplicate_count", "wrapped_count",
    )), files)
    same_rows("stg.source_records", table(connection, "stg.source_records", (
        "file_name", "file_sha256", "record_number", "outcome", "rejection_reason", "was_wrapped",
    )), records)

    same_rows("stg.chats raw time", table(connection, "stg.chats", ("msg_id", "msg_time_raw")), [
        (int(row["msg_id"]), row["msg_time"]) for row in source.chats
    ])
    same_rows("stg.people registration", table(connection, "stg.people", ("person_id", "registration_date")), [
        (int(row["id"]), optional_datetime(row["registration_date"])) for row in source.people
    ])
    return result


def optional_datetime(value):
    return datetime.fromisoformat(value) if value else None


def hash_key(domain, *ids):
    return sha256("|".join([RECORD_SOURCE, domain, *map(str, ids)]).encode("utf-8")).hexdigest()


def vault(connection, source, history):
    groups = {int(row["id"]): row for row in source.groups}
    owners = {(int(row["owner_id"]), group) for group, row in groups.items()}
    messages = source.messages.values()
    participant_pairs = {(person, msg.id) for msg in messages for person in (msg.sender, msg.recipient)}
    people_ids = source.people_ids | {person for person, _ in owners | participant_pairs}
    group_ids = source.group_ids | {msg.group for msg in messages}

    expectations = {
        "h_people": (("hk_person_id", "person_id"), [(hash_key("person", person), person) for person in people_ids]),
        "h_groups": (("hk_group_id", "group_id", "created_date"), [
            (hash_key("group", group), group, optional_datetime(groups.get(group, {}).get("created_date")))
            for group in group_ids
        ]),
        "h_chats": (("hk_msg_id", "msg_id", "msg_time"), [
            (hash_key("message", msg.id), msg.id, msg.time) for msg in messages
        ]),
        "l_chat_owners": (("hk_l_owner_id", "hk_person_id", "hk_group_id"), [
            (hash_key("chat_owner", person, group), hash_key("person", person), hash_key("group", group))
            for person, group in owners
        ]),
        "l_person_chat": (("hk_l_person_chat", "hk_person_id", "hk_msg_id"), [
            (hash_key("person_chat", person, msg), hash_key("person", person), hash_key("message", msg))
            for person, msg in participant_pairs
        ]),
        "l_groups": (("hk_l_group_id", "hk_msg_id", "hk_group_id"), [
            (hash_key("message_group", msg.id, msg.group), hash_key("message", msg.id), hash_key("group", msg.group))
            for msg in messages
        ]),
        "s_group_info": (("hk_group_id", "title", "status"), [
            (hash_key("group", group), row["group_name"] or None, None) for group, row in groups.items()
        ]),
        "s_chat_info": (("hk_msg_id", "text_msg", "msg_from", "msg_to", "status"), [
            (hash_key("message", msg.id), msg.text, msg.sender, msg.recipient, None) for msg in messages
        ]),
    }
    counts = {}
    for name, (fields, rows) in expectations.items():
        counts[name] = same_rows(f"dv.{name}", table(connection, f"dv.{name}", (*fields, "source")), [
            (*row, RECORD_SOURCE) for row in rows
        ])

    versions = defaultdict(list)
    for person, loaded_at, *profile in table(connection, "dv.s_person_info", (
        "hk_person_id", "load_date", "name", "date_of_birthday", "country", "phone", "e-mail", "source",
    ), "ORDER BY hk_person_id, load_date"):
        require(not versions[person] or versions[person][-1][0] < loaded_at,
                "dv.s_person_info: load_date must strictly increase within a profile")
        versions[person].append((loaded_at, tuple(profile)))

    expected_profiles = {}
    for index, person in enumerate(source.people):
        initial = person["name"] or None
        names = [initial]
        if index == 0 and history != "initial":
            names.append(CHANGED_NAME)
            if history == "restored":
                names.append(initial)
        attributes = (
            date.fromisoformat(person["date_of_birthday"]) if person["date_of_birthday"] else None,
            person["country"] or None, person["phone"] or None, person["e-mail"] or None,
        )
        expected_profiles[hash_key("person", int(person["id"]))] = [
            (name, *attributes, RECORD_SOURCE) for name in names
        ]
    require(expected_profiles == {person: [profile for _, profile in rows] for person, rows in versions.items()},
            "dv.s_person_info: wrong profile attributes or version sequence")
    counts["s_person_info"] = sum(map(len, versions.values()))
    return counts


def marts(connection, source):
    counts = {}
    publication_times = set()
    for name, expected in source.daily_metrics().items():
        rows = table(connection, f"dm.{name}", (*MART_FIELDS[name], "refreshed_at"))
        counts[name] = same_rows(f"dm.{name}", [tuple(row[:-1]) for row in rows], expected)
        publication_times.update(row[-1] for row in rows)
    require(len(publication_times) == 1 and None not in publication_times,
            "analytics marts must have a single non-null publication time")
    return counts


def snapshot(connection, contract, scope, journal):
    relations = {}
    if scope in {"business", "persistence"}:
        relations.update({f"dv.{name}": tuple(spec["columns"]) for name, spec in contract["tables"].items()})
    if scope in {"business", "publication", "persistence"}:
        for name, fields in MART_FIELDS.items():
            # Compare labels as well. A valid replay may republish the same metrics at a new time.
            label = {"group_activity_daily": ("group_title",), "person_activity_daily": ("person_name",)}
            cols = (*fields, *label.get(name, ())) if scope == "business" else ()
            relations[f"dm.{name}"] = cols
    if scope == "persistence":
        relations.update({name: () for name in journal})

    result = {}
    for relation, columns in sorted(relations.items()):
        rows = table(connection, relation, columns)
        data = sorted(json.dumps(row, ensure_ascii=False, default=str) for row in rows)
        result[relation] = {"rows": len(rows), "sha256": sha256("\n".join(data).encode("utf-8")).hexdigest()}
    return {"scope": scope, "relations": result}


def utc(value):
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def check_status(connection, args):
    if args.kind == "schedule":
        rows = table(connection, "dm.sys_schedule_audit", ("task_id", "status", "observed_at"),
                     f"WHERE dag_id = '{DAG_ID}'")
        selected = [(status, observed_at) for task, status, observed_at in rows if task == args.task]
        require(len(selected) == 1, f"schedule: expected one row for task {args.task}, got {len(selected)}")
        status, observed_at = selected[0]
        require(status in args.expect, f"schedule {args.task}: got {status}, expected {args.expect}")
        require_observation(observed_at, args.since)
        return {"task": args.task, "status": status, "observed_at": observed_at}

    rows = table(connection, "dm.sys_execution_status", (
        "task_id", "run_id", "expected_run_id", "run_type", "map_index", "try_number", "scheduled_at",
        "status", "observed_at", "log_url",
    ), f"WHERE dag_id = '{DAG_ID}'")
    selected = [row for row in rows if row[0] == args.task and (
        (row[1] == args.run_id and row[4] == -1) if args.run_id is not None
        else (row[1] is None and row[2] == args.slot)
    )]
    require(selected, f"execution {args.task}: no matching rows")
    if args.slot is not None:
        require(len(selected) == 1 and selected[0][3:6] == ("SCHEDULED", None, None)
                and selected[0][6] is not None and utc(selected[0][6]).strftime("%Y-%m-%dT%H:%M:%SZ") == args.slot,
                "execution: expected one scheduled slot without a run or attempt")
    latest = max(selected, key=lambda row: row[5] if row[5] is not None else -1)
    task, run_id, slot, _, _, attempt, _, status, observed_at, log_url = latest
    require(status in args.expect, f"execution {task}: got {status}, expected {args.expect}")
    require_observation(observed_at, args.since)
    if args.min_attempt is not None:
        require(attempt is not None and attempt >= args.min_attempt, "execution: attempt number below expected")
    if args.prior_retry:
        prior = [row for row in selected if row[5] is not None and attempt is not None and row[5] < attempt]
        require(any(row[7] in {"FAILED", "UP_FOR_RETRY"} for row in prior), "execution: earlier failed/retry attempt missing")
    if args.require_log:
        require(log_url and log_url.startswith(("http://", "https://")), "execution: expected a link to the log")
    return {"task": task, "run_id": run_id, "slot": slot, "attempt": attempt, "status": status,
            "observed_at": observed_at}


def require_observation(observed_at, since):
    if since is not None:
        require(observed_at is not None and utc(observed_at) >= since, "monitoring observation predates scenario")

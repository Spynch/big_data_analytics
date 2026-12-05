"""Independent acceptance oracle for the supplied social-network CSVs."""

import csv
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime
from io import StringIO
from pathlib import Path


HEADERS = {
    "people": ("id", "name", "registration_date", "country", "date_of_birthday", "phone", "e-mail"),
    "groups": ("id", "owner_id", "group_name", "created_date"),
    "chats": ("msg_id", "msg_time", "msg_from", "msg_to", "text_message", "msg_group_id"),
}
VAULT_COUNTS = {
    "h_people": 24, "h_groups": 15, "h_chats": 10,
    "l_chat_owners": 9, "l_person_chat": 20, "l_groups": 10,
    "s_person_info": 4, "s_group_info": 9, "s_chat_info": 10,
}
CHANGED_NAME = "Проверка A7"


@dataclass(frozen=True)
class Message:
    id: int
    time: datetime
    sender: int
    recipient: int
    text: str
    group: int


def read_csv(path, kind):
    rows = []
    wrapped = []
    with path.open(encoding="cp1251", newline="") as stream:
        reader = csv.reader(stream, strict=True)
        if tuple(next(reader, ())) != HEADERS[kind]:
            raise ValueError(f"{path}: unexpected CSV header")
        for number, row in enumerate(reader, 2):
            if kind == "chats" and len(row) == 1:
                inner = list(csv.reader(StringIO(row[0], newline=""), strict=True))
                if len(inner) != 1:
                    raise ValueError(f"{path}: expected one nested CSV record in record {number}")
                row = inner[0]
                wrapped.append(number)
            if len(row) != len(HEADERS[kind]):
                raise ValueError(f"{path}: wrong field count in record {number}")
            rows.append(dict(zip(HEADERS[kind], row)))
    return rows, wrapped


def messages(rows):
    return {
        int(row["msg_id"]): Message(
            int(row["msg_id"]), datetime.fromisoformat(row["msg_time"][:26]),
            int(row["msg_from"]), int(row["msg_to"]), row["text_message"],
            int(row["msg_group_id"]),
        )
        for row in rows
    }


class Source:
    def __init__(self, directory):
        self.people, _ = read_csv(directory / "people.csv", "people")
        self.groups, _ = read_csv(directory / "groups.csv", "groups")
        self.chats, wrapped = read_csv(directory / "chats.csv", "chats")
        self.messages = messages(self.chats)
        self.wrapped_ids = [int(self.chats[number - 2]["msg_id"]) for number in wrapped]

    @property
    def people_ids(self):
        return {int(row["id"]) for row in self.people}

    @property
    def group_ids(self):
        return {int(row["id"]) for row in self.groups}

    def add_messages(self, path):
        rows, _ = read_csv(path, "chats")
        extra = messages(rows)
        if len(extra) != len(rows) or extra.keys() & self.messages.keys():
            raise ValueError(f"{path}: acceptance message IDs must be new and unique")
        self.messages.update(extra)

    def summary(self):
        all_messages = tuple(self.messages.values())
        senders = {message.sender for message in all_messages}
        recipients = {message.recipient for message in all_messages}
        participants = senders | recipients
        active_groups = {message.group for message in all_messages}
        owners = {int(row["owner_id"]) for row in self.groups}
        vault = {
            "h_people": len(self.people_ids | participants | owners),
            "h_groups": len(self.group_ids | active_groups),
            "h_chats": len(all_messages),
            "l_chat_owners": len({(row["id"], row["owner_id"]) for row in self.groups}),
            "l_person_chat": sum(len({message.sender, message.recipient}) for message in all_messages),
            "l_groups": len(all_messages),
            "s_person_info": len(self.people),
            "s_group_info": len(self.groups),
            "s_chat_info": len(all_messages),
        }
        return {
            "source_rows": dict(people=len(self.people), groups=len(self.groups), chats=len(self.chats)),
            "wrapped_message_ids": self.wrapped_ids,
            "zero_message_id": 0 in self.messages,
            "vault_rows": vault,
            "analytics": {
                "messages": len(all_messages), "senders": len(senders), "recipients": len(recipients),
                "participants": len(participants), "groups": len(active_groups),
                "sent": len(all_messages), "received": len(all_messages),
            },
            "expected_incompleteness": {
                "people_hubs_without_profile": vault["h_people"] - len(self.people_ids),
                "participants_without_profile": len(participants - self.people_ids),
                "groups_with_messages_without_description": len(active_groups - self.group_ids),
            },
        }

    def daily_metrics(self):
        by_day = defaultdict(list)
        by_group = defaultdict(list)
        by_person = defaultdict(list)
        for message in self.messages.values():
            day = message.time.date()
            by_day[day].append(message)
            by_group[day, message.group].append(message)
            for person in {message.sender, message.recipient}:
                by_person[day, person].append(message)

        groups = []
        for (day, group), records in by_group.items():
            senders = {message.sender for message in records}
            recipients = {message.recipient for message in records}
            groups.append((day, group, len(records), len(senders), len(recipients), len(senders | recipients)))

        people = []
        for (day, person), records in by_person.items():
            sent = sum(message.sender == person for message in records)
            received = sum(message.recipient == person for message in records)
            people.append((day, person, sent, received, len({message.group for message in records})))

        days = []
        for day, records in by_day.items():
            senders = {message.sender for message in records}
            participants = senders | {message.recipient for message in records}
            days.append((day, len(records), len({message.group for message in records}), len(senders), len(participants)))

        return {"group_activity_daily": groups, "person_activity_daily": people, "message_activity_daily": days}


def assert_reference(source):
    expected = {
        "source_rows": {"people": 4, "groups": 9, "chats": 10},
        "wrapped_message_ids": [0, 1, 5, 8, 9],
        "zero_message_id": True,
        "vault_rows": VAULT_COUNTS,
        "analytics": {
            "messages": 10, "senders": 6, "recipients": 5, "participants": 11, "groups": 9,
            "sent": 10, "received": 10,
        },
        "expected_incompleteness": {
            "people_hubs_without_profile": 20,
            "participants_without_profile": 11,
            "groups_with_messages_without_description": 6,
        },
    }
    for metric, actual in source.summary().items():
        if actual != expected[metric]:
            raise ValueError(f"{metric}: expected {expected[metric]!r}; got {actual!r}")


def write_fixtures(source, destination):
    # Split the restore into its own one-row file so its bytes differ from the original.
    original = source.people[0]
    first_chat = source.chats[0]
    next_id = max(source.messages) + 1
    other_group = next(row["msg_group_id"] for row in source.chats if row["msg_group_id"] != first_chat["msg_group_id"])
    fixtures = {
        "changed": ("people", dict(original, name=CHANGED_NAME)),
        "restored": ("people", original),
        "partial": ("chats", dict(first_chat, msg_id=str(next_id), text_message="A7 partial load")),
        "refresh": ("chats", dict(first_chat, msg_id=str(next_id + 1), text_message="A7 refresh rollback")),
        "after_publish": ("chats", dict(first_chat, msg_id=str(next_id + 2), text_message="A7 refresh acknowledgement")),
        "conflict": ("chats", dict(first_chat, msg_group_id=other_group)),
    }
    destination.mkdir(parents=True, exist_ok=False)
    for scenario, (kind, row) in fixtures.items():
        folder = destination / scenario
        folder.mkdir()
        with (folder / f"{kind}.csv").open("w", encoding="cp1251", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=HEADERS[kind])
            writer.writeheader()
            writer.writerow(row)
    return {"person_id": int(original["id"]), "partial_message_id": next_id, "refresh_message_id": next_id + 1}

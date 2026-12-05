import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from scripts.acceptance import checks
from scripts.acceptance.__main__ import JOURNAL, ROOT, read_contract
from scripts.acceptance.source import CHANGED_NAME, Source, assert_reference, read_csv, write_fixtures


class SourceAcceptance(unittest.TestCase):
    def test_reference(self):
        source = Source(ROOT / "task")
        assert_reference(source)
        self.assertEqual(source.messages[0].time.microsecond, 363384)
        metrics = source.daily_metrics()
        self.assertEqual(sum(row[1] for row in metrics["message_activity_daily"]), 10)
        self.assertEqual(sum(row[2] for row in metrics["group_activity_daily"]), 10)
        self.assertEqual(sum(row[2] for row in metrics["person_activity_daily"]), 10)
        self.assertEqual(sum(row[3] for row in metrics["person_activity_daily"]), 10)
        self.assertEqual(len({row[1] for row in metrics["group_activity_daily"]}), 9)
        self.assertGreater(sum(row[3] for row in metrics["message_activity_daily"]), source.summary()["analytics"]["senders"])

    def test_incremental_fixtures(self):
        source = Source(ROOT / "task")
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "fixtures"
            ids = write_fixtures(source, path)
            changed, _ = read_csv(path / "changed" / "people.csv", "people")
            restored, _ = read_csv(path / "restored" / "people.csv", "people")
            self.assertEqual(restored, source.people[:1])
            self.assertEqual(changed, [dict(source.people[0], name=CHANGED_NAME)])
            self.assertNotEqual((path / "restored" / "people.csv").read_bytes(),
                                (ROOT / "task" / "people.csv").read_bytes())
            source.add_messages(path / "partial" / "chats.csv")
            source.add_messages(path / "refresh" / "chats.csv")
            self.assertEqual(set(source.messages), {*range(10), ids["partial_message_id"], ids["refresh_message_id"]})
            self.assertEqual(source.summary()["analytics"]["messages"], 12)

    def test_row_comparison_rejects_duplicate_with_unchanged_total(self):
        with self.assertRaisesRegex(checks.CheckFailure, "1 missing, 1 unexpected"):
            checks.same_rows("test", [(0,), (0,)], [(0,), (1,)])


@unittest.skipUnless(os.environ.get("ACCEPTANCE_VERTICA") == "1", "requires an empty, initialized Vertica acceptance DB")
class VerticaAcceptance(unittest.TestCase):
    def test_load_replay_history_and_transaction_recovery(self):
        import vertica_python

        from scripts.infra.db import connect
        from src.ingest import discover_files, load_batch, parse_file
        from src.marts import refresh
        from src.vault import load

        source_dir = ROOT / "task"
        source = Source(source_dir)
        assert_reference(source)
        contract = read_contract()

        def capture(scope):
            with connect() as connection:
                return checks.snapshot(connection, contract, scope, JOURNAL)

        def stage(path, duplicate=False):
            batch_id = str(uuid4())
            files = [parse_file(file) for file in discover_files(path)]
            self.assertTrue(files, f"No acceptance input files in {path}")
            with connect() as connection:
                results = load_batch(connection, files, batch_id=batch_id)
            expected = "DUPLICATE" if duplicate else "LOADED"
            self.assertEqual([result.status for result in results], [expected] * len(files))
            return batch_id

        def publish_vault(batch):
            with connect() as connection:
                return load.load_vault(connection, batch)

        def publish_marts():
            with connect() as connection:
                refresh.refresh_analytics(connection)

        def verify(history):
            with connect() as connection:
                checks.vault(connection, source, history)
                checks.marts(connection, source)

        with connect() as connection:
            print(json.dumps({"catalog": checks.catalog(connection, contract)}))
        initial = capture("persistence")
        self.assertTrue(all(entry["rows"] == 0 for entry in initial["relations"].values()),
                        "Start with a clean acceptance database")

        with tempfile.TemporaryDirectory() as temporary:
            fixtures = Path(temporary) / "fixtures"
            ids = write_fixtures(source, fixtures)
            batch = stage(source_dir)
            result = publish_vault(batch)
            publish_marts()
            with connect() as connection:
                staging_rows = checks.staging(connection, source, source_dir)
            verify("initial")
            print(json.dumps({"staging": staging_rows, "vault": source.summary()["vault_rows"],
                              "analytics": source.summary()["analytics"],
                              "people_without_profile": result.people_without_profile}))

            before_replay = capture("business")
            publish_vault(stage(source_dir, duplicate=True))
            publish_marts()
            self.assertEqual(capture("business"), before_replay)
            print("PASS identical file replay")

            for history in ("changed", "restored"):
                publish_vault(stage(fixtures / history))
                publish_marts()
                verify(history)
                print(f"PASS profile history {history}")

            partial = stage(fixtures / "partial")
            before_fault = capture("persistence")
            load_links = load._load_links

            def fail_after_links(*args, **kwargs):
                load_links(*args, **kwargs)
                raise RuntimeError("A7 fault after hub and link writes")

            with patch.object(load, "_load_links", fail_after_links):
                with self.assertRaisesRegex(RuntimeError, "A7 fault after hub and link writes"):
                    publish_vault(partial)
            self.assertEqual(capture("persistence"), before_fault)
            publish_vault(partial)
            publish_marts()
            source.add_messages(fixtures / "partial" / "chats.csv")
            verify("restored")
            print(f"PASS atomic Vault rollback and same-batch retry for message {ids['partial_message_id']}")

            before_refresh = capture("publication")
            publish_vault(stage(fixtures / "refresh"))
            broken_sql = Path(temporary) / "refresh_sql"
            broken_sql.mkdir()
            for name in refresh._TABLES:
                sql = (refresh._SQL_DIR / f"{name}.sql").read_text(encoding="utf-8")
                if name == "person_activity_daily":
                    sql = "SELECT nonexistent_column FROM dm.person_activity_daily"
                (broken_sql / f"{name}.sql").write_text(sql, encoding="utf-8")
            with patch.object(refresh, "_SQL_DIR", broken_sql):
                with self.assertRaisesRegex(vertica_python.errors.QueryError, "nonexistent_column"):
                    publish_marts()
            self.assertEqual(capture("publication"), before_refresh)
            publish_marts()
            source.add_messages(fixtures / "refresh" / "chats.csv")
            verify("restored")
            print(f"PASS analytics rollback and recovery for message {ids['refresh_message_id']}")

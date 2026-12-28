import sqlite3
import unittest

import jf_repair as repair


class RepairTest(unittest.TestCase):
    def setUp(self):
        self.db = db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        flags = ", ".join(k + " INTEGER" for k in repair.SYSTEM_ROW if k.startswith("Is"))
        db.executescript(f"""
            CREATE TABLE BaseItems(Id TEXT PRIMARY KEY, Type, Name, SeriesId,
                                  ParentIndexNumber, IndexNumber, {flags});
            CREATE TABLE BaseItemProviders(ItemId, ProviderId, ProviderValue);
            CREATE TABLE UserData(ItemId TEXT REFERENCES BaseItems(Id), UserId, CustomDataKey, RetentionDate);
            INSERT INTO BaseItems(Id, Type) VALUES ('s','MediaBrowser.Controller.Entities.TV.Series');
            INSERT INTO BaseItems(Id, Type, SeriesId, ParentIndexNumber, IndexNumber)
                VALUES ('E','MediaBrowser.Controller.Entities.TV.Episode','s',1,2);
            INSERT INTO BaseItemProviders VALUES ('s','Imdb','tt123'),('s','Tvdb','987');
            INSERT INTO UserData VALUES ('OLD','u','old',NULL),('OLD','u','tt123001002',NULL),
                ('OLD','u','987001002',NULL),('E','other','e',NULL),('{repair.PLACEHOLDER}','u','keep',NULL);
            PRAGMA foreign_keys=ON;
            BEGIN;
        """)

    def plan(self, mode):
        report = repair.inspect_repair(self.db)
        self.assertEqual(report["orphans"], 3)
        return dict(placeholder=True, mode=mode, total=4, digest=report["digest"])

    def test_purge_protects_detached_history(self):
        self.assertEqual(repair.apply_repair(self.db, self.plan("purge")), 0)
        self.assertEqual(self.db.execute("SELECT count(*) FROM UserData").fetchone()[0], 2)
        self.assertEqual(repair.inspect_repair(self.db)["state"], "present")

    def test_recover_preserves_other_user(self):
        self.assertEqual(repair.apply_repair(self.db, self.plan("recover")), 0)
        self.assertEqual(self.db.execute("SELECT count(*) FROM UserData WHERE ItemId='E'").fetchone()[0], 4)
        self.assertEqual(self.db.execute("SELECT count(*) FROM UserData WHERE CustomDataKey='e'").fetchone()[0], 2)

    def test_stale_preview_and_existing_history(self):
        plan = self.plan("recover")
        self.db.execute("INSERT INTO UserData VALUES ('E','u','e',NULL)")
        self.assertEqual(repair.inspect_repair(self.db)["recoverable"], 0)
        with self.assertRaisesRegex(ValueError, "repairConflict"):
            repair.apply_repair(self.db, plan)
        self.assertEqual(repair.inspect_repair(self.db)["state"], "missing")

    def test_duplicate_episode_is_ambiguous(self):
        self.db.execute("""INSERT INTO BaseItems(Id, Type, SeriesId, ParentIndexNumber, IndexNumber)
                        SELECT 'dup', Type, SeriesId, ParentIndexNumber, IndexNumber FROM BaseItems WHERE Id='E'""")
        self.assertEqual(repair.inspect_repair(self.db)["recoverable"], 0)

    def test_reserved_id_conflict(self):
        self.db.execute("INSERT INTO BaseItems(Id, Type) VALUES (?, 'Movie')", (repair.PLACEHOLDER,))
        self.assertEqual(repair.inspect_repair(self.db)["state"], "conflict")

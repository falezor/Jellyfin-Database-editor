import gzip
import io
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import Mock, patch

import jf_browser as j


class ImportTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.sql = self.root / 'dump.sql'
        self.db = self.root / 'copy.db'
        self.enter_patch = patch.object(j, 'sql_job')
        self.enter_patch.start()
        self.addCleanup(self.enter_patch.stop)

    def test_roundtrip(self):
        with closing(sqlite3.connect(':memory:')) as db:
            db.executescript("CREATE TABLE BaseItems(Name);"
                             "INSERT INTO BaseItems VALUES('line;1\n.second');"
                             "CREATE TRIGGER t AFTER INSERT ON BaseItems BEGIN SELECT 1; END;")
            dump = '\n'.join(db.iterdump()).encode()
        for packed in (True, False):
            payload = gzip.compress(dump) if packed else dump
            stream = Mock(headers={}, rfile=io.BytesIO(payload))
            def check(path, kind, name):
                with closing(sqlite3.connect(path)) as copy:
                    self.assertEqual(copy.execute('SELECT * FROM BaseItems').fetchall(),
                                     [('line;1\n.second',)])
            with patch.object(j, 'work_tmp', return_value=str(self.root)), \
                    patch.object(j, 'open_copy', side_effect=check) as opened, \
                    patch.object(j.subprocess, 'run', side_effect=AssertionError):
                self.assertTrue(j.api_import_sql(stream, len(payload))['ok'])
                opened.assert_called_once()

    def test_sql_only(self):
        self.sql.write_text("PRAGMA foreign_keys=OFF; CREATE TABLE BaseItems(id); -- ok\n")
        j.build_sql_db(self.sql, self.db)
        for statement in ('.tables', "ATTACH ':memory:' AS other", "PRAGMA writable_schema=ON",
                          "VACUUM INTO '" + (self.root / 'other.db').as_posix().replace("'", "''") + "'"):
            with self.subTest(statement=statement), self.assertRaises(RuntimeError):
                self.sql.write_text(statement + ';')
                j.build_sql_db(self.sql, self.db)

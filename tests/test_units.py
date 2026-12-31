import importlib.util
import json
import os
import re
import shutil
import sqlite3
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import jf_browser as j
import win_elevation as we


ROOT = Path(__file__).resolve().parents[1]


class FakeRequest:
    def __init__(self, headers=None):
        self.headers = headers or {}


class HostHeaderTests(unittest.TestCase):
    def setUp(self):
        self.old = j.CFG.get('own_host')
        j.CFG['token'] = '0123456789abcdef0123456789abcdef'

    def tearDown(self):
        j.CFG['own_host'] = self.old

    def test_localhost_and_own_host(self):
        j.CFG['own_host'] = '127.0.0.1'
        self.assertTrue(j.host_ok('127.0.0.1:8099'))
        self.assertTrue(j.host_ok('localhost:8099'))
        self.assertTrue(j.host_ok('[::1]:8099'))
        self.assertFalse(j.host_ok('192.168.1.10:8099'))
        self.assertFalse(j.host_ok('evil.example'))

    def test_specific_lan_host(self):
        j.CFG['own_host'] = '192.168.1.10'
        self.assertTrue(j.host_ok('192.168.1.10:8099'))
        self.assertFalse(j.host_ok('192.168.1.11:8099'))

    def test_wildcard_allows_ip_but_not_domain(self):
        j.CFG['own_host'] = '0.0.0.0'
        self.assertTrue(j.host_ok('192.168.1.50:8099'))
        self.assertTrue(j.host_ok('10.0.0.2:8099'))
        self.assertFalse(j.host_ok('evil.example'))


class AuthTests(unittest.TestCase):
    def setUp(self):
        self.old = j.CFG.get('token')
        j.CFG['token'] = '0123456789abcdef0123456789abcdef'

    def tearDown(self):
        j.CFG['token'] = self.old

    def test_cookie_header_and_query_token(self):
        h = FakeRequest({'Cookie': 'jfb_token=0123456789abcdef0123456789abcdef'})
        self.assertTrue(j.get_authorized(h, {}))
        h2 = FakeRequest({'X-Token': '0123456789abcdef0123456789abcdef'})
        self.assertTrue(j.get_authorized(h2, {}))
        self.assertFalse(j.get_authorized(FakeRequest(), {'t': ['0123456789abcdef0123456789abcdef']}))
        self.assertFalse(j.get_authorized(FakeRequest(), {}))


class JfStopGuardTests(unittest.TestCase):
    def setUp(self):
        self.old = j.CFG.get('service_check')

    def tearDown(self):
        j.CFG['service_check'] = self.old

    def test_service_check_off_never_blocks(self):
        j.CFG['service_check'] = False
        with mock.patch.object(j, 'jf_detect',
                               side_effect=AssertionError('must not probe')):
            j.ensure_jf_stopped()

    def test_running_port_blocks(self):
        j.CFG['service_check'] = True
        detected = {'state': 'running', 'port': 8096, 'info': {'Version': '10.10.7'}}
        with mock.patch('jf_browser.shutil.which', return_value=None), \
                mock.patch.object(j, 'jf_detect', return_value=detected):
            with self.assertRaisesRegex(RuntimeError, '8096'):
                j.ensure_jf_stopped()

    def test_active_systemd_unit_blocks_without_probe(self):
        j.CFG['service_check'] = True
        done = mock.Mock(returncode=0)
        with mock.patch('jf_browser.shutil.which', return_value='/usr/bin/systemctl'), \
                mock.patch('jf_browser.subprocess.run', return_value=done), \
                mock.patch.object(j, 'jf_detect',
                                  side_effect=AssertionError('must not probe')):
            with self.assertRaises(RuntimeError):
                j.ensure_jf_stopped()

    def test_stopped_jellyfin_is_allowed(self):
        j.CFG['service_check'] = True
        detected = {'state': 'off', 'port': 8096, 'info': None}
        with mock.patch('jf_browser.shutil.which', return_value=None), \
                mock.patch.object(j, 'jf_detect', return_value=detected):
            j.ensure_jf_stopped()


class BakRetentionTests(unittest.TestCase):
    def setUp(self):
        self.old_keep = j.SETTINGS.get('bak_keep')
        self.old_session = j.STATE.get('session_bak')
        self.old_prompt = j.STATE.get('bak_prompt')
        self.tmp = tempfile.mkdtemp(prefix='jfbak_')

    def tearDown(self):
        j.SETTINGS['bak_keep'] = self.old_keep
        j.STATE['session_bak'] = self.old_session
        j.STATE['bak_prompt'] = self.old_prompt
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_default_keep_is_ten(self):
        j.SETTINGS.pop('bak_keep', None)
        self.assertEqual(j.bak_keep_limit(), 10)

    def test_keeps_session_bak_and_newest_old(self):
        db = os.path.join(self.tmp, 'jellyfin.db')
        with open(db, 'wb') as f:
            f.write(b'db')
        current = os.path.join(self.tmp, 'jellyfin.db-2999-01-01_00-00-00.bak')
        old1 = os.path.join(self.tmp, 'jellyfin.db-1999-01-01_00-00-00.bak')
        old2 = os.path.join(self.tmp, 'jellyfin.db-2000-01-01_00-00-00.bak')
        for p in (current, old1, old2):
            with open(p, 'wb') as f:
                f.write(b'bak')
        now = time.time()
        os.utime(current, (now + 30, now + 30))
        os.utime(old1, (now, now))
        os.utime(old2, (now + 10, now + 10))
        j.STATE['session_bak'] = current
        j.SETTINGS['bak_keep'] = 2
        removed = j.prune_bak_files(db)
        self.assertEqual(removed, 1)
        self.assertTrue(os.path.exists(current))
        self.assertTrue(os.path.exists(old2))
        self.assertFalse(os.path.exists(old1))

    def test_details_report_removed_count(self):
        db = os.path.join(self.tmp, 'jellyfin.db')
        with open(db, 'wb') as f:
            f.write(b'db')
        current = os.path.join(self.tmp, 'jellyfin.db-2999-01-01_00-00-00.bak')
        old = os.path.join(self.tmp, 'jellyfin.db-1999-01-01_00-00-00.bak')
        for p in (current, old):
            with open(p, 'wb') as f:
                f.write(b'bak')
        now = time.time()
        os.utime(current, (now + 30, now + 30))
        os.utime(old, (now, now))
        j.STATE['session_bak'] = current
        j.SETTINGS['bak_keep'] = 1
        result = j.prune_bak_files(db, details=True)
        self.assertEqual(result, {'removed': 1, 'failed': 0})
        self.assertTrue(os.path.exists(current))
        self.assertFalse(os.path.exists(old))

    def test_bak_files_only_program_copies(self):
        db = os.path.join(self.tmp, 'jellyfin.db')
        with open(db, 'wb') as f:
            f.write(b'db')
        names = ('jellyfin.db-2020-01-01_00-00-00.bak', 'manual.bak', 'other.db-2020-01-01_00-00-00.bak',
                 'jellyfin.db-2020-01-01_00-00-00.bak.jfb-tmp')
        for n in names:
            with open(os.path.join(self.tmp, n), 'wb') as f:
                f.write(b'bak')
        found = [os.path.basename(p) for _, p in j.bak_files(db)]
        self.assertEqual(found, ['jellyfin.db-2020-01-01_00-00-00.bak'])

    def test_prompt_only_above_twice_the_limit(self):
        db = os.path.join(self.tmp, 'jellyfin.db')
        with open(db, 'wb') as f:
            f.write(b'db')
        for i in range(3):
            with open(os.path.join(self.tmp, f'jellyfin.db-2020-01-0{i + 1}_00-00-00.bak'), 'wb') as f:
                f.write(b'bak')
        j.SETTINGS['bak_keep'] = 2
        self.assertIsNone(j.bak_prompt_state(db))
        with open(os.path.join(self.tmp, 'jellyfin.db-2020-01-04_00-00-00.bak'), 'wb') as f:
            f.write(b'bak')
        prompt = j.bak_prompt_state(db)
        self.assertEqual(prompt['count'], 4)
        self.assertEqual(prompt['limit'], 2)
        j.SETTINGS['bak_keep'] = 1
        self.assertEqual(j.bak_prompt_state(db)['count'], 4)
        j.SETTINGS['bak_keep'] = 0
        self.assertIsNone(j.bak_prompt_state(db))

    def test_details_flag_need_admin(self):
        db = os.path.join(self.tmp, 'jellyfin.db')
        with open(db, 'wb') as f:
            f.write(b'db')
        for i in range(2):
            with open(os.path.join(self.tmp, f'jellyfin.db-2020-01-0{i + 1}_00-00-00.bak'), 'wb') as f:
                f.write(b'bak')
        j.STATE['session_bak'] = None
        j.SETTINGS['bak_keep'] = 1
        with mock.patch.object(j, 'remove_file', side_effect=j.NeedAdmin('x')):
            result = j.prune_bak_files(db, details=True)
        self.assertEqual(result['removed'], 0)
        self.assertEqual(result['failed'], 1)
        self.assertTrue(result['need_admin'])

    def test_api_bak_cleanup_asks_for_admin(self):
        j.STATE['bak_prompt'] = {'count': 21, 'limit': 10}
        with mock.patch.object(j, 'IS_ROOT', False), \
                mock.patch.object(j, 'priv_alive', return_value=False), \
                mock.patch.object(j, 'prune_bak_files',
                                  return_value={'removed': 0, 'failed': 1, 'need_admin': True}):
            with self.assertRaises(j.NeedAdmin):
                j.api_bak({'action': 'cleanup'})
        self.assertEqual(j.api_bak({'action': 'dismiss'}), {'ok': True})
        self.assertIsNone(j.STATE.get('bak_prompt'))


class CompareTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix='jfcmpunit_')
        self.old_tmp_dir = j.TMP_DIR
        j.TMP_DIR = os.path.join(self.tmp, 'work')
        os.makedirs(j.TMP_DIR)

    def tearDown(self):
        j.TMP_DIR = self.old_tmp_dir
        shutil.rmtree(self.tmp, ignore_errors=True)

    @staticmethod
    def row(rid, name, data=None, saved='2026-01-01'):
        return (rid, name, 'MediaBrowser.Controller.Entities.Movies.Movie',
                f'/media/{rid}.mkv', None, 2020, data, saved)

    def make_db(self, folder, rows, users=('u1', 'u2'), device=None):
        base = os.path.join(self.tmp, folder)
        os.makedirs(base)
        path = os.path.join(base, 'jellyfin.db')
        con = sqlite3.connect(path)
        try:
            con.execute('CREATE TABLE BaseItems (Id TEXT PRIMARY KEY, Name TEXT, Type TEXT, Path TEXT, '
                        'ParentId TEXT, ProductionYear INTEGER, Data TEXT, DateLastSaved TEXT)')
            con.execute('CREATE TABLE Users (Id TEXT PRIMARY KEY, Username TEXT)')
            con.executemany('INSERT INTO BaseItems VALUES (?,?,?,?,?,?,?,?)', rows)
            con.executemany('INSERT INTO Users VALUES (?,?)', [(u, u) for u in users])
            con.commit()
        finally:
            con.close()
        if device:
            with open(os.path.join(base, 'device.txt'), 'w', encoding='utf-8') as f:
                f.write(device)
        return path

    def test_added_removed_changed_and_json(self):
        a = self.make_db('a', [
            self.row('id1', 'Movie A', '{"b":2,"a":1}'),
            self.row('id2', 'Movie B'),
            self.row('id3', 'Movie C'),
        ])
        b = self.make_db('b', [
            self.row('id1', 'Movie A edited', '{"a":1, "b":2}'),
            self.row('id2', 'Movie B', ''),
            self.row('id4', 'Movie D'),
        ])
        res = j.compare_databases(a, b, a_origin=a)
        self.assertEqual(res['counts']['added'], 1)
        self.assertEqual(res['counts']['removed'], 1)
        self.assertEqual(res['counts']['changed'], 2)
        self.assertEqual([x['id'] for x in res['added']], ['id4'])
        self.assertEqual([x['id'] for x in res['removed']], ['id3'])
        changed = {x['id']: x for x in res['changed']}
        self.assertEqual([f['name'] for f in changed['id1']['fields']], ['Name'])
        self.assertEqual([f['name'] for f in changed['id2']['fields']], ['Data'])
        data_field = changed['id2']['fields'][0]
        self.assertTrue(data_field['a_null'])
        self.assertFalse(data_field['b_null'])
        self.assertEqual(data_field['b'], '')
        self.assertEqual(res['instance']['verdict'], 'same')
        self.assertFalse(res['schema']['mismatch'])

    def test_technical_columns_are_optional(self):
        a = self.make_db('a', [self.row('id1', 'Movie A', saved='old')])
        b = self.make_db('b', [self.row('id1', 'Movie A', saved='new')])
        res = j.compare_databases(a, b, a_origin=a)
        self.assertEqual(res['counts']['changed'], 0)
        res = j.compare_databases(a, b, a_origin=a, include_technical=True)
        self.assertEqual(res['counts']['changed'], 1)
        self.assertEqual(res['changed'][0]['fields'][0]['name'], 'DateLastSaved')

    def test_device_txt_detects_different_instance(self):
        a = self.make_db('a', [self.row('id1', 'Movie A')], device='a' * 32)
        b = self.make_db('b', [self.row('id1', 'Movie A')], device='b' * 32)
        inst = j.compare_databases(a, b, a_origin=a)['instance']
        self.assertEqual(inst['verdict'], 'different')
        self.assertEqual(inst['reason'], 'device')

    def test_no_common_ids_is_different_instance(self):
        a = self.make_db('a', [self.row('id1', 'Movie A'), self.row('id2', 'Movie B')])
        b = self.make_db('b', [self.row('id8', 'Movie X'), self.row('id9', 'Movie Y')])
        inst = j.compare_databases(a, b, a_origin=a)['instance']
        self.assertEqual(inst['verdict'], 'different')
        self.assertEqual(inst['reason'], 'ids')

    def test_missing_baseitems_is_rejected(self):
        base = os.path.join(self.tmp, 'empty')
        os.makedirs(base)
        path = os.path.join(base, 'jellyfin.db')
        con = sqlite3.connect(path)
        con.execute('CREATE TABLE Other (Id TEXT)')
        con.commit()
        con.close()
        with self.assertRaises(ValueError):
            j.compare_databases(path, path, a_origin=path)


class HistoryLimitTests(unittest.TestCase):
    def setUp(self):
        self.old_dir, self.old_index = j.HISTORY_DIR, j.HISTORY_INDEX
        self.old_session = j.STATE.get('session_id')
        self.old_max = j.SETTINGS.get('history_max')
        self.old_size = j.SETTINGS.get('history_max_size_mb')
        self.tmp = tempfile.mkdtemp(prefix='jfhist_')
        j.HISTORY_DIR = self.tmp
        j.HISTORY_INDEX = os.path.join(self.tmp, 'index.json')
        j.STATE['session_id'] = 'session-test'
        j.SETTINGS['history_max'] = 5
        j.SETTINGS['history_max_size_mb'] = 1

    def tearDown(self):
        j.HISTORY_DIR, j.HISTORY_INDEX = self.old_dir, self.old_index
        j.STATE['session_id'] = self.old_session
        j.SETTINGS['history_max'] = self.old_max
        j.SETTINGS['history_max_size_mb'] = self.old_size
        shutil.rmtree(self.tmp, ignore_errors=True)

    def record(self, rid, size, role=None):
        folder = os.path.join(j.HISTORY_DIR, rid)
        os.makedirs(folder)
        path = os.path.join(folder, 'jellyfin.db')
        with open(path, 'wb') as f:
            f.write(b'x' * size)
        rec = {'id': rid, 'ts': rid, 'ver': '', 'removed': 0, 'added': 0,
               'items_removed': [], 'items_added': [], 'size': size,
               'file': rid + '/jellyfin.db', 'db_name': 'jellyfin.db'}
        if role:
            rec.update(role=role, session=j.STATE['session_id'])
        return rec

    def test_size_limit_keeps_newest_and_anchor(self):
        old1 = self.record('old1', 600000)
        old2 = self.record('old2', 600000)
        new = self.record('new', 600000)
        anchor = self.record('anchor', 100000, role='anchor')
        j.history_save([new, old2, old1, anchor])
        recs = j.history_prune()
        ids = {r['id'] for r in recs}
        self.assertIn('new', ids)
        self.assertIn('anchor', ids)
        self.assertNotIn('old1', ids)
        self.assertNotIn('old2', ids)
        self.assertTrue(os.path.exists(j.history_file(anchor)))
        self.assertFalse(os.path.exists(j.history_file(old1)))
        self.assertFalse(os.path.exists(j.history_file(old2)))


class JfVersionCacheTests(unittest.TestCase):
    def setUp(self):
        self.old_ver = j.SETTINGS.get('jf_version')
        self.old_save = j.save_settings
        j.save_settings = lambda: True

    def tearDown(self):
        j.SETTINGS['jf_version'] = self.old_ver
        j.save_settings = self.old_save

    def test_latest_detection_wins(self):
        j.remember_jf_server({'Version': '10.10.7'})
        self.assertEqual(j.SETTINGS['jf_version'], '10.10.7')
        j.remember_jf_server({'Version': '10.11.0'})
        self.assertEqual(j.SETTINGS['jf_version'], '10.11.0')
        self.assertEqual(j.last_known_jf_version(), '10.11.0')


class JfConnectionTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(mock.patch.object(j, 'SETTINGS', {}))
        self.enterContext(mock.patch.object(j, 'CFG', {}))
        self.network = self.enterContext(mock.patch.object(j, 'read_network_xml', return_value=None))
        self.save = self.enterContext(mock.patch.object(j, 'save_settings', return_value=True))

    def test_disconnect_during_shutdown_is_not_a_wrong_port(self):
        with mock.patch.object(j.http.client, 'HTTPConnection') as conn:
            conn.return_value.getresponse.side_effect = j.http.client.RemoteDisconnected()
            self.assertEqual(j.jf_detect()['state'], 'off')

    def test_confirmed_port_is_retained_when_server_stops(self):
        info = {'Version': '12.4.0'}
        self.network.return_value = (8101, '', 'network.xml')
        with mock.patch.object(j, 'jf_probe', return_value=('jellyfin', info)):
            self.assertEqual(j.jf_detect()['port'], 8101)
        self.assertEqual(j.SETTINGS['jf_last_port'], 8101)
        self.save.assert_called_once()
        self.network.return_value = None
        with mock.patch.object(j, 'jf_probe', side_effect=[('refused', None), ('other', 'HTTP 404')]):
            state = j.jf_detect()
        self.assertEqual((state['state'], state['port']), ('off', 8101))

    def test_explicit_port_wins_over_last_detection(self):
        j.SETTINGS.update(jf_port=8101, jf_last_port=8102)
        j.CFG['jf_port_override'] = 8103
        self.network.return_value = (8104, '', 'network.xml')
        with mock.patch.object(j, 'jf_probe', return_value=('refused', None)) as probe:
            self.assertEqual(j.jf_detect()['port'], 8103)
            probe.assert_called_once_with(8103, '')
        self.assertEqual(j.SETTINGS['jf_port'], 8101)
        self.save.assert_not_called()

    def test_stopped_windows_service_does_not_report_wrong_port(self):
        j.SETTINGS['jf_port'] = 8101
        with mock.patch.object(j, 'jf_probe', return_value=('other', 'HTTP 404')), \
                mock.patch.object(j, 'win_service_status') as service:
            for stopped, pending in ((True, False), (False, True), (False, False)):
                with self.subTest(stopped=stopped, pending=pending):
                    service.return_value = {'stopped': stopped, 'stop_pending': pending}
                    state = j.jf_detect()
                    self.assertEqual((state['state'], state['port']),
                                     ('off' if stopped or pending else 'wrong', 8101))
            self.assertEqual(j.jf_detect(8101)['state'], 'wrong')


class ValidDbFileTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix='jfvalid_')
        self.db = os.path.join(self.tmp, 'jellyfin.db')
        con = sqlite3.connect(self.db)
        con.execute('CREATE TABLE BaseItems (Id TEXT PRIMARY KEY)')
        con.commit()
        con.close()
        self.old_ro = j.ro_connect

    def tearDown(self):
        j.ro_connect = self.old_ro
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_permission_error_defers_to_load(self):
        def deny(path):
            raise sqlite3.OperationalError('unable to open database file')
        j.ro_connect = deny
        self.assertEqual(j.valid_db_file(self.db), os.path.abspath(self.db))

    def test_missing_table_with_wal_defers_to_load(self):
        with open(self.db + '-wal', 'wb') as f:
            f.write(b'')
        def no_table(path):
            raise sqlite3.OperationalError('no such table: BaseItems')
        j.ro_connect = no_table
        self.assertEqual(j.valid_db_file(self.db), os.path.abspath(self.db))

    def test_plain_sqlite_without_baseitems_is_rejected(self):
        other = os.path.join(self.tmp, 'other.db')
        con = sqlite3.connect(other)
        con.execute('CREATE TABLE Something (Id TEXT)')
        con.commit()
        con.close()
        with self.assertRaises(ValueError):
            j.valid_db_file(other)


class ModeBadgeTests(unittest.TestCase):
    def test_windows_mode_is_in_initial_html(self):
        for elevated, label in ((False, 'user'), (True, 'admin')):
            with self.subTest(elevated=elevated), \
                    mock.patch.object(j, 'platform_name', return_value='windows'), \
                    mock.patch.object(j, 'IS_WIN_ADMIN', elevated), \
                    mock.patch.dict(os.environ, {'JF_FORCE_LIMITED': ''}):
                self.assertIn(f'<span id="topmode" class="{label}">{label.upper()}</span>',
                              j.page_html())


class VersionTests(unittest.TestCase):
    def test_app_version_matches_changelog(self):
        text = (ROOT / 'Versions.md').read_text(encoding='utf-8')
        match = re.search(r'^### (\d+\.\d+\.\d+)', text, re.M)
        self.assertIsNotNone(match)
        self.assertRegex(j.APP_VERSION, r'^\d+\.\d+\.\d+(?:\.\d+)?$')
        self.assertEqual('.'.join(j.APP_VERSION.split('.')[:3]), match.group(1))

    def test_installer_versions(self):
        import runpy
        parts = runpy.run_path(str(ROOT / 'windows/build_exe.py'))['version_parts']
        self.assertEqual(parts('1.0.4'), (1, 0, 4, 0))
        self.assertEqual(parts('1.0.4.23'), (1, 0, 4, 23))
        for value in ('1.0.4.23.1', '1.0.4.65536', '1.0.4.test'):
            with self.assertRaises(SystemExit):
                parts(value)
        short = runpy.run_path(str(ROOT / 'packaging/build_macos.py'))['short_version']
        self.assertEqual(short('1.0.4.23'), '1.0.4')
        self.assertEqual(short('1.0.5'), '1.0.5')


class DataDirChangeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix='jfdata_')
        self.old = os.path.join(self.tmp, 'old')
        self.new = os.path.join(self.tmp, 'new')
        os.makedirs(os.path.join(self.old, 'history', '20260101-000000'))
        os.makedirs(os.path.join(self.old, 'backups'))
        with open(os.path.join(self.old, 'history', 'index.json'), 'w', encoding='utf-8') as f:
            f.write('[]')
        with open(os.path.join(self.old, 'history', '20260101-000000', 'jellyfin.db'), 'wb') as f:
            f.write(b'db')
        with open(os.path.join(self.old, 'backups', 'index.json'), 'w', encoding='utf-8') as f:
            f.write('[]')
        with open(os.path.join(self.old, 'backups', 'manual.db'), 'wb') as f:
            f.write(b'bak')
        self.old_data = j.DATA_DIR
        self.old_setting = j.SETTINGS.get('data_dir')
        self.old_save = j.save_settings
        self.old_state = {k: j.STATE.get(k) for k in
                          ('con', 'tmp', 'src', 'kind', 'dirty', 'setup', 'job', 'loading')}
        j.save_settings = lambda: True
        j.configure_data_dir(self.old)
        j.SETTINGS['data_dir'] = self.old
        j.STATE.update(con=None, tmp=None, src='', kind='path', dirty=0, setup=False)

    def tearDown(self):
        j.configure_data_dir(self.old_data)
        j.SETTINGS['data_dir'] = self.old_setting
        j.save_settings = self.old_save
        for k, v in self.old_state.items():
            j.STATE[k] = v
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_moves_history_and_backups(self):
        result = j.change_data_dir(self.new, force=True)
        self.assertEqual(result['data_dir'], os.path.abspath(self.new))
        self.assertEqual(result['moved'], {'history': 2, 'backups': 2})
        self.assertFalse(result['reloaded'])
        self.assertTrue(os.path.isfile(os.path.join(self.new, 'history', 'index.json')))
        self.assertTrue(os.path.isfile(os.path.join(
            self.new, 'history', '20260101-000000', 'jellyfin.db')))
        self.assertTrue(os.path.isfile(os.path.join(self.new, 'backups', 'index.json')))
        self.assertTrue(os.path.isfile(os.path.join(self.new, 'backups', 'manual.db')))
        self.assertFalse(os.path.exists(os.path.join(self.old, 'history')))
        self.assertFalse(os.path.exists(os.path.join(self.old, 'backups')))
        self.assertEqual(j.SETTINGS['data_dir'], os.path.abspath(self.new))

    def test_refuses_non_empty_target(self):
        os.makedirs(os.path.join(self.new, 'history'))
        with open(os.path.join(self.new, 'history', 'keep.db'), 'wb') as f:
            f.write(b'x')
        with self.assertRaises(ValueError):
            j.change_data_dir(self.new, force=True)
        self.assertTrue(os.path.isfile(os.path.join(self.old, 'history', 'index.json')))
        self.assertEqual(j.SETTINGS['data_dir'], self.old)

    def test_refuses_nested_target(self):
        with self.assertRaises(ValueError):
            j.change_data_dir(os.path.join(self.old, 'nested'), force=True)

    def test_refuses_upload_database(self):
        j.STATE.update(kind='upload', con=object())
        with self.assertRaises(ValueError):
            j.change_data_dir(self.new, force=True)

    def test_requires_force_when_dirty(self):
        j.STATE['dirty'] = 2
        with self.assertRaises(ValueError):
            j.change_data_dir(self.new)
        self.assertEqual(j.SETTINGS['data_dir'], self.old)


class OrphanHelperTests(unittest.TestCase):
    def setUp(self):
        self.con = sqlite3.connect(':memory:')
        self.con.execute('CREATE TABLE BaseItems (Id TEXT PRIMARY KEY)')
        self.con.execute("INSERT INTO BaseItems VALUES ('ok')")
        self.con.execute('CREATE TABLE Child (ItemId TEXT, Name TEXT, Blob BLOB)')
        self.con.execute("INSERT INTO Child VALUES ('missing', 'x', ?)", (b'abc',))
        self.con.execute("INSERT INTO Child VALUES ('', 'empty', NULL)")
        self.con.execute("INSERT INTO Child VALUES ('00000000-0000-0000-0000-000000000000', 'zero', NULL)")
        self.con.execute("INSERT INTO Child VALUES ('ok', 'ok', NULL)")
        self.con.commit()

    def tearDown(self):
        self.con.close()

    def test_empty_and_zero_guid_are_not_orphans(self):
        self.assertEqual(j.orphan_count(self.con, 'Child', ['ItemId']), 1)

    def test_samples_include_values_and_mask_blobs(self):
        samples = j.orphan_samples(self.con, 'Child', ['ItemId'])
        self.assertEqual(len(samples), 1)
        self.assertEqual(samples[0]['ItemId'], 'missing')
        self.assertEqual(samples[0]['Name'], 'x')
        self.assertIn('<BLOB', samples[0]['Blob'])


class ReleaseFilterTests(unittest.TestCase):
    def test_light_release_allowlist(self):
        spec = importlib.util.spec_from_file_location('build_release', ROOT / 'scripts' / 'build_release.py')
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        self.assertTrue(mod.included('jf_browser.py'))
        self.assertTrue(mod.included('win_elevation.py'))
        self.assertTrue(mod.included('README.md'))
        self.assertTrue(mod.included('ui/index.html'))
        self.assertFalse(mod.included('DB/jellyfin_mini.db'))
        self.assertFalse(mod.included('potencjalne poprawki/analiza.md'))
        self.assertFalse(mod.included('tmp/jfdb_x/work.db'))


class WindowsServiceTests(unittest.TestCase):
    def setUp(self):
        self.old_settings = dict(j.SETTINGS)
        self.old_service = dict(j.SERVICE)

    def tearDown(self):
        j.SETTINGS.clear()
        j.SETTINGS.update(self.old_settings)
        j.SERVICE.clear()
        j.SERVICE.update(self.old_service)

    def test_detects_configured_windows_service(self):
        j.SETTINGS['jf_service'] = 'windows:JellyfinServer'
        with mock.patch.object(j, 'win_helper_available', return_value=True), \
                mock.patch.object(j.welev, 'service_is_jellyfin', return_value=True), \
                mock.patch.object(j.welev, 'service_query', return_value={'running': False}):
            svc = j.svc_detect(True)
        self.assertEqual(svc['kind'], 'windows')
        self.assertEqual(svc['name'], 'JellyfinServer')

    def test_run_windows_service_uses_uac_on_access_denied(self):
        with mock.patch.object(j, 'win_helper_available', return_value=True), \
                mock.patch.object(j.welev, 'service_is_jellyfin', return_value=True), \
                mock.patch.object(j.welev, 'service_control', return_value=(False, 5)), \
                mock.patch.object(j, 'win_elevate', return_value={'ok': True}) as elevate:
            j.run_svc({'kind': 'windows', 'name': 'JellyfinServer'}, 'stop')
        elevate.assert_called_once()
        self.assertEqual(elevate.call_args.args[0]['op'], 'service_stop')
        self.assertEqual(elevate.call_args.args[0]['service'], 'JellyfinServer')

    def test_write_context_manages_only_running_service(self):
        svc = {'kind': 'windows', 'name': 'JellyfinServer'}
        with mock.patch.object(j, 'win_helper_available', return_value=True), \
                mock.patch.object(j, 'svc_detect', return_value=svc), \
                mock.patch.object(j, 'win_service_running', return_value=True):
            self.assertEqual(j.win_write_context(True), (svc, True))
            self.assertEqual(j.win_write_context(False), (svc, False))
        with mock.patch.object(j, 'win_helper_available', return_value=True), \
                mock.patch.object(j, 'svc_detect', return_value=svc), \
                mock.patch.object(j, 'win_service_running', return_value=False):
            self.assertEqual(j.win_write_context(True), (svc, False))


class WindowsElevationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix='jfelev_')

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _db(self, name, value):
        path = os.path.join(self.tmp, name)
        con = sqlite3.connect(path)
        try:
            con.execute('CREATE TABLE BaseItems (Id TEXT PRIMARY KEY, Name TEXT)')
            con.execute('INSERT INTO BaseItems VALUES (?, ?)', (name, value))
            con.commit()
        finally:
            con.close()
        return path

    @unittest.skipUnless(we.IS_WINDOWS, 'Windows only')
    def test_local_path_rejects_relative_unc_and_ads(self):
        with self.assertRaises(ValueError):
            we.local_path('jellyfin.db')
        with self.assertRaises(ValueError):
            we.local_path(r'\\server\share\jellyfin.db')
        with self.assertRaises(ValueError):
            we.local_path(r'C:\data\jellyfin.db:stream')
        self.assertTrue(we.local_path(os.path.join(self.tmp, 'jellyfin.db')))

    def test_helper_requires_valid_nonce(self):
        with self.assertRaises(ValueError):
            we.helper_handle({'op': 'ping'})
        self.assertTrue(we.helper_handle({'op': 'ping', 'nonce': 'a' * 32})['ok'])

    @unittest.skipUnless(we.IS_WINDOWS, 'Windows only')
    def test_helper_install_and_backup(self):
        src = self._db('new.db', 'new')
        dst = self._db('jellyfin.db', 'old')
        req = {'op': 'install_db', 'nonce': 'b' * 32, 'src': src, 'dst': dst,
               'backup': True, 'restart': False, 'service': '', 'bak_keep': 10}
        result = we.helper_handle(req)
        self.assertTrue(result['ok'], result)
        self.assertTrue(os.path.isfile(result['backup']))
        con = sqlite3.connect(dst)
        try:
            self.assertEqual(con.execute('SELECT Name FROM BaseItems').fetchone()[0], 'new')
        finally:
            con.close()
        con = sqlite3.connect(result['backup'])
        try:
            self.assertEqual(con.execute('SELECT Name FROM BaseItems').fetchone()[0], 'old')
        finally:
            con.close()

    @unittest.skipUnless(we.IS_WINDOWS, 'Windows only')
    def test_helper_prunes_old_baks(self):
        db = self._db('jellyfin.db', 'db')
        baks = []
        for name in ('jellyfin.db-1999-01-01_00-00-00.bak',
                     'jellyfin.db-2000-01-01_00-00-00.bak',
                     'jellyfin.db-2001-01-01_00-00-00.bak'):
            path = os.path.join(self.tmp, name)
            with open(path, 'wb') as f:
                f.write(b'bak')
            baks.append(path)
        now = time.time()
        for i, path in enumerate(baks):
            os.utime(path, (now + i, now + i))
        result = we.helper_handle({'op': 'prune_baks', 'nonce': 'd' * 32, 'db': db,
                                   'keep': 1, 'current': baks[-1]})
        self.assertTrue(result['ok'], result)
        self.assertEqual(result['removed'], 2)
        self.assertTrue(os.path.exists(baks[-1]))

    def test_helper_refuses_non_jellyfin_service(self):
        with self.assertRaises(ValueError):
            we.helper_handle({'op': 'service_stop', 'nonce': 'c' * 32, 'service': 'Audiosrv'})

    def test_helper_rejects_file_protocol_without_writing(self):
        req = os.path.join(self.tmp, 'request.json')
        res = os.path.join(self.tmp, 'result.json')
        with open(req, 'w', encoding='utf-8') as f:
            json.dump({'op': 'ping', 'nonce': 'bad'}, f)
        self.assertEqual(we.run_helper(req, res), 1)
        self.assertFalse(os.path.exists(res))

    @unittest.skipUnless(we.IS_WINDOWS, 'Windows only')
    def test_pipe_ping_without_elevation(self):
        import subprocess
        import sys
        code = ("import sys,win_elevation as w; w._confirm_source_request=lambda req: None;"
                "sys.exit(w.run_helper(*sys.argv[-2:]))")
        def launch(exe, args, folder, timeout, pipe, req):
            with subprocess.Popen([exe, '-B', '-c', code, *args], cwd=ROOT) as child:
                return we._exchange(pipe, int(child._handle), req, 10)
        with mock.patch.object(we, '_shell_execute', side_effect=launch):
            self.assertTrue(we.elevate({'op':'ping'}, [sys.executable])['ok'])

    @unittest.skipUnless(we.IS_WINDOWS, 'Windows only')
    def test_backup_in_custom_folder_and_pipe_identity(self):
        src = self._db('jellyfin.db', 'original')
        dst = os.path.join(self.tmp, 'jellyfin-2026-12-26_10-20-30.db')
        req = dict(op='backup_db', src=src, dst=dst, nonce='b'*32)
        with we._hold_directories(req):
            self.assertTrue(we.helper_handle(req)['ok'])
        we._check_database(dst)
        with self.assertRaises(ValueError):
            we.helper_handle(req)
        with mock.patch.object(we, '_peer_pid', return_value=42), self.assertRaises(PermissionError):
            we._check_editor(1, 23)

    @unittest.skipUnless(we.IS_WINDOWS, 'Windows only')
    def test_helper_scopes_operations(self):
        other = self._db('other.db', 'other')
        db = self._db('jellyfin.db', 'live')
        for request in [
                dict(op='install_db', src=db, dst=other),
                dict(op='backup_db', src=db, dst=other),
                dict(op='copy_file', src=db, dst=other),
                dict(op='remove_file', path=other + '-wal'),
                dict(op='prune_baks', db=other)]:
            with self.subTest(request=request), self.assertRaises(ValueError):
                we.helper_handle(dict(request, nonce='a'*32))
        with self.assertRaises(ValueError):
            we.local_path(os.path.join(self.tmp, '..', 'jellyfin.db'))

    def test_windows_service_command(self):
        self.assertEqual(j.svc_cmd('windows', 'JellyfinServer', 'stop'),
                         ['sc.exe', 'stop', 'JellyfinServer'])
        self.assertIsNone(j.svc_cmd('windows', 'bad name', 'stop'))


if __name__ == '__main__':
    unittest.main()

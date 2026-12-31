import json
import os
import runpy
import shutil
import sqlite3
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import jf_navigation as nav
import jf_browser as j


class LowTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def test_history_paths(self):
        with patch.object(j, 'HISTORY_DIR', str(self.root)):
            for name in ('../../outside', '../index.json', 'id/../file', 'other/x', 'id/a:b',
                         'id/..', 'id/.', '/abs', 'id\\..\\x', 'id/file/other'):
                with self.subTest(name=name), self.assertRaises(ValueError):
                    j.history_file(dict(id='id', file=name))
            self.assertEqual(j.history_file({'id': 'old'}), str(self.root / 'old.db'))
            with self.assertRaises(ValueError):
                j.history_file(dict(id='..', file='../x'))

    @unittest.skipUnless(os.name == 'nt', 'Windows UAC')
    def test_uac_cancel_is_preserved_across_com_cleanup(self):
        import ctypes
        import win_elevation as elevation
        from unittest.mock import Mock
        api = dict(elevation._win_api(), shell32=Mock())
        def cancel(info):
            ctypes.set_last_error(1223)
            return False
        api['shell32'].ShellExecuteExW.side_effect = cancel
        com = Mock()
        com.CoInitializeEx.return_value = 0
        com.CoUninitialize.side_effect = lambda: ctypes.set_last_error(0)
        with patch.object(elevation, '_win_api', return_value=api), patch.object(ctypes, 'WinDLL', return_value=com):
            result = elevation._shell_execute('test.exe', [], str(self.root), 1, None, {})
        com.CoUninitialize.assert_called_once()
        self.assertEqual(result['winerror'], 1223)
        self.assertTrue(result['cancelled'])

    @unittest.skipUnless(os.name == 'nt', 'Windows short paths')
    def test_short_profile_history_and_images(self):
        import ctypes
        folder = self.root / 'Long test folder name'
        folder.mkdir()
        buf = ctypes.create_unicode_buffer(32768)
        size = ctypes.windll.kernel32.GetShortPathNameW(str(folder), buf, len(buf))
        if not 0 < size < len(buf) or '~' not in buf.value:
            self.skipTest('8.3 aliases disabled on this volume')
        short = Path(buf.value)
        (folder / 'img.jpg').write_bytes(b'test')
        self.assertEqual(j.image_bytes(str(short / 'img.jpg'), j.approved_images([str(folder)])), b'test')
        with patch.object(j, 'HISTORY_DIR', str(short)):
            self.assertEqual(j.history_file({'id':'old'}), str(short / 'old.db'))

    def test_writable_does_not_replace_files(self):
        sentinel = self.root / '.jfb-write-test'
        sentinel.write_bytes(b'original')
        self.assertTrue(j.dir_writable(str(self.root)))
        self.assertEqual(sentinel.read_bytes(), b'original')
        self.assertEqual(list(self.root.iterdir()), [sentinel])

    @unittest.skipUnless(os.name == 'nt', 'Windows ACL behavior')
    def test_program_files_denial_at_start_and_setup(self):
        # Windows can report W_OK even when the ACL denies file creation.
        install = self.root / 'Program Files'
        install.mkdir()
        env = dict(os.environ, XDG_CONFIG_HOME=str(self.root))
        env.pop('JF_BROWSER_CONFIG', None)
        with patch.dict(os.environ, env, clear=True), patch.dict(j.CFG, config=None), \
                patch.object(j, 'app_dir', return_value=str(install)), \
                patch.object(tempfile, 'TMP_MAX', 5), \
                patch.object(os, 'access', return_value=True), \
                patch.object(os, 'open', side_effect=PermissionError) as attempt:
            self.assertEqual(Path(j.config_path()), self.root / 'jf_browser' / 'settings.json')
            self.assertEqual(attempt.call_count, 1)
            self.assertNotEqual(j.setup_state()['default'], str(install))
            self.assertEqual(attempt.call_count, 2)

    @unittest.skipUnless(os.name == 'nt', 'Windows exclusive probe')
    def test_probe_collision_preserves_existing_file(self):
        sentinel = self.root / '.jfb-write-fixed'
        sentinel.write_bytes(b'original')
        with patch.object(j.secrets, 'token_hex', return_value='fixed'):
            self.assertFalse(j.dir_writable(str(self.root)))
        self.assertEqual(sentinel.read_bytes(), b'original')

    def test_translation_roundtrip(self):
        text = {'title': '</script>&__LANGS__\\n\u2028ł'}
        encoded = j.script_json(text)
        self.assertEqual(json.loads(encoded), text)
        self.assertNotIn('<', encoded)
        with patch.object(j, 'TEXT', text):
            self.assertIn(encoded, j.page_html())

    def test_urls(self):
        base = 'http://127.0.0.1:1234'
        self.assertEqual(nav.local_address(base), base)
        for url in ('http://127.0.0.1:0', 'http://127.0.0.1:65536', 'https://other.invalid:1234',
                    base+'@other.invalid', base+'5', base+'#x', base+'\\x', base+'\n'):
            if url != base+'5':
                self.assertIsNone(nav.local_address(url))
            self.assertFalse(nav.allow_navigation(base, url))
        for url in (base, base+'/?system_theme=dark', base+'/api/export', 'blob:'+base+'/id'):
            self.assertTrue(nav.allow_navigation(base, url))
        with patch.object(nav.webbrowser, 'open') as launch:
            self.assertFalse(nav.allow_navigation(base, 'https://github.com.evil.invalid/', True))
            launch.assert_not_called()
            self.assertFalse(nav.allow_navigation(base, 'https://github.com/falezor/Jellyfin-Database-editor', True))
            launch.assert_called_once()

    def test_http_startup_grace_is_bounded(self):
        wrong = dict(state='wrong', detail='HTTP 200')
        with patch.dict(j.CFG, restart_until=30), patch.object(j, 'jf_detect', return_value=wrong), \
                patch.object(j.time, 'monotonic', side_effect=[10, 31]):
            self.assertEqual(j.connection_status()['state'], 'starting')
            self.assertEqual(j.connection_status()['state'], 'wrong')

    def test_mac_cache_and_redirect(self):
        build = runpy.run_path(str(Path(__file__).parents[1] / 'packaging/build_macos.py'))
        (self.root / 'bad').write_bytes(b'changed')
        with self.assertRaises(ValueError):
            build['pinned_file'](self.root, 'bad', '0'*64)
        from urllib.request import Request
        for url in ('http://github.com/a', 'https://example.invalid/a'):
            with self.assertRaises(ValueError):
                build['VerifiedRedirect']().redirect_request(Request('https://github.com/a'), None, 302, '', {}, url)

    @unittest.skipUnless(shutil.which('node'), 'requires Node')
    def test_sql_generator(self):
        html = j.html_template()
        functions = html[html.index('function shellValue'):html.index("$('#gen').onclick")]
        uid = "O'Brien\nSQL\n123"
        script = functions + """
const id = JSON.parse(process.argv[1]);
console.log(JSON.stringify([false,true].map(win=>cleanupScript([id],"O'Brien.db",
             {kind:win?'windows':'systemd',name:'jellyfin'},win))));
"""
        output = subprocess.check_output(['node', '-e', script, json.dumps(uid)])
        linux, windows = json.loads(output)
        self.assertIn(r"O'\''Brien", linux)
        self.assertIn("O''Brien", windows)
        for value in (linux, windows):
            self.assertNotIn(uid, value)
            sql = value[value.index('BEGIN;'):value.index('COMMIT;')+7]
            db = sqlite3.connect(':memory:')
            try:
                db.execute("CREATE TABLE BaseItems (Id TEXT)")
                db.executemany("INSERT INTO BaseItems VALUES (?)", [(uid,), ('keep',)])
                db.executescript(sql)
                self.assertEqual(db.execute("SELECT * FROM BaseItems").fetchall(), [('keep',)])
            finally:
                db.close()

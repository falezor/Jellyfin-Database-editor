import hashlib
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
import io
import json
import os
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch

import jf_browser as app
import jf_updates as u


class UpdateTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.cache = self.root / 'state.json'
        self.payload = b'fixture'
        self.name = 'jellyfin-db-editor_1.0.10.deb'
        self.url = f'https://github.com/{u.REPO}/releases/download/v1.0.10/{self.name}'
        self.asset = dict(name=self.name, browser_download_url=self.url, state='uploaded',
                          digest='sha256:' + hashlib.sha256(self.payload).hexdigest(),
                          size=len(self.payload))
        self.release = dict(tag_name='v1.0.10', draft=False, prerelease=False, assets=[self.asset])
        key = Ed25519PrivateKey.generate()
        keys = patch.object(u, "UPDATE_KEYS", (key.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw).hex(),))
        keys.start()
        self.addCleanup(keys.stop)
        self.signature = key.sign(u.signature_message("1.0.10", self.asset["name"], self.asset["size"],
                                                      self.asset["digest"][7:]))
        self.up = self.create()

    def create(self):
        return u.Updater('1.0.9', self.cache, self.root / 'files', 'deb')

    def request(self, url):
        if url == u.API:
            return io.BytesIO(json.dumps(self.release).encode())
        if url == self.url + ".sig":
            return io.BytesIO(self.signature)
        self.assertEqual(url, self.url)
        return io.BytesIO(self.payload)

    def test_signature_is_bound_to_release_and_asset(self):
        args = ["1.0.10", self.asset["name"], self.asset["size"], self.asset["digest"][7:]]
        u.verify_update(self.signature, *args)
        for i, bad in enumerate(("1.0.11", "wrong", 0, "0" * 64)):
            with self.assertRaises(ValueError):
                u.verify_update(self.signature, *args[:i], bad, *args[i+1:])
        for sig in (b"", self.signature + b"x", bytes(64)):
            with self.assertRaises(ValueError):
                u.verify_update(sig, *args)
        with patch.object(u, "UPDATE_KEYS", ()), self.assertRaises(ValueError):
            u.verify_update(self.signature, *args)

    def test_failed_handoff_log(self):
        self.up.path = self.root / 'wrong.deb'
        self.up.path.write_bytes(b'changed')
        self.up.asset = dict(version='1.0.10', digest='0'*64)
        self.up.armed = True
        with self.assertRaises(ValueError):
            self.up.finish()
        result = json.loads(Path(str(self.cache) + '.result').read_text())
        self.assertEqual(result['result'], 'handoff-failed')
        self.assertFalse(self.up.armed)

    def test_only_stable_upgrades(self):
        self.assertEqual(u.API, 'https://api.github.com/repos/falezor/Jellyfin-Database-editor/releases/latest')
        with patch.object(u, 'request', self.request):
            self.assertTrue(u.latest('1.0.9', 'deb')['newer'])
            for current in ('1.0.10', '1.1.0'):
                self.assertFalse(u.latest(current, 'deb')['newer'])
            for overrides in (dict(draft=True), dict(prerelease=True), dict(tag_name='1.0.11-rc1'),
                              dict(tag_name='dev'), dict(tag_name='v1.0.11-beta')):
                with patch.dict(self.release, overrides), self.assertRaises(u.InvalidRelease):
                    u.latest('1.0.9', 'deb')

    def test_local_build_to_stable(self):
        self.assertLess(u.version('1.0.4.9'), u.version('1.0.4.23'))
        for kind in ('windows', 'deb'):
            name = u.filenames(kind, '1.0.5')[0]
            url = f'https://github.com/{u.REPO}/releases/download/v1.0.5/{name}'
            with patch.object(u, 'request', self.request), patch.dict(self.release, tag_name='v1.0.5'), \
                    patch.dict(self.asset, name=name, browser_download_url=url):
                local = u.Updater('1.0.4.23', self.cache, self.root / 'files', kind)
                local.worker('check')
                self.assertEqual(local.asset['name'], name)
                cached = u.Updater(local.current, self.cache, local.folder, kind)
                self.assertTrue(cached.status()['available'])
                self.assertFalse(u.latest('1.0.5.1', kind)['newer'])
        with patch.object(u, 'request', self.request), patch.dict(self.release, tag_name='v1.0.5.1'):
            with self.assertRaises(u.InvalidRelease):
                u.latest('1.0.4.23', 'deb')
        for bad in ('1.0.4.', '1.0.4.23.1', '1.0.4.23-dev'):
            with self.assertRaises(u.InvalidRelease):
                u.version(bad)

    def test_assets(self):
        for kind, suffix in [('windows', '_setup.exe'), ('portable', '_portable.zip'),
                             ('pkg', 'x86_64.pkg'), ('source', '1.0.10.zip'),
                             ('appimage', '.AppImage'), ('deb', '.deb')]:
            with patch.object(u.platform, 'machine', return_value='x86_64'):
                self.assertTrue(u.filenames(kind, '1.0.10')[0].endswith(suffix))
        with patch.object(u.platform, 'machine', return_value='arm64'):
            self.assertTrue(u.filenames('pkg', '1.0.10')[0].endswith('arm64.pkg'))
        for bad in (dict(digest=None), dict(size=0), dict(size=u.MAX_FILE+1),
                    dict(browser_download_url='https://example.org/other')):
            with patch.dict(self.asset, bad), patch.object(u, 'request', self.request):
                self.assertNotIn('url', u.latest('1.0.9', 'deb'))
        with self.assertRaises(u.InvalidRelease):
            u.GitHubRedirect().redirect_request(None, None, 302, '', {}, 'https://example.com/')

    def test_auto_daily_and_opt_out(self):
        with patch.object(u, 'request', side_effect=self.request) as req:
            self.up.worker('auto')
            other = self.create()
            other.start('auto')
            self.assertTrue(other.status()['available'])
            other.enabled = False
            other.last = 0
            other.save()
            self.create().start('auto')
            self.assertEqual(req.call_count, 1)
            other.enabled = True
            other.last = int(time.time()) - u.DAY
            other.start('auto')
            for _ in range(100):
                if other.status()['phase'] == 'idle':
                    break
                time.sleep(.01)
            self.assertEqual(other.phase, 'idle')
            self.assertEqual(req.call_count, 2)

    def test_offline(self):
        with patch.object(u, 'request', side_effect=OSError()) as req:
            self.up.worker('auto')
            self.assertEqual(self.up.error, 'offline')
            self.create().start('auto')
            self.assertEqual(req.call_count, 1)

    def test_unsigned_download_fails_closed(self):
        with patch.object(u, 'request', side_effect=self.request), patch.object(u, 'UPDATE_KEYS', ()):
            self.up.worker('check')
            self.up.worker('download')
            self.assertEqual(self.up.error, 'invalid')
            self.assertIsNone(self.up.path)

    def test_untrusted_cache_and_bad_download(self):
        with patch.object(u, 'request', side_effect=self.request) as req:
            self.up.worker('check')
            self.up.asset['url'] = 'https://example.org'
            self.up.save()
            other = self.create()
            other.worker('download')
            self.assertEqual(req.call_count, 2)
            self.assertIsNone(other.path)
            self.payload = b'invalid'
            other.worker('download')
            self.assertEqual(other.error, 'invalid')
            self.assertIsNone(other.path)
            self.assertFalse(list(other.folder.iterdir()))

    @patch.dict(os.environ, JF_QUIT_FILE='test', SystemRoot='C:/Windows')
    def test_windows_restart(self):
        self.up.kind = 'windows'
        self.up.asset = dict(version='1.0.10', digest=hashlib.sha256(self.payload).hexdigest())
        self.up.path = self.root / 'setup.exe'
        self.up.path.write_bytes(self.payload)
        action = dict(action='install', version='1.0.10')
        with patch.object(app, 'UPDATER', self.up), patch.object(app, 'RESTARTING', False), \
                patch.object(app, 'windows_admin', return_value=False), \
                patch.object(os, 'geteuid', return_value=1000, create=True), \
                patch.dict(app.STATE, dirty=0, loading=False, sqljob=None), \
                patch.object(u.subprocess, 'CREATE_NO_WINDOW', 0, create=True), \
                patch.object(u.subprocess, 'Popen') as run:
            with patch.object(app, 'ACTIVE_POSTS', 1):
                self.assertTrue(app.api_updates(action)['blocked'])
            with patch.dict(app.STATE, dirty=1):
                self.assertFalse(app.api_updates(action)['restarting'])
            run.assert_not_called()
            self.assertTrue(app.api_updates(action)['restarting'])
            with self.assertRaises(ValueError):
                app.api_updates(action)
            run.assert_called_once()
            env = run.call_args.kwargs['env']
            self.assertEqual(env['JF_TARGET'], '1.0.10')
            self.assertEqual(env['JF_INSTALLER'], str(self.up.path))
            self.assertNotIn('JF_QUIT_FILE', env)
            self.assertFalse(self.up.armed)

    @patch.dict(os.environ, JF_QUIT_FILE='test')
    def test_handoff_requires_consent_and_clean_session(self):
        with patch.object(u, 'request', self.request):
            self.up.worker('check')
            self.up.worker('download')
        self.assertEqual(self.up.path.read_bytes(), self.payload)
        install = dict(action='install', version='1.0.10')
        with patch.object(app, 'UPDATER', self.up), patch.object(app, 'windows_admin', return_value=False), \
                patch.object(os, 'geteuid', return_value=1000, create=True), \
                patch.dict(app.STATE, dirty=1, loading=False, sqljob=None), patch.object(u.subprocess, 'Popen') as run:
            self.assertFalse(app.api_updates(install)['armed'])
            app.STATE['dirty'] = 0
            with app.LOCK:
                self.assertFalse(app.api_updates(install)['armed'])
            with patch.object(app, 'windows_admin', return_value=True), self.assertRaises(ValueError):
                app.api_updates(install)
            self.assertTrue(app.api_updates(install)['armed'])
            app.api_updates(dict(action='cancel'))
            self.up.finish()
            run.assert_not_called()
            app.api_updates(install)
            self.up.finish()
            run.assert_called_once()
            app.api_updates(install)
            self.up.path.write_bytes(b'changed')
            with self.assertRaises(u.InvalidRelease):
                self.up.finish()
            run.assert_called_once()

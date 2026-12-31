import base64
import gzip
import io
import os
import tempfile
import unittest
from email.message import Message
from pathlib import Path
from unittest.mock import Mock, patch

from PIL import Image
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

import jf_browser as j
import jf_updates as updates
from scripts.sign_updates import sign


class MediumTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.photo = self.root / 'file.bin'
        Image.new('RGB', (32, 24), color='blue').save(self.photo, format='JPEG')
        self.original = self.photo.read_bytes()
        self.roots = j.approved_images([str(self.root)])
        self.handler = object.__new__(j.Handler)
        self.handler.headers = Message()

    def test_user_reencodes_and_strips_extra_bytes(self):
        self.photo.write_bytes(self.original + b'unused-trailing-data')
        with patch.object(j, 'windows_admin', return_value=False), patch.object(os, 'geteuid', return_value=1000, create=True):
            data = j.thumbnail(str(self.photo))
            self.assertTrue(data.startswith(b'\x89PNG'))
            self.assertNotIn(b'unused-trailing-data', data)
            self.photo.write_bytes(b'Not a photo')
            self.assertIsNone(j.thumbnail(str(self.photo)))

    def test_elevated_only_trusted(self):
        with patch.object(j, 'windows_admin', return_value=True), patch.object(j, 'IMAGE_ROOTS', ()):
            self.assertIsNone(j.thumbnail(str(self.photo)))
        with patch.object(j, 'windows_admin', return_value=True), patch.object(j, 'IMAGE_ROOTS', self.roots):
            self.assertIsNotNone(j.thumbnail(str(self.photo)))
        self.assertIsNone(j.image_bytes(str(self.root / '..' / self.root.name / 'file.bin'), self.roots))

    def test_symlink_outside(self):
        folder = self.root / 'trusted'
        folder.mkdir()
        link = folder / 'link'
        try:
            link.symlink_to(self.photo)
        except OSError:
            self.skipTest('Creating symlinks requires elevated Windows permissions')
        self.assertIsNone(j.image_bytes(str(link), j.approved_images([str(folder)])))

    def test_no_raw_cache_or_privileged_copy(self):
        with patch.object(j, 'windows_admin', return_value=False), patch.object(os, 'geteuid', return_value=1000, create=True), \
             patch.object(j, 'image_bytes', side_effect=PermissionError), patch.object(j, 'priv_alive', return_value=True), \
             patch.object(j, 'priv_call', return_value={'ok': False}) as rpc:
            self.assertIsNone(j.thumbnail(str(self.photo)))
            rpc.assert_called_once_with({'op': 'image', 'src': str(self.photo)})

    def test_host_port(self):
        with patch.dict(j.CFG, own_port=8099):
            for name in ['localhost:bad', 'localhost:8100', '[::1]other', 'localhost@evil', 'localhost:0']:
                self.assertFalse(j.host_ok(name))

    def test_auth(self):
        auth = j.RemoteAuth('new-password-for-test')
        valid = 'Basic ' + base64.b64encode(b'editor:new-password-for-test').decode()
        with patch.object(j.time, 'monotonic', return_value=1):
            self.assertEqual(auth.status('A', None), 401)
            for _ in range(5):
                self.assertEqual(auth.status('A', 'bad'), 401)
            self.assertEqual(auth.status('A', valid), 429)
            self.assertEqual(auth.status('B', valid), 200)
        with patch.object(j.time, 'monotonic', return_value=62):
            self.assertEqual(auth.status('A', valid), 200)

    def test_https_requires_login_before_token_or_post(self):
        import datetime
        import http.client
        import ipaddress
        import ssl
        import threading
        from cryptography import x509
        from cryptography.hazmat.primitives import hashes, serialization
        from cryptography.hazmat.primitives.asymmetric import ec

        key = ec.generate_private_key(ec.SECP256R1())
        name = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, 'localhost')])
        now = datetime.datetime.now(datetime.timezone.utc)
        cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name)
                .public_key(key.public_key()).serial_number(1)
                .not_valid_before(now - datetime.timedelta(minutes=1))
                .not_valid_after(now + datetime.timedelta(hours=1))
                .add_extension(x509.SubjectAlternativeName([x509.IPAddress(ipaddress.ip_address('127.0.0.1'))]), False)
                .sign(key, hashes.SHA256()))
        pem = self.root / 'test.pem'
        pem.write_bytes(cert.public_bytes(Encoding.PEM) +
                        key.private_bytes(Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.load_cert_chain(str(pem))
        client = ssl.create_default_context(cadata=cert.public_bytes(Encoding.PEM).decode())
        auth = j.RemoteAuth('integration-test-password')
        with j.ThreadingHTTPServer(('127.0.0.1', 0), j.Handler) as server, \
             patch.dict(j.CFG, own_port=server.server_port, remote_auth=auth), \
             patch.object(j, 'page_html', return_value='ok'):
            server.socket = ctx.wrap_socket(server.socket, server_side=True, do_handshake_on_connect=False)
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                for method, headers, expected in [('POST', {}, 401), ('GET', {}, 401),
                                                  ('GET', {'Authorization': auth.expected}, 200)]:
                    conn = http.client.HTTPSConnection('127.0.0.1', server.server_port, context=client, timeout=5)
                    try:
                        conn.request(method, '/', headers=headers)
                        res = conn.getresponse()
                        self.assertEqual(res.status, expected)
                        if expected == 200:
                            self.assertIn('Secure', res.getheader('Set-Cookie'))
                        else:
                            self.assertIsNone(res.getheader('Set-Cookie'))
                        res.read()
                    finally:
                        conn.close()
            finally:
                server.shutdown()
                thread.join(5)

    def test_invalid_length(self):
        for lengths in ([], ['-1'], ['3', '3'], ['99999999999'], ['abc']):
            self.handler.headers = Message()
            for length in lengths:
                self.handler.headers['Content-Length'] = length
            with self.assertRaises(ValueError):
                self.handler.body_size('/api/load')
        self.handler.headers = Message()
        self.handler.headers['Content-Length'] = '12'
        self.handler.headers['Transfer-Encoding'] = 'chunked'
        with self.assertRaises(ValueError):
            self.handler.body_size('/api/load')

    def test_gzip_and_truncation_cleanup(self):
        data = gzip.compress(b'x' * 4096)
        with patch.object(j, 'work_tmp', return_value=str(self.root)), patch.object(j, 'MAX_IMPORT', 1024), \
             patch.object(j, 'sql_job'), patch.object(j, 'build_sql_db') as build:
            for n in (len(data), len(data)+1):
                with self.assertRaises(ValueError):
                    j.api_import_sql(Mock(headers={}, rfile=io.BytesIO(data)), n)
                self.assertEqual(list(self.root.iterdir()), [self.photo])
            build.assert_not_called()

    def test_low_disk(self):
        with patch.object(j.shutil, 'disk_usage', return_value=Mock(free=1000)), self.assertRaises(ValueError):
            j.require_space(self.root, 1)

    def test_signing_tool(self):
        import hashlib
        key = Ed25519PrivateKey.generate()
        public = key.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw).hex()
        for project in ('desktop', 'cockpit'):
            asset = self.root / (project + '-1.0.5.sh')
            asset.write_bytes(b'test')
            sign(key, project, '1.0.5', asset)
            sig = Path(str(asset) + '.sig').read_bytes()
            args = ('1.0.5', asset.name, 4, hashlib.sha256(b'test').hexdigest())
            with patch.object(updates, 'UPDATE_KEYS', (public,)):
                if project == 'desktop':
                    updates.verify_update(sig, *args)
                else:
                    with self.assertRaises(ValueError):
                        updates.verify_update(sig, *args)

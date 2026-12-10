import hashlib
import http.server
import json
import os
import socket
import ssl
import subprocess
import tempfile
import threading
import time
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID


class TestPhase9Gate1TlsAndTokens(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.td = tempfile.TemporaryDirectory(prefix="nexus_p9_g1_")
        cls.base = Path(cls.td.name)
        cls.auth_dir = cls.base / "auth"
        cls.auth_dir.mkdir(parents=True, exist_ok=True)
        cls.trusted_file = cls.auth_dir / "trusted_phones.json"
        cls.shield_dir = cls.base / "shield"
        cls.shield_dir.mkdir(parents=True, exist_ok=True)
        cls.mem_file = cls.base / "memory.json"
        cls.mem_file.write_text("{}", encoding="utf-8")
        cls.conv_file = cls.base / "conversations.json"
        cls.conv_file.write_text("{}", encoding="utf-8")

        cls._orig_env = dict(os.environ)
        os.environ["NEXUS_TEST_MODE"] = "1"
        os.environ["FREE_ONLY_MODE"] = "true"
        os.environ["NEXUS_TEST_DATA_DIR"] = str(cls.base)
        os.environ["NEXUS_AUTH_DIR"] = str(cls.auth_dir)
        os.environ["NEXUS_TRUSTED_DEVICES_FILE"] = str(cls.trusted_file)
        os.environ["NEXUS_SHIELD_DIR"] = str(cls.shield_dir)
        os.environ["NEXUS_MEMORY_FILE"] = str(cls.mem_file)
        os.environ["NEXUS_CONVERSATIONS_FILE"] = str(cls.conv_file)

        # Verify test-fixture containment without reading or hashing canonical data/
        resolved_base = cls.base.resolve()
        repo_data_dir = (Path(__file__).resolve().parent.parent / "data").resolve()
        assert not cls.base.is_symlink(), "Temporary test root must not be a symlink"
        for p in (cls.auth_dir, cls.trusted_file, cls.shield_dir, cls.mem_file, cls.conv_file):
            assert not p.is_symlink(), f"Test path must not be a symlink: {p}"
            rp = p.resolve()
            assert rp.is_relative_to(resolved_base), f"Test path escaped temp root: {rp}"
            assert not rp.is_relative_to(repo_data_dir), f"Test path resolved into canonical data/: {rp}"

    @classmethod
    def tearDownClass(cls):
        os.environ.clear()
        os.environ.update(cls._orig_env)
        cls.td.cleanup()

    def test_01_provision_local_tls_acl_and_leaf_renewal(self):
        from scripts.provision_local_tls import provision_local_tls

        tls_dir = self.base / "tls_prov"
        info1 = provision_local_tls(tls_dir, san_ips=["192.168.1.50"], san_dns=["nexus-pc.local"])
        self.assertIn("ca_sha256_fingerprint", info1)
        self.assertNotIn("ca_key_path", info1)
        self.assertTrue(Path(info1["ca_cert_path"]).is_file())
        self.assertTrue(Path(info1["leaf_cert_path"]).is_file())
        self.assertTrue(Path(info1["leaf_key_path"]).is_file())

        if os.name == "nt":
            acl_out = subprocess.run(
                ["icacls", info1["leaf_key_path"]],
                capture_output=True,
                text=True,
                shell=False,
                check=True,
            ).stdout
            self.assertNotIn("Everyone", acl_out)
            self.assertNotIn("BUILTIN\\Users", acl_out)

        cert1 = x509.load_pem_x509_certificate(Path(info1["leaf_cert_path"]).read_bytes())
        info2 = provision_local_tls(tls_dir, san_ips=["192.168.1.50"], renew_leaf_only=True)
        cert2 = x509.load_pem_x509_certificate(Path(info2["leaf_cert_path"]).read_bytes())
        self.assertEqual(info1["ca_sha256_fingerprint"], info2["ca_sha256_fingerprint"])
        self.assertNotEqual(cert1.serial_number, cert2.serial_number)

    def test_02_tls_config_fails_closed_on_missing_expired_or_san_mismatch(self):
        from core.config.tls_config import TlsConfigurationError, validate_server_tls_config
        from scripts.provision_local_tls import provision_local_tls

        # Loopback and non-loopback both fail closed when TLS is disabled or certs missing
        with patch.dict(os.environ, {"NEXUS_TLS_ENABLED": "0", "NEXUS_TLS_CERT": "", "NEXUS_TLS_KEY": ""}):
            with self.assertRaises(TlsConfigurationError):
                validate_server_tls_config("127.0.0.1")
            with self.assertRaises(TlsConfigurationError):
                validate_server_tls_config("192.168.1.50")

        # TLS enabled with missing files -> fail closed
        with patch.dict(os.environ, {"NEXUS_TLS_ENABLED": "1", "NEXUS_TLS_CERT": str(self.base / "missing.crt"), "NEXUS_TLS_KEY": str(self.base / "missing.key")}):
            with self.assertRaises(TlsConfigurationError):
                validate_server_tls_config("127.0.0.1")

        # Valid cert with SAN 192.168.1.50 -> passes for 192.168.1.50, fails for 192.168.1.99
        tls_dir = self.base / "tls_val"
        info = provision_local_tls(tls_dir, san_ips=["192.168.1.50"])
        with patch.dict(os.environ, {"NEXUS_TLS_ENABLED": "1", "NEXUS_TLS_CERT": info["leaf_cert_path"], "NEXUS_TLS_KEY": info["leaf_key_path"]}):
            cert_p, key_p = validate_server_tls_config("192.168.1.50")
            self.assertEqual(str(cert_p), info["leaf_cert_path"])
            with self.assertRaises(TlsConfigurationError):
                validate_server_tls_config("192.168.1.99")

        # Expired cert -> fail closed
        exp_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        now = datetime.now(timezone.utc)
        subj = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "expired.local")])
        exp_cert = (
            x509.CertificateBuilder()
            .subject_name(subj)
            .issuer_name(subj)
            .public_key(exp_key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(now - timedelta(days=10))
            .not_valid_after(now - timedelta(days=1))
            .add_extension(x509.SubjectAlternativeName([x509.DNSName("localhost")]), critical=False)
            .sign(exp_key, hashes.SHA256())
        )
        exp_cert_path = self.base / "exp.crt"
        exp_key_path = self.base / "exp.key"
        exp_cert_path.write_bytes(exp_cert.public_bytes(serialization.Encoding.PEM))
        exp_key_path.write_bytes(
            exp_key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
        )
        with patch.dict(os.environ, {"NEXUS_TLS_ENABLED": "1", "NEXUS_TLS_CERT": str(exp_cert_path), "NEXUS_TLS_KEY": str(exp_key_path)}):
            with self.assertRaises(TlsConfigurationError):
                validate_server_tls_config("localhost")

    def test_03_local_https_handshake_trusted_vs_untrusted_and_san_mismatch(self):
        from core.config.tls_config import build_server_ssl_context
        from scripts.provision_local_tls import provision_local_tls

        tls_dir = self.base / "tls_live"
        info = provision_local_tls(tls_dir)
        server_ctx = build_server_ssl_context(Path(info["leaf_cert_path"]), Path(info["leaf_key_path"]))

        def _drive_tls_handshake(client_ctx: ssl.SSLContext, server_hostname: str) -> None:
            c_in, c_out = ssl.MemoryBIO(), ssl.MemoryBIO()
            s_in, s_out = ssl.MemoryBIO(), ssl.MemoryBIO()
            c_ssl = client_ctx.wrap_bio(c_in, c_out, server_side=False, server_hostname=server_hostname)
            s_ssl = server_ctx.wrap_bio(s_in, s_out, server_side=True)
            for _ in range(20):
                c_done = s_done = False
                try:
                    c_ssl.do_handshake()
                    c_done = True
                except ssl.SSLWantReadError:
                    pass
                out = c_out.read()
                if out:
                    s_in.write(out)
                try:
                    s_ssl.do_handshake()
                    s_done = True
                except ssl.SSLWantReadError:
                    pass
                sout = s_out.read()
                if sout:
                    c_in.write(sout)
                if c_done and s_done:
                    return
            raise AssertionError("TLS handshake did not complete")

        # 1. Trusted CA + matching SAN succeeds
        good_ctx = ssl.create_default_context(cafile=info["ca_cert_path"])
        _drive_tls_handshake(good_ctx, "localhost")

        # 2. Untrusted CA fails
        bad_ctx = ssl.create_default_context()
        with self.assertRaises(ssl.SSLCertVerificationError):
            _drive_tls_handshake(bad_ctx, "localhost")

        # 3. Hostname mismatch fails even with trusted CA
        with self.assertRaises(ssl.SSLCertVerificationError):
            _drive_tls_handshake(good_ctx, "evil.local")

    def test_04_companion_token_expiry_legacy_fail_closed_and_test_isolation(self):
        from core.auth import companion_token

        # Fail closed in NEXUS_TEST_MODE=1 without isolated path vars
        with patch.dict(os.environ, {"NEXUS_TEST_MODE": "1", "NEXUS_TRUSTED_DEVICES_FILE": "", "NEXUS_TEST_DATA_DIR": "", "NEXUS_AUTH_DIR": ""}):
            with self.assertRaises(RuntimeError):
                companion_token.get_trusted_devices_file()

        # OD-6: Reject '..' traversal, outside-root paths, and symlink escapes under NEXUS_TEST_MODE=1
        outside_path = self.base.parent / "outside_trusted_phones.json"
        traversal_path = str(self.auth_dir / ".." / ".." / "outside.json")
        for bad_override in (str(outside_path), traversal_path):
            with patch.dict(os.environ, {"NEXUS_TEST_MODE": "1", "NEXUS_TEST_DATA_DIR": str(self.auth_dir), "NEXUS_TRUSTED_DEVICES_FILE": bad_override}):
                with self.assertRaises(RuntimeError):
                    companion_token.get_trusted_devices_file()

        with patch.dict(os.environ, {"NEXUS_TEST_MODE": "1", "NEXUS_TEST_DATA_DIR": str(self.auth_dir), "NEXUS_TRUSTED_DEVICES_FILE": str(self.auth_dir / "sym_link.json")}):
            with patch.object(Path, "is_symlink", return_value=True):
                with self.assertRaises(RuntimeError):
                    companion_token.get_trusted_devices_file()

        tok_file = self.auth_dir / "isolated_tokens.json"
        with patch.dict(os.environ, {"NEXUS_TRUSTED_DEVICES_FILE": str(tok_file)}):
            # Valid token with TTL
            self.assertTrue(companion_token.register_token("tok_valid", owner="alice", ttl_seconds=120))
            ok, owner, meta = companion_token.validate_token("tok_valid")
            self.assertTrue(ok)
            self.assertEqual(owner, "alice")
            self.assertIn("expires_at", meta)

            # Expired token fails closed and is pruned
            self.assertTrue(companion_token.register_token("tok_exp", owner="alice", ttl_seconds=1))
            data = json.loads(tok_file.read_text(encoding="utf-8"))
            data["tok_exp"]["expires_at"] = int(time.time()) - 5
            # Legacy token without expires_at + malformed expires_at
            data["tok_legacy"] = {"owner": None, "device_name": "Legacy", "created_at": 0, "legacy": True}
            data["tok_bad_exp"] = {"owner": "alice", "expires_at": "never"}
            tok_file.write_text(json.dumps(data), encoding="utf-8")

            for bad_tok in ("tok_exp", "tok_legacy", "tok_bad_exp"):
                ok_b, owner_b, _ = companion_token.validate_token(bad_tok)
                self.assertFalse(ok_b, f"Expected fail-closed for {bad_tok}")
                self.assertIsNone(owner_b)

            remaining = json.loads(tok_file.read_text(encoding="utf-8"))
            self.assertNotIn("tok_exp", remaining)
            self.assertNotIn("tok_legacy", remaining)
            self.assertNotIn("tok_bad_exp", remaining)

    def test_05_revoke_token_auth_cross_device_and_bridge_visibility(self):
        from core.auth import companion_token
        from server.server import app
        from server.pc_bridge import BridgeHTTPHandler

        resolved_tok_file = companion_token.get_trusted_devices_file().resolve()
        self.assertTrue(resolved_tok_file.is_relative_to(self.base.resolve()))

        tok_a = "tok_device_a_123"
        tok_b = "tok_device_b_456"
        self.assertTrue(companion_token.register_token(tok_a, owner="owner_user", device_name="PhoneA", ttl_seconds=300))
        self.assertTrue(companion_token.register_token(tok_b, owner="owner_user", device_name="PhoneB", ttl_seconds=300))

        class _FakeBridgeReq:
            def __init__(self, tok):
                self.headers = {"Authorization": f"Bearer {tok}"}

        # Both tokens initially accepted by bridge check_auth
        self.assertTrue(BridgeHTTPHandler.check_auth(_FakeBridgeReq(tok_a)))
        self.assertTrue(BridgeHTTPHandler.check_auth(_FakeBridgeReq(tok_b)))

        client = app.test_client()

        # 1. Unauthenticated revoke -> 401
        r_unauth = client.post("/api/sync/revoke-token", json={"token": tok_a})
        self.assertEqual(r_unauth.status_code, 401)

        # 2. Companion A trying to revoke Companion B -> 403
        r_cross = client.post(
            "/api/sync/revoke-token",
            headers={"Authorization": f"Bearer {tok_a}"},
            json={"token": tok_b},
        )
        self.assertEqual(r_cross.status_code, 403)
        self.assertTrue(companion_token.is_token_valid(tok_b))

        # 3. Companion A revoking itself -> 200 and bridge immediately rejects tok_a
        r_self = client.post(
            "/api/sync/revoke-token",
            headers={"Authorization": f"Bearer {tok_a}"},
            json={"token": tok_a},
        )
        self.assertEqual(r_self.status_code, 200)
        self.assertFalse(companion_token.is_token_valid(tok_a))
        self.assertFalse(BridgeHTTPHandler.check_auth(_FakeBridgeReq(tok_a)))
        self.assertTrue(BridgeHTTPHandler.check_auth(_FakeBridgeReq(tok_b)))

        # 4. Owner web session revoking Companion B -> 200 and bridge immediately rejects tok_b
        owner_sess = {"username": "owner_user", "role": "ADMIN", "session_id": "s_owner", "csrf_token": "csrf_ok"}
        with patch("server.server.get_request_session", return_value=(owner_sess, "cookie")), \
             patch("core.auth.decorators.get_request_session", return_value=(owner_sess, "cookie")):
            r_owner = client.post(
                "/api/sync/revoke-token",
                headers={"X-CSRF-Token": "csrf_ok"},
                json={"token": tok_b},
            )
        self.assertEqual(r_owner.status_code, 200)
        self.assertFalse(companion_token.is_token_valid(tok_b))
        self.assertFalse(BridgeHTTPHandler.check_auth(_FakeBridgeReq(tok_b)))

    def test_06_https_only_url_and_redirect_rejection(self):
        import ssl
        import urllib.error
        import urllib.request
        from core.config.tls_config import (
            NoRedirectHTTPRedirectHandler,
            TlsConfigurationError,
            build_client_ssl_context,
            validate_https_url,
        )
        from scripts.provision_local_tls import provision_local_tls

        self.assertEqual(
            validate_https_url("https://127.0.0.1:3000/api/settings"),
            "https://127.0.0.1:3000/api/settings",
        )
        for bad_url in ("http://127.0.0.1:3000/api/settings", "", "ftp://127.0.0.1/x", "https://"):
            with self.assertRaises(TlsConfigurationError):
                validate_https_url(bad_url)

        handler = NoRedirectHTTPRedirectHandler()
        req = urllib.request.Request("https://127.0.0.1:3000/api/settings")
        with self.assertRaises(urllib.error.HTTPError) as exc_ctx:
            handler.redirect_request(req, None, 302, "Found", {}, "http://127.0.0.1:3000/api/settings")
        try:
            self.assertEqual(exc_ctx.exception.code, 302)
        finally:
            exc_ctx.exception.close()

        tls_dir = self.base / "tls_client"
        info = provision_local_tls(tls_dir, san_ips=["127.0.0.1"])
        ctx = build_client_ssl_context(info["ca_cert_path"])
        self.assertEqual(ctx.minimum_version, ssl.TLSVersion.TLSv1_2)
        self.assertEqual(ctx.verify_mode, ssl.CERT_REQUIRED)
        self.assertTrue(ctx.check_hostname)

        with self.assertRaises(TlsConfigurationError):
            build_client_ssl_context(self.base / "nonexistent_ca.crt")

        # Workstream B: Reject fallback to NEXUS_TLS_CERT when NEXUS_TLS_CA_CERT is unset
        with patch.dict(os.environ, {"NEXUS_TLS_CA_CERT": "", "NEXUS_TLS_CERT": info["ca_cert_path"]}):
            with self.assertRaises(TlsConfigurationError):
                build_client_ssl_context()

        # Workstream B: Reject server leaf certificate passed as CA trust anchor (ca=False)
        with self.assertRaises(TlsConfigurationError):
            build_client_ssl_context(info["leaf_cert_path"])

        # Workstream B: Reject expired CA certificate
        exp_ca_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        now = datetime.now(timezone.utc)
        exp_ca_subj = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Expired CA")])
        exp_ca_cert = (
            x509.CertificateBuilder()
            .subject_name(exp_ca_subj)
            .issuer_name(exp_ca_subj)
            .public_key(exp_ca_key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(now - timedelta(days=10))
            .not_valid_after(now - timedelta(days=1))
            .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
            .add_extension(
                x509.KeyUsage(
                    digital_signature=False, content_commitment=False, key_encipherment=False,
                    data_encipherment=False, key_agreement=False, key_cert_sign=True,
                    crl_sign=True, encipher_only=False, decipher_only=False,
                ),
                critical=True,
            )
            .sign(exp_ca_key, hashes.SHA256())
        )
        exp_ca_path = self.base / "expired_ca.crt"
        exp_ca_path.write_bytes(exp_ca_cert.public_bytes(serialization.Encoding.PEM))
        with self.assertRaises(TlsConfigurationError):
            build_client_ssl_context(exp_ca_path)

    def test_07_deployment_mode_bind_and_production_fail_closed(self):
        from core.config.tls_config import TlsConfigurationError, validate_deployment_bind

        with patch.dict(os.environ, {"NEXUS_DEPLOYMENT_MODE": "development"}):
            self.assertEqual(validate_deployment_bind("127.0.0.1"), "development")
            self.assertEqual(validate_deployment_bind("localhost"), "development")
            with self.assertRaises(TlsConfigurationError):
                validate_deployment_bind("192.168.1.50")
            with self.assertRaises(TlsConfigurationError):
                validate_deployment_bind("0.0.0.0")

        with patch.dict(os.environ, {"NEXUS_DEPLOYMENT_MODE": "production"}):
            self.assertEqual(validate_deployment_bind("192.168.1.50"), "production")

        with patch.dict(os.environ, {"NEXUS_DEPLOYMENT_MODE": "staging"}):
            with self.assertRaises(TlsConfigurationError):
                validate_deployment_bind("127.0.0.1")

    def test_08_pc_bridge_no_http_literals_and_auth_redaction(self):
        repo_root = Path(__file__).resolve().parent.parent
        bridge_text = (repo_root / "server" / "pc_bridge.py").read_text(encoding="utf-8")
        self.assertNotIn("http://", bridge_text)
        self.assertIn("[REDACTED]", bridge_text)
        self.assertIn("validate_server_tls_config", bridge_text)

    def test_09_wildcard_advertised_host_and_ipv6_san_normalization(self):
        from core.config.tls_config import TlsConfigurationError, validate_server_tls_config
        from scripts.provision_local_tls import provision_local_tls

        tls_dir = self.base / "tls_wc"
        info = provision_local_tls(
            tls_dir,
            san_ips=["192.168.1.50", "::1", "2001:db8::1"],
            san_dns=["nexus-pc.local"],
        )
        base_env = {"NEXUS_TLS_ENABLED": "1", "NEXUS_TLS_CERT": info["leaf_cert_path"], "NEXUS_TLS_KEY": info["leaf_key_path"]}

        # Wildcard bind without NEXUS_TLS_ADVERTISED_HOST -> fail closed
        with patch.dict(os.environ, {**base_env, "NEXUS_TLS_ADVERTISED_HOST": ""}):
            with self.assertRaises(TlsConfigurationError):
                validate_server_tls_config("0.0.0.0")
            with self.assertRaises(TlsConfigurationError):
                validate_server_tls_config("::")

        # Valid comma-separated IPv4, bracketed IPv6, and DNS advertised hosts
        with patch.dict(os.environ, {**base_env, "NEXUS_TLS_ADVERTISED_HOST": "192.168.1.50,[2001:db8::1],nexus-pc.local"}):
            cert_p, _ = validate_server_tls_config("0.0.0.0")
            self.assertEqual(str(cert_p), info["leaf_cert_path"])

        # Concrete bracketed IPv6 bind normalization
        with patch.dict(os.environ, {**base_env, "NEXUS_TLS_ADVERTISED_HOST": ""}):
            cert_p, _ = validate_server_tls_config("[::1]")
            self.assertEqual(str(cert_p), info["leaf_cert_path"])

        # Reject wildcard, empty segment, or SAN-mismatched advertised host
        for bad_adv in ("0.0.0.0", "192.168.1.50,", "10.0.0.99", "wrong.local"):
            with patch.dict(os.environ, {**base_env, "NEXUS_TLS_ADVERTISED_HOST": bad_adv}):
                with self.assertRaises(TlsConfigurationError):
                    validate_server_tls_config("0.0.0.0")

    def test_10_startup_validator_https_probe_unit(self):
        import http.client
        import urllib.error
        from core.utils.startup_validator import identify_running_nexus_https
        from scripts.provision_local_tls import provision_local_tls

        tls_dir = self.base / "tls_probe"
        info = provision_local_tls(tls_dir)

        # Error-handling: missing CA / URLError / IncompleteRead -> PORT_OCCUPIED_OTHER (no exception escape)
        with patch.dict(os.environ, {"NEXUS_TLS_CA_CERT": ""}):
            self.assertEqual(identify_running_nexus_https("127.0.0.1", 3000), "PORT_OCCUPIED_OTHER")

        with patch.dict(os.environ, {"NEXUS_TLS_CA_CERT": info["ca_cert_path"]}):
            with patch("core.config.tls_config.build_https_opener") as mock_opener_fn:
                mock_opener_fn.return_value.open.side_effect = urllib.error.URLError("conn refused")
                self.assertEqual(identify_running_nexus_https("127.0.0.1", 3000), "PORT_OCCUPIED_OTHER")

                class _IncompleteResp:
                    status = 200
                    def __enter__(self): return self
                    def __exit__(self, *a): return False
                    def read(self): raise http.client.IncompleteRead(b'{"success":')

                mock_opener_fn.return_value.open.side_effect = None
                mock_opener_fn.return_value.open.return_value = _IncompleteResp()
                self.assertEqual(identify_running_nexus_https("127.0.0.1", 3000), "PORT_OCCUPIED_OTHER")

                class _FakeResp:
                    status = 200
                    def __enter__(self): return self
                    def __exit__(self, *a): return False
                    def read(self): return b'{"success": true, "configured": true, "authenticated": false, "dev_bypass": false}'

                mock_opener_fn.return_value.open.return_value = _FakeResp()
                self.assertEqual(identify_running_nexus_https("127.0.0.1", 3000), "NEXUS_RUNNING")

    def test_11_loopback_tcp_https_listener_integration(self):
        import errno
        import urllib.error
        from core.config.tls_config import build_https_opener, build_server_ssl_context
        from core.utils.startup_validator import identify_running_nexus_https
        from scripts.provision_local_tls import provision_local_tls

        tls_dir = self.base / "tls_tcp_int"
        info = provision_local_tls(tls_dir)

        class _StatusHandler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                if self.path == "/api/auth/status":
                    body = b'{"success": true, "configured": true, "authenticated": false, "dev_bypass": false}'
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.end_headers()
                    self.wfile.write(body)
            def log_message(self, *args):
                pass

        try:
            srv = http.server.HTTPServer(("127.0.0.1", 0), _StatusHandler)
        except PermissionError as exc:
            self.skipTest(f"Environment denied loopback socket bind ({exc})")
        except OSError as exc:
            if getattr(exc, "winerror", None) == 10013 or getattr(exc, "errno", None) in (errno.EACCES, errno.EPERM):
                self.skipTest(f"Environment denied loopback socket bind ({exc})")
            raise

        srv_ctx = build_server_ssl_context(Path(info["leaf_cert_path"]), Path(info["leaf_key_path"]))
        srv.socket = srv_ctx.wrap_socket(srv.socket, server_side=True)
        port = srv.server_address[1]
        t = threading.Thread(target=srv.serve_forever, daemon=True)
        t.start()
        try:
            with patch.dict(os.environ, {"NEXUS_TLS_CA_CERT": info["ca_cert_path"]}):
                opener = build_https_opener(info["ca_cert_path"])
                try:
                    with opener.open(f"https://127.0.0.1:{port}/api/auth/status", timeout=2.0) as r:
                        self.assertEqual(r.status, 200)
                except urllib.error.URLError as exc:
                    reason = exc.reason
                    is_env_denied = (
                        isinstance(reason, PermissionError)
                        and (
                            getattr(reason, "winerror", None) == 10013
                            or getattr(reason, "errno", None) in (errno.EACCES, errno.EPERM)
                        )
                    ) or (
                        isinstance(reason, OSError)
                        and getattr(reason, "winerror", None) == 10013
                    )
                    if is_env_denied:
                        self.skipTest(
                            f"Outbound loopback TCP connections are blocked by the execution environment ({reason})"
                        )
                    raise
                self.assertEqual(identify_running_nexus_https("127.0.0.1", port), "NEXUS_RUNNING")
        finally:
            srv.shutdown()
            srv.server_close()
            t.join(timeout=2.0)


if __name__ == "__main__":
    unittest.main()

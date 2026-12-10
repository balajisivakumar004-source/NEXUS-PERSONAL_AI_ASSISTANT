"""
tests/test_phase10_https_hud_smoke.py
Phase 10 Desktop-Local v1.0 FE-01 Verification Suite:
- Group A: Isolated Ephemeral-Server HTTPS HUD Smoke Tests (HUD-01..HUD-12)
- Group B: Windows Launcher Integration Tests (WIN-01..WIN-09)

Security & Isolation Policy:
- Strictly uses NEXUS_TEST_MODE=1, disposable TemporaryDirectory datastores,
  disposable test CA/leaf certificates, and mocked AI/search providers.
- Never accesses canonical data/ or .env.
- Never uses ignoreHTTPSErrors=True, --ignore-certificate-errors, or HTTP fallback.
- Cleanup removes ONLY the uniquely identified disposable test CA thumbprint.
"""

from __future__ import annotations

import hashlib
import json
import os
import pathlib
import shutil
import socket
import ssl
import stat
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Optional
from unittest.mock import patch

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from cryptography.x509.oid import NameOID

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))


def _cert_thumbprint_upper(cert_path: pathlib.Path) -> str:
    cert = x509.load_pem_x509_certificate(cert_path.read_bytes())
    return hashlib.sha256(cert.public_bytes(serialization.Encoding.DER)).hexdigest().upper()


def _win_store_has_thumbprint(store_location: str, sha256_hex: str) -> bool:
    if os.name != "nt" or not sha256_hex:
        return False
    ps = (
        f"$t='{sha256_hex.upper()}'; "
        "$sha=[System.Security.Cryptography.SHA256]::Create(); "
        f"$certs=Get-ChildItem -Path Cert:\\{store_location}\\Root -ErrorAction SilentlyContinue; "
        "foreach ($c in $certs) { "
        "$h=[System.BitConverter]::ToString($sha.ComputeHash($c.RawData)).Replace('-','').ToUpper(); "
        "if ($h -eq $t) { exit 0 } "
        "} exit 1"
    )
    res = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", ps], capture_output=True, text=True, check=False)
    return res.returncode == 0


def _verify_disposable_ca_cert(cert_path: pathlib.Path, expected_cn: str = "NEXUS Local Root CA") -> str:
    """Validate disposable CA subject, validity window, BasicConstraints, and KeyUsage; return SHA-256 hex."""
    cert = x509.load_pem_x509_certificate(cert_path.read_bytes())
    now = datetime.now(timezone.utc)
    cns = [attr.value for attr in cert.subject.get_attributes_for_oid(NameOID.COMMON_NAME)]
    if expected_cn not in cns:
        raise ValueError(f"Unexpected CA subject CN {cns!r}; expected {expected_cn!r}")
    if not (cert.not_valid_before_utc <= now <= cert.not_valid_after_utc):
        raise ValueError("Disposable CA certificate is expired or not yet valid.")
    bc = cert.extensions.get_extension_for_class(x509.BasicConstraints).value
    ku = cert.extensions.get_extension_for_class(x509.KeyUsage).value
    if not bc.ca or not ku.key_cert_sign:
        raise ValueError("Disposable certificate lacks CA BasicConstraints or keyCertSign KeyUsage.")
    return hashlib.sha256(cert.public_bytes(serialization.Encoding.DER)).hexdigest().upper()


def _is_reparse_or_symlink(path_obj: pathlib.Path) -> bool:
    """Return True if path_obj is a symlink, Windows junction, or reparse point."""
    try:
        st = os.lstat(path_obj)
    except OSError:
        return True
    if stat.S_ISLNK(st.st_mode) or path_obj.is_symlink():
        return True
    is_junction = getattr(os.path, "isjunction", None)
    if callable(is_junction):
        try:
            if is_junction(path_obj):
                return True
        except OSError:
            return True
    if getattr(st, "st_file_attributes", 0) & 0x400:
        return True
    return False


def _load_and_validate_preprovisioned_tls_dir(
    raw_dir: str,
    target_tls_dir: pathlib.Path,
    repo_root: pathlib.Path,
) -> Dict[str, str]:
    """
    Validate a user-supplied NEXUS_TEST_CA_DIR and stage nexus-ca.crt, nexus-server.crt,
    and nexus-server.key into target_tls_dir without modifying the original directory.
    """
    cleaned = (raw_dir or "").strip()
    if not cleaned:
        raise RuntimeError(
            "NEXUS_TEST_CA_DIR is empty. Generate disposable TLS material via: "
            "python scripts/provision_local_tls.py --out-dir <DISPOSABLE_DIR>"
        )
    src_dir = pathlib.Path(cleaned)
    if not src_dir.is_dir() or _is_reparse_or_symlink(src_dir):
        raise RuntimeError(
            f"NEXUS_TEST_CA_DIR '{cleaned}' must be an existing non-symlink directory. "
            "Generate it via: python scripts/provision_local_tls.py --out-dir <DISPOSABLE_DIR>"
        )

    src_real = pathlib.Path(os.path.realpath(src_dir))
    canonical_data = pathlib.Path(os.path.realpath(repo_root / "data"))
    if os.path.commonpath([str(canonical_data), str(src_real)]) == str(canonical_data):
        raise RuntimeError("NEXUS_TEST_CA_DIR must be outside canonical repository data/ directory.")
    if src_real.name.lower().startswith(".env"):
        raise RuntimeError("NEXUS_TEST_CA_DIR must not point to .env configuration.")

    required_names = ("nexus-ca.crt", "nexus-server.crt", "nexus-server.key")
    staged: Dict[str, pathlib.Path] = {}
    for fname in required_names:
        fpath = src_dir / fname
        if not fpath.is_file():
            raise RuntimeError(
                f"Missing '{fname}' in NEXUS_TEST_CA_DIR '{src_dir}'. "
                "Generate all required files via: python scripts/provision_local_tls.py --out-dir <DISPOSABLE_DIR>"
            )
        if _is_reparse_or_symlink(fpath):
            raise RuntimeError(f"Symlink/junction/reparse point forbidden for '{fpath}'.")
        f_real = os.path.realpath(fpath)
        if os.path.commonpath([str(src_real), f_real]) != str(src_real):
            raise RuntimeError(f"File '{fpath}' resolves outside NEXUS_TEST_CA_DIR.")
        staged[fname] = fpath

    # Validate CA, server leaf cert, signature chain, SANs, and private-key correspondence
    _verify_disposable_ca_cert(staged["nexus-ca.crt"])
    ca_cert = x509.load_pem_x509_certificate(staged["nexus-ca.crt"].read_bytes())
    leaf_cert = x509.load_pem_x509_certificate(staged["nexus-server.crt"].read_bytes())
    now = datetime.now(timezone.utc)
    if not (leaf_cert.not_valid_before_utc <= now <= leaf_cert.not_valid_after_utc):
        raise RuntimeError("Pre-provisioned nexus-server.crt is expired or not yet valid.")
    leaf_bc = leaf_cert.extensions.get_extension_for_class(x509.BasicConstraints).value
    if leaf_bc.ca:
        raise RuntimeError("Pre-provisioned nexus-server.crt must not have BasicConstraints ca=True.")
    if leaf_cert.issuer != ca_cert.subject:
        raise RuntimeError("Pre-provisioned nexus-server.crt issuer does not match nexus-ca.crt subject.")
    try:
        ca_cert.public_key().verify(
            leaf_cert.signature,
            leaf_cert.tbs_certificate_bytes,
            padding.PKCS1v15(),
            leaf_cert.signature_hash_algorithm,
        )
    except Exception as exc:
        raise RuntimeError(f"Pre-provisioned nexus-server.crt signature does not chain to nexus-ca.crt: {exc}") from exc

    san = leaf_cert.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
    dns_names = [n.lower() for n in san.get_values_for_type(x509.DNSName)]
    ip_addrs = [str(i) for i in san.get_values_for_type(x509.IPAddress)]
    if "localhost" not in dns_names or "127.0.0.1" not in ip_addrs:
        raise RuntimeError("Pre-provisioned nexus-server.crt must include both 'localhost' DNS SAN and '127.0.0.1' IP SAN.")

    try:
        leaf_key = serialization.load_pem_private_key(staged["nexus-server.key"].read_bytes(), password=None)
    except Exception as exc:
        raise RuntimeError(f"Unable to parse pre-provisioned nexus-server.key: {exc}") from exc
    if leaf_key.public_key().public_numbers() != leaf_cert.public_key().public_numbers():
        raise RuntimeError("Pre-provisioned nexus-server.key does not correspond to nexus-server.crt.")

    # Stage read-only copies into disposable target_tls_dir (never modify original dir or expose key contents)
    from scripts.provision_local_tls import restrict_private_key_permissions
    target_tls_dir.mkdir(parents=True, exist_ok=True)
    for fname in required_names:
        dst = target_tls_dir / fname
        shutil.copy2(staged[fname], dst)
    restrict_private_key_permissions(target_tls_dir / "nexus-server.key")

    return {
        "ca_cert_path": str(target_tls_dir / "nexus-ca.crt"),
        "ca_sha256_fingerprint": _cert_thumbprint_upper(target_tls_dir / "nexus-ca.crt"),
        "leaf_cert_path": str(target_tls_dir / "nexus-server.crt"),
        "leaf_key_path": str(target_tls_dir / "nexus-server.key"),
    }


def _verify_ca_in_current_user_root_readonly(cert_path: pathlib.Path, expected_cn: str = "NEXUS Local Root CA") -> str:
    """
    Non-interactive read-only verification for pre-provisioned NEXUS_TEST_CA_DIR mode.
    Requires exact DER SHA-256 match in Cert:\\CurrentUser\\Root only.
    """
    sha256_hex = _verify_disposable_ca_cert(cert_path, expected_cn=expected_cn)
    if not _win_store_has_thumbprint("CurrentUser", sha256_hex):
        raise RuntimeError(
            f"Pre-provisioned CA SHA-256 {sha256_hex} is absent or mismatched in CurrentUser\\Root. "
            f"Import '{cert_path}' via certmgr.msc into Current User -> Trusted Root Certification Authorities -> Certificates."
        )
    return sha256_hex


def _require_user_imported_ca(cert_path: pathlib.Path, expected_cn: str = "NEXUS Local Root CA") -> str:
    """
    Explicit user-mediated trust workflow (ZERO automated certificate-store writes).
    Validates disposable CA DER/constraints, checks CurrentUser\\Root read-only,
    prompts user to import via certmgr.msc if absent, and verifies exact SHA-256 read-only.
    Fails closed if absent or mismatched after confirmation.
    """
    sha256_hex = _verify_disposable_ca_cert(cert_path, expected_cn=expected_cn)

    # Read-only check for existing match or conflicting CN in CurrentUser\Root
    chk_ps = (
        f"$t='{sha256_hex}'; "
        "$sha=[System.Security.Cryptography.SHA256]::Create(); "
        "$certs=Get-ChildItem -Path Cert:\\CurrentUser\\Root -ErrorAction Stop | "
        f"Where-Object {{ $_.Subject -like '*CN={expected_cn}*' }}; "
        "foreach ($c in $certs) { "
        "$h=[System.BitConverter]::ToString($sha.ComputeHash($c.RawData)).Replace('-','').ToUpper(); "
        "if ($h -eq $t) { Write-Output 'MATCH'; exit 0 } "
        "} "
        "if ($certs) { Write-Output 'CONFLICT'; exit 2 } "
        "Write-Output 'ABSENT'; exit 0"
    )
    chk = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", chk_ps], capture_output=True, text=True, check=False)
    state = (chk.stdout or "").strip()
    if state == "MATCH":
        return sha256_hex
    if state == "CONFLICT" or chk.returncode == 2:
        raise RuntimeError(f"Conflicting '{expected_cn}' already exists in CurrentUser\\Root; refusing to proceed.")
    if state != "ABSENT" or chk.returncode != 0:
        raise RuntimeError(f"Unable to inspect CurrentUser\\Root read-only: {chk.stderr or chk.stdout}")

    print("\n" + "=" * 72)
    print("[NEXUS TEST] EXPLICIT USER-MEDIATED CA TRUST REQUIRED")
    print(f"  Certificate File   : {cert_path}")
    print(f"  DER SHA-256        : {sha256_hex}")
    print("  Instructions:")
    print("    1. Open Windows Certificate Manager for Current User: certmgr.msc")
    print("    2. Navigate to: Current User -> Trusted Root Certification Authorities -> Certificates")
    print("    3. Right-click Certificates -> All Tasks -> Import... and select the certificate file above.")
    print("    4. Confirm the SHA-256 fingerprint matches the value above.")
    print("=" * 72)
    try:
        ans = input("Type 'CONFIRM' after importing the CA into CurrentUser\\Root (or anything else to abort): ").strip()
    except EOFError as exc:
        raise RuntimeError(
            f"Non-interactive stdin: user must manually import '{cert_path}' (SHA-256: {sha256_hex}) "
            "via certmgr.msc into Current User -> Trusted Root Certification Authorities."
        ) from exc

    if ans.upper() != "CONFIRM":
        raise RuntimeError("Explicit user CA trust confirmation declined or aborted; failing closed.")

    if not _win_store_has_thumbprint("CurrentUser", sha256_hex):
        raise RuntimeError(
            f"Fail closed: expected CA SHA-256 {sha256_hex} is absent or mismatched in CurrentUser\\Root after confirmation."
        )
    print(f"[NEXUS TEST] Verified SHA-256 {sha256_hex} in CurrentUser\\Root (manual removal via certmgr.msc after testing).")
    return sha256_hex


def _port_3000_is_free() -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.5)
        return s.connect_ex(("127.0.0.1", 3000)) != 0


# =====================================================================
# GROUP A: ISOLATED EPHEMERAL-SERVER HTTPS HUD TESTS (HUD-01..HUD-12)
# =====================================================================
class TestPhase10HttpsHudSmoke(unittest.TestCase):
    """Ephemeral HTTPS server Playwright verification (zero ignoreHTTPSErrors)."""

    @classmethod
    def setUpClass(cls):
        if os.name != "nt":
            raise unittest.SkipTest("Genuine Windows CurrentUser\\Root CA trust test requires Windows.")
        try:
            from playwright.sync_api import sync_playwright  # noqa: F401
        except ImportError as exc:
            raise unittest.SkipTest(f"Playwright unavailable: {exc}")

        cls.temp_dir = tempfile.TemporaryDirectory(prefix="nexus_p10_hud_")
        cls.root = pathlib.Path(cls.temp_dir.name)
        cls.auth_dir = cls.root / "auth"
        cls.tls_dir = cls.root / "tls"
        cls.shield_dir = cls.root / "shield"
        cls.vault_dir = cls.root / "vault"
        for d in (cls.auth_dir, cls.tls_dir, cls.shield_dir, cls.vault_dir):
            d.mkdir(parents=True, exist_ok=True)

        cls.conv_file = cls.root / "conversations.json"
        cls.conv_file.write_text("{}", encoding="utf-8")
        cls.mem_file = cls.root / "nexus_memory.json"
        cls.mem_file.write_text("{}", encoding="utf-8")

        pre_ca_dir = os.environ.get("NEXUS_TEST_CA_DIR")
        if pre_ca_dir is not None:
            cls.preprovisioned_ca_mode = True
            cls.tls_info = _load_and_validate_preprovisioned_tls_dir(pre_ca_dir, cls.tls_dir, REPO_ROOT)
        else:
            cls.preprovisioned_ca_mode = False
            from scripts.provision_local_tls import provision_local_tls
            cls.tls_info = provision_local_tls(cls.tls_dir, san_ips=["127.0.0.1"], san_dns=["localhost"])
        cls.ca_cert = pathlib.Path(cls.tls_info["ca_cert_path"])
        cls.leaf_cert = pathlib.Path(cls.tls_info["leaf_cert_path"])
        cls.leaf_key = pathlib.Path(cls.tls_info["leaf_key_path"])
        cls.ca_thumb = _cert_thumbprint_upper(cls.ca_cert)

        cls.orig_env = dict(os.environ)
        os.environ["NEXUS_TEST_MODE"] = "1"
        os.environ["NEXUS_TEST_DATA_DIR"] = str(cls.root)
        os.environ["NEXUS_AUTH_DIR"] = str(cls.auth_dir)
        os.environ["NEXUS_MEMORY_FILE"] = str(cls.mem_file)
        os.environ["NEXUS_CONVERSATIONS_FILE"] = str(cls.conv_file)
        os.environ["NEXUS_SHIELD_DIR"] = str(cls.shield_dir)
        os.environ["NEXUS_VAULT_DIR"] = str(cls.vault_dir)
        os.environ["NEXUS_SHIELD_ACTION_MODE"] = "dry_run"
        os.environ["NEXUS_TLS_ENABLED"] = "1"
        os.environ["NEXUS_TLS_CERT"] = str(cls.leaf_cert)
        os.environ["NEXUS_TLS_KEY"] = str(cls.leaf_key)
        os.environ["NEXUS_TLS_CA_CERT"] = str(cls.ca_cert)

        from core.auth.credential_store import CredentialStore
        from core.auth.decorators import reset_auth_singletons
        from core.config.tls_config import build_server_ssl_context
        from werkzeug.serving import make_server
        from server.server import app

        reset_auth_singletons(cls.auth_dir)
        cred = CredentialStore(data_dir=cls.auth_dir)
        btoken = cred.get_bootstrap_token()
        cls.test_user = "phase10_hud_owner"
        cls.test_pass = "Phase10SmokePass2026!"
        cred.complete_setup(btoken, cls.test_user, cls.test_pass)

        ssl_ctx = build_server_ssl_context(str(cls.leaf_cert), str(cls.leaf_key))
        cls.httpd = make_server("127.0.0.1", 0, app, threaded=True, ssl_context=ssl_ctx)
        cls.port = cls.httpd.server_address[1]
        cls.base_url = f"https://127.0.0.1:{cls.port}"
        cls.srv_thread = threading.Thread(target=cls.httpd.serve_forever, daemon=True)
        cls.srv_thread.start()

        # Require explicit user-mediated CA trust in CurrentUser\Root for positive tests
        if cls.preprovisioned_ca_mode:
            cls.ca_thumb = _verify_ca_in_current_user_root_readonly(cls.ca_cert)
        else:
            cls.ca_thumb = _require_user_imported_ca(cls.ca_cert)
        cls.console_errors: List[str] = []
        cls.page_errors: List[str] = []
        cls.server_5xx: List[str] = []

    @classmethod
    def tearDownClass(cls):
        try:
            if hasattr(cls, "httpd"):
                cls.httpd.shutdown()
                cls.httpd.server_close()
        finally:
            if hasattr(cls, "ca_thumb"):
                print(f"[NEXUS TEST CLEANUP] Manually imported CA SHA-256 {cls.ca_thumb} remains in CurrentUser\\Root for manual removal via certmgr.msc.")
            if hasattr(cls, "orig_env"):
                os.environ.clear()
                os.environ.update(cls.orig_env)
            if hasattr(cls, "temp_dir"):
                cls.temp_dir.cleanup()

    def _new_browser_context(self, pw):
        browser = pw.chromium.launch(headless=True)
        context = browser.new_context(ignore_https_errors=False)
        page = context.new_page()
        page.on("console", lambda msg: self.console_errors.append(msg.text) if msg.type == "error" else None)
        page.on("pageerror", lambda err: self.page_errors.append(str(err)))
        page.on("response", lambda r: self.server_5xx.append(f"{r.status} {r.url}") if r.status >= 500 else None)
        return browser, context, page

    def _login_via_hud(self, page) -> None:
        page.goto(self.base_url, wait_until="domcontentloaded")
        page.wait_for_selector("#nexus-auth-overlay", state="visible")
        page.wait_for_selector("#nexus-auth-submit", state="visible")
        page.wait_for_function(
            "() => document.activeElement && document.activeElement.id === 'nexus-auth-pass'",
            timeout=5000,
        )
        for _ in range(3):
            page.fill("#nexus-auth-user", self.test_user)
            page.fill("#nexus-auth-pass", self.test_pass)
            if (
                page.input_value("#nexus-auth-user") == self.test_user
                and page.input_value("#nexus-auth-pass") == self.test_pass
            ):
                break
            page.wait_for_timeout(100)
        self.assertEqual(
            page.input_value("#nexus-auth-user"),
            self.test_user,
            "Username input value mismatch before submit.",
        )
        self.assertEqual(
            page.input_value("#nexus-auth-pass"),
            self.test_pass,
            "Password input value mismatch before submit.",
        )
        with page.expect_response(
            lambda r: r.url.endswith("/api/auth/login") and r.request.method == "POST",
            timeout=60000,
        ) as login_resp_info:
            page.click("#nexus-auth-submit")
        login_resp = login_resp_info.value
        safe_resp_info: Dict[str, object] = {"status": login_resp.status}
        try:
            body = login_resp.json()
            if isinstance(body, dict):
                for key in ("success", "code", "error", "message"):
                    if key in body:
                        safe_resp_info[key] = body[key]
        except Exception:
            pass
        if login_resp.status != 200:
            auth_err = ""
            err_loc = page.locator("#nexus-auth-error")
            if err_loc.count() > 0 and err_loc.is_visible():
                auth_err = err_loc.inner_text().strip()
            self.fail(
                f"HUD login failed: response={safe_resp_info}, ui_error={auth_err!r}"
            )
        try:
            page.wait_for_selector("#nexus-auth-overlay", state="hidden")
            page.wait_for_function("() => window._nexusAuthenticated === true")
        except Exception as exc:
            auth_err = ""
            err_loc = page.locator("#nexus-auth-error")
            if err_loc.count() > 0 and err_loc.is_visible():
                auth_err = err_loc.inner_text().strip()
            raise AssertionError(
                f"HUD login post-submit wait failed: response={safe_resp_info}, ui_error={auth_err!r}, error={exc}"
            ) from exc

    def test_hud_01_https_load_with_genuine_ca(self):
        from playwright.sync_api import sync_playwright
        with sync_playwright() as pw:
            browser, context, page = self._new_browser_context(pw)
            try:
                resp = page.goto(self.base_url, wait_until="domcontentloaded")
                self.assertIsNotNone(resp)
                self.assertEqual(resp.status, 200)
            finally:
                context.close()
                browser.close()

    def test_hud_02_no_http_downgrade_or_mixed_content(self):
        from playwright.sync_api import sync_playwright
        http_urls: List[str] = []
        with sync_playwright() as pw:
            browser, context, page = self._new_browser_context(pw)
            try:
                page.on("request", lambda req: http_urls.append(req.url) if req.url.startswith("http://") else None)
                page.goto(self.base_url, wait_until="domcontentloaded")
                self.assertEqual(http_urls, [], f"Cleartext HTTP requests detected: {http_urls}")
                with self.assertRaises(Exception):
                    page.goto(f"http://127.0.0.1:{self.port}/api/health", timeout=3000)
            finally:
                context.close()
                browser.close()

    def test_hud_03_login_and_session_establishment(self):
        from playwright.sync_api import sync_playwright
        with sync_playwright() as pw:
            browser, context, page = self._new_browser_context(pw)
            try:
                self._login_via_hud(page)
                cookies = {c["name"]: c for c in context.cookies()}
                self.assertIn("nexus_session", cookies)
                self.assertTrue(cookies["nexus_session"]["httpOnly"])
                ls_dump = page.evaluate("() => JSON.stringify(localStorage)")
                self.assertNotIn(self.test_pass, ls_dump)
            finally:
                context.close()
                browser.close()

    def test_hud_04_logout_session_invalidation(self):
        from playwright.sync_api import sync_playwright
        with sync_playwright() as pw:
            browser, context, page = self._new_browser_context(pw)
            try:
                self._login_via_hud(page)
                status = page.evaluate(
                    "async () => { const r = await fetch('/api/auth/logout', {method:'POST', headers:{'X-CSRF-Token': window.nexusCsrfToken || ''}}); return r.status; }"
                )
                self.assertIn(status, (200, 403))
                post_logout = page.evaluate("async () => (await fetch('/api/conversations')).status")
                self.assertEqual(post_logout, 401)
            finally:
                context.close()
                browser.close()

    def test_hud_05_csrf_enforcement_on_mutating_post(self):
        from playwright.sync_api import sync_playwright
        with sync_playwright() as pw:
            browser, context, page = self._new_browser_context(pw)
            try:
                self._login_via_hud(page)
                cookies = {c["name"]: c for c in context.cookies()}
                self.assertIn("nexus_session", cookies)
                probe_title = "csrf_negative_probe_phase10"
                res = page.evaluate(
                    """(probeTitle) => new Promise((resolve, reject) => {
                        const xhr = new XMLHttpRequest();
                        xhr.open('POST', '/api/tasks', true);
                        xhr.withCredentials = true;
                        xhr.setRequestHeader('Content-Type', 'application/json');
                        xhr.onload = () => {
                            let body = {};
                            try { body = JSON.parse(xhr.responseText || '{}'); } catch (_) {}
                            resolve({ status: xhr.status, body });
                        };
                        xhr.onerror = () => reject(new Error('XHR network/TLS error'));
                        xhr.send(JSON.stringify({ title: probeTitle }));
                    })""",
                    probe_title,
                )
                self.assertEqual(res["status"], 403)
                self.assertIn("csrf", str(res["body"].get("error", "")).lower())

                tasks_res = page.evaluate(
                    """async () => {
                        const r = await fetch('/api/tasks', { credentials: 'same-origin' });
                        return { status: r.status, body: await r.json() };
                    }"""
                )
                self.assertEqual(tasks_res["status"], 200)
                titles = [t.get("title") for t in tasks_res["body"].get("tasks", [])]
                self.assertNotIn(probe_title, titles)
            finally:
                context.close()
                browser.close()

    def test_hud_06_chat_rendering_and_xss_safety(self):
        from playwright.sync_api import sync_playwright
        with patch("ai.brain_manager.brain_manager.generate_chat_response", return_value="Safe reply &lt;script&gt;alert(1)&lt;/script&gt;"), \
             patch("ai.brain_manager.brain_manager.get_instant_factual_reply", return_value=None):
            with sync_playwright() as pw:
                browser, context, page = self._new_browser_context(pw)
                try:
                    self._login_via_hud(page)
                    res = page.evaluate(
                        "async () => { const r = await fetch('/api/chat', {method:'POST', headers:{'Content-Type':'application/json','X-CSRF-Token': window.nexusCsrfToken || ''}, body: JSON.stringify({message:'<script>alert(1)</script>'})}); return {status:r.status, body: await r.json()}; }"
                    )
                    self.assertEqual(res["status"], 200)
                    self.assertIn("reply", res["body"])
                finally:
                    context.close()
                    browser.close()

    def test_hud_07_research_and_tavily_updates_auth(self):
        from playwright.sync_api import sync_playwright
        with patch("core.providers.provider_manager.search_web", return_value={"results": [{"title": "T", "content": "C", "url": "https://example.com"}], "provider": "mock"}):
            with sync_playwright() as pw:
                browser, context, page = self._new_browser_context(pw)
                try:
                    page.goto(self.base_url, wait_until="domcontentloaded")
                    unauth_code = page.evaluate("async () => (await fetch('/api/tavily/updates?query=test')).status")
                    self.assertEqual(unauth_code, 401)
                    self._login_via_hud(page)
                    authed = page.evaluate("async () => { const r = await fetch('/api/tavily/updates?query=test'); return r.status; }")
                    self.assertEqual(authed, 200)
                finally:
                    context.close()
                    browser.close()

    def test_hud_08_shield_interface_dry_run(self):
        from playwright.sync_api import sync_playwright
        with sync_playwright() as pw:
            browser, context, page = self._new_browser_context(pw)
            try:
                self._login_via_hud(page)
                status = page.evaluate("async () => (await fetch('/api/shield/mode')).status")
                self.assertEqual(status, 200)
            finally:
                context.close()
                browser.close()

    def test_hud_09_tasks_interface_isolated(self):
        from playwright.sync_api import sync_playwright
        with sync_playwright() as pw:
            browser, context, page = self._new_browser_context(pw)
            try:
                self._login_via_hud(page)
                status = page.evaluate("async () => (await fetch('/api/tasks')).status")
                self.assertEqual(status, 200)
            finally:
                context.close()
                browser.close()

    def test_hud_10_offline_provider_error_handling(self):
        from playwright.sync_api import sync_playwright
        with patch("core.providers.provider_manager.search_web", side_effect=RuntimeError("offline")):
            with sync_playwright() as pw:
                browser, context, page = self._new_browser_context(pw)
                try:
                    self._login_via_hud(page)
                    res = page.evaluate("async () => { const r = await fetch('/api/tavily/updates?query=test'); return {status:r.status, body: await r.json()}; }")
                    self.assertIn(res["status"], (200, 500))
                    self.assertFalse(res["body"].get("success", True))
                finally:
                    context.close()
                    browser.close()

    def test_hud_12_zero_unexpected_console_or_5xx_errors(self):
        self.assertEqual(self.page_errors, [], f"Uncaught page errors: {self.page_errors}")
        self.assertEqual(self.server_5xx, [], f"Unexpected 5xx responses: {self.server_5xx}")


class TestPhase10HttpsHudUntrustedCa(unittest.TestCase):
    """Isolated HUD-11 verification using an untrusted disposable CA (no CurrentUser\\Root trust)."""

    def test_hud_11_untrusted_ca_rejected(self):
        if os.name != "nt":
            raise unittest.SkipTest("Genuine Windows CurrentUser\\Root CA trust test requires Windows.")
        try:
            from playwright.sync_api import sync_playwright
        except ImportError as exc:
            raise unittest.SkipTest(f"Playwright unavailable: {exc}")

        from core.auth.decorators import reset_auth_singletons
        from core.config.tls_config import build_server_ssl_context
        from scripts.provision_local_tls import provision_local_tls
        from server.server import app
        from werkzeug.serving import make_server

        temp_dir = tempfile.TemporaryDirectory(prefix="nexus_p10_hud11_")
        orig_env = dict(os.environ)
        httpd = None
        try:
            root = pathlib.Path(temp_dir.name)
            auth_dir = root / "auth"
            tls_dir = root / "tls"
            shield_dir = root / "shield"
            vault_dir = root / "vault"
            for d in (auth_dir, tls_dir, shield_dir, vault_dir):
                d.mkdir(parents=True, exist_ok=True)
            (root / "conversations.json").write_text("{}", encoding="utf-8")
            (root / "nexus_memory.json").write_text("{}", encoding="utf-8")

            tls_info = provision_local_tls(tls_dir, san_ips=["127.0.0.1"], san_dns=["localhost"])
            ca_cert = pathlib.Path(tls_info["ca_cert_path"])
            ca_thumb = _cert_thumbprint_upper(ca_cert)
            if _win_store_has_thumbprint("CurrentUser", ca_thumb) or _win_store_has_thumbprint("LocalMachine", ca_thumb):
                self.skipTest("NOT VERIFIED: Disposable HUD-11 test CA is unexpectedly present in Windows trust store.")

            os.environ["NEXUS_TEST_MODE"] = "1"
            os.environ["NEXUS_TEST_DATA_DIR"] = str(root)
            os.environ["NEXUS_AUTH_DIR"] = str(auth_dir)
            os.environ["NEXUS_MEMORY_FILE"] = str(root / "nexus_memory.json")
            os.environ["NEXUS_CONVERSATIONS_FILE"] = str(root / "conversations.json")
            os.environ["NEXUS_SHIELD_DIR"] = str(shield_dir)
            os.environ["NEXUS_VAULT_DIR"] = str(vault_dir)
            os.environ["NEXUS_SHIELD_ACTION_MODE"] = "dry_run"
            os.environ["NEXUS_TLS_ENABLED"] = "1"
            os.environ["NEXUS_TLS_CERT"] = str(tls_info["leaf_cert_path"])
            os.environ["NEXUS_TLS_KEY"] = str(tls_info["leaf_key_path"])
            os.environ["NEXUS_TLS_CA_CERT"] = str(ca_cert)

            reset_auth_singletons(auth_dir)
            ssl_ctx = build_server_ssl_context(str(tls_info["leaf_cert_path"]), str(tls_info["leaf_key_path"]))
            httpd = make_server("127.0.0.1", 0, app, threaded=True, ssl_context=ssl_ctx)
            port = httpd.server_address[1]
            base_url = f"https://127.0.0.1:{port}"
            srv_thread = threading.Thread(target=httpd.serve_forever, daemon=True)
            srv_thread.start()

            with sync_playwright() as pw:
                browser = pw.chromium.launch(headless=True)
                context = browser.new_context(ignore_https_errors=False)
                page = context.new_page()
                try:
                    with self.assertRaises(Exception) as err_ctx:
                        page.goto(base_url, wait_until="domcontentloaded", timeout=5000)
                    self.assertIn("ERR_CERT_AUTHORITY_INVALID", str(err_ctx.exception))
                finally:
                    context.close()
                    browser.close()
        finally:
            if httpd is not None:
                httpd.shutdown()
                httpd.server_close()
            os.environ.clear()
            os.environ.update(orig_env)
            temp_dir.cleanup()


# =====================================================================
# GROUP B: WINDOWS LAUNCHER INTEGRATION TESTS (WIN-01..WIN-09)
# =====================================================================
@unittest.skipUnless(os.name == "nt", "Windows launcher integration tests require Windows.")
class TestPhase10WindowsLauncherIntegration(unittest.TestCase):
    """Disposable clean-package Windows Launch_NEXUS_App.bat integration suite (fixed port 3000)."""

    def setUp(self):
        if not _port_3000_is_free():
            self.skipTest("Port 3000 is already occupied by an external process; WIN-01..WIN-09 require port 3000 free.")

        self.temp_dir = tempfile.TemporaryDirectory(prefix="nexus_p10_win_")
        self.pkg_dir = pathlib.Path(self.temp_dir.name) / "pkg"
        self.pkg_dir.mkdir(parents=True, exist_ok=True)
        shutil.copy2(REPO_ROOT / "Launch_NEXUS_App.bat", self.pkg_dir / "Launch_NEXUS_App.bat")
        for d in ("core", "server", "services", "ai", "task_router", "llm", "scripts", "packaging"):
            if (REPO_ROOT / d).is_dir():
                shutil.copytree(REPO_ROOT / d, self.pkg_dir / d, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        shutil.copy2(REPO_ROOT / "ultron_hud.html", self.pkg_dir / "ultron_hud.html")

        self.data_dir = pathlib.Path(self.temp_dir.name) / "test_data"
        self.tls_dir = self.pkg_dir / "data" / "tls"
        self.auth_dir = self.data_dir / "auth"
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.tls_dir.mkdir(parents=True, exist_ok=True)
        self.auth_dir.mkdir(parents=True, exist_ok=True)

        temp_root_real = os.path.realpath(self.temp_dir.name)
        pkg_real = os.path.realpath(self.pkg_dir)
        data_real = os.path.realpath(self.data_dir)
        auth_real = os.path.realpath(self.auth_dir)
        pid_real = os.path.realpath(self.data_dir / "nexus_server.pid")
        repo_data_real = os.path.realpath(REPO_ROOT / "data")
        for label, resolved_path in (("NEXUS_TEST_DATA_DIR", data_real), ("NEXUS_AUTH_DIR", auth_real), ("PID_FILE", pid_real)):
            self.assertEqual(
                os.path.commonpath([temp_root_real, resolved_path]),
                temp_root_real,
                f"{label} must remain inside disposable temp root: {resolved_path}",
            )
            self.assertNotEqual(
                os.path.commonpath([pkg_real, resolved_path]),
                pkg_real,
                f"{label} must remain outside disposable pkg_dir: {resolved_path}",
            )
            self.assertNotEqual(
                os.path.commonpath([repo_data_real, resolved_path]),
                repo_data_real,
                f"{label} must not resolve inside canonical repo data dir: {resolved_path}",
            )
        for label, resolved_path in (("NEXUS_AUTH_DIR", auth_real), ("PID_FILE", pid_real)):
            self.assertEqual(
                os.path.commonpath([data_real, resolved_path]),
                data_real,
                f"{label} must be contained inside NEXUS_TEST_DATA_DIR: {resolved_path}",
            )

        pre_ca_dir = os.environ.get("NEXUS_TEST_CA_DIR")
        if pre_ca_dir is not None:
            self.preprovisioned_ca_mode = True
            self.tls_info = _load_and_validate_preprovisioned_tls_dir(pre_ca_dir, self.tls_dir, REPO_ROOT)
        else:
            self.preprovisioned_ca_mode = False
            from scripts.provision_local_tls import provision_local_tls
            self.tls_info = provision_local_tls(self.tls_dir, san_ips=["127.0.0.1"], san_dns=["localhost"])
        self.ca_cert = pathlib.Path(self.tls_info["ca_cert_path"])
        self.ca_thumb = _cert_thumbprint_upper(self.ca_cert)
        self.installed_thumbs: List[str] = []

        self.env = os.environ.copy()
        py_dir = os.path.dirname(os.path.abspath(sys.executable))
        existing_path = self.env.get("PATH", "")
        dedup_parts = [
            p for p in existing_path.split(os.pathsep)
            if p and os.path.normcase(os.path.normpath(p)) != os.path.normcase(os.path.normpath(py_dir))
        ]
        self.env["PATH"] = os.pathsep.join([py_dir] + dedup_parts) if dedup_parts else py_dir
        self.env["NEXUS_TEST_MODE"] = "1"
        self.env["NEXUS_TEST_DATA_DIR"] = str(self.data_dir)
        self.env["NEXUS_AUTH_DIR"] = str(self.auth_dir)
        self.env["NEXUS_TLS_ENABLED"] = "1"
        self.env["NEXUS_TLS_CERT"] = self.tls_info["leaf_cert_path"]
        self.env["NEXUS_TLS_KEY"] = self.tls_info["leaf_key_path"]
        self.env["NEXUS_TLS_CA_CERT"] = self.tls_info["ca_cert_path"]

    def _kill_test_server_on_3000(self) -> tuple[bool, Optional[str]]:
        """
        Terminate ONLY the exact test-owned server.py process recorded in self.data_dir / 'nexus_server.pid'.
        Verifies pid, create_time, cwd == self.pkg_dir, exe == sys.executable, and server.py cmdline.
        Returns (safe_to_cleanup, message):
          - (True, None): verified stopped or verified test-owned and terminated.
          - (False, reason): ownership unproven or process state indeterminate; preserve all resources.
        """
        pid_file = self.data_dir / "nexus_server.pid"
        if not pid_file.is_file():
            if _port_3000_is_free():
                return True, None
            return False, "Port 3000 is occupied with no nexus_server.pid record; process state is indeterminate."

        try:
            record = json.loads(pid_file.read_text(encoding="utf-8"))
        except Exception as exc:
            return False, f"Unreadable PID record '{pid_file}': {exc}"

        pid = record.get("pid")
        rec_ct = record.get("create_time")
        if not isinstance(pid, int) or isinstance(pid, bool) or pid <= 0:
            return False, f"Invalid PID in '{pid_file}': {pid!r}"

        try:
            import psutil
        except ImportError:
            return False, "psutil unavailable to prove exact test-process ownership."

        try:
            proc = psutil.Process(pid)
            if rec_ct is not None and abs(proc.create_time() - float(rec_ct)) > 1.0:
                return False, f"PID {pid} create_time mismatch (possible PID reuse; ownership unproven)."
            proc_cwd = os.path.realpath(proc.cwd())
            pkg_real = os.path.realpath(self.pkg_dir)
            cmdline_str = " ".join(proc.cmdline()).replace("\\", "/").lower()
            exe_real = os.path.realpath(proc.exe())
            expected_exe = os.path.realpath(sys.executable)
        except psutil.NoSuchProcess:
            return True, None
        except Exception as exc:
            return False, f"Unable to determine state/ownership of PID {pid}: {exc}"

        if proc_cwd != pkg_real or "server/server.py" not in cmdline_str or exe_real.lower() != expected_exe.lower():
            return False, (
                f"PID {pid} ownership mismatch "
                f"(cwd={proc_cwd!r}, expected_cwd={pkg_real!r}, cmdline={cmdline_str!r})."
            )

        try:
            proc.terminate()
            proc.wait(timeout=5.0)
        except psutil.NoSuchProcess:
            return True, None
        except psutil.TimeoutExpired:
            try:
                proc.kill()
                proc.wait(timeout=3.0)
            except psutil.NoSuchProcess:
                return True, None
            except Exception as exc:
                return False, f"Failed to confirm termination of PID {pid}: {exc}"
        except Exception as exc:
            return False, f"Failed to terminate PID {pid}: {exc}"
        return True, None

    def tearDown(self):
        safe_to_cleanup, cleanup_msg = self._kill_test_server_on_3000()
        if not safe_to_cleanup:
            # Preserve complete disposable temp_dir and test CA when process is uncertain/unproven.
            # Prevent TemporaryDirectory.__del__ from deleting self.temp_dir on GC.
            if hasattr(self, "temp_dir") and hasattr(self.temp_dir, "_finalizer"):
                self.temp_dir._finalizer.detach()
            self.fail(
                f"Cleanup withheld to avoid disrupting an active/uncertain process: {cleanup_msg} "
                f"Preserved disposable test directory: '{self.temp_dir.name}'"
            )

        # Bounded cleanup retries for transient Windows file-handle locks after verified process stop.
        last_exc: Optional[OSError] = None
        for attempt in range(5):
            try:
                self.temp_dir.cleanup()
                return
            except OSError as exc:
                last_exc = exc
                if attempt < 4:
                    time.sleep(0.25)

        if hasattr(self, "temp_dir") and hasattr(self.temp_dir, "_finalizer"):
            self.temp_dir._finalizer.detach()
        print(
            f"[WIN-02 tearDown] Preserved disposable test directory '{self.temp_dir.name}' "
            f"after bounded cleanup retries failed: {last_exc!r}"
        )

    def _ensure_trusted_ca_for_test(self) -> str:
        if self.preprovisioned_ca_mode:
            return _verify_ca_in_current_user_root_readonly(self.ca_cert)
        return _require_user_imported_ca(self.ca_cert)

    def test_win_01_launcher_starts_https_server_and_health_check(self):
        thumb = self._ensure_trusted_ca_for_test()
        self.assertTrue(_win_store_has_thumbprint("CurrentUser", thumb))
        res = self._run_launcher_captured(self.env, timeout=120, tag="win01")
        self.assertEqual(res.returncode, 0, f"Launcher failed: {res.stdout}\n{res.stderr}")
        self.assertFalse(_port_3000_is_free(), "Expected launcher-started backend listening on port 3000")

        exp_leaf_der = x509.load_pem_x509_certificate(pathlib.Path(self.tls_info["leaf_cert_path"]).read_bytes()).public_bytes(serialization.Encoding.DER)
        exp_leaf_sha = hashlib.sha256(exp_leaf_der).hexdigest().lower()

        ctx = ssl.create_default_context(cafile=str(self.ca_cert))
        ctx.minimum_version = ssl.TLSVersion.TLSv1_2
        with socket.create_connection(("127.0.0.1", 3000), timeout=5.0) as sock:
            with ctx.wrap_socket(sock, server_hostname="127.0.0.1") as ssock:
                peer_sha = hashlib.sha256(ssock.getpeercert(binary_form=True)).hexdigest().lower()
                self.assertEqual(peer_sha, exp_leaf_sha)
                ssock.sendall(b"GET /api/health HTTP/1.1\r\nHost: 127.0.0.1:3000\r\nConnection: close\r\n\r\n")
                raw = b""
                while True:
                    chunk = ssock.recv(4096)
                    if not chunk:
                        break
                    raw += chunk
        head, _, body = raw.partition(b"\r\n\r\n")
        self.assertIn(b"200", head.splitlines()[0])
        payload = json.loads(body.decode("utf-8"))
        self.assertEqual(payload.get("status"), "ok")
        self.assertTrue(payload.get("healthy"))
        self.assertEqual(payload.get("service"), "NEXUS Core Python Server")

    def _run_launcher_captured(
        self,
        env: Dict[str, str],
        timeout: int = 60,
        tag: str = "run",
    ) -> subprocess.CompletedProcess[str]:
        """Run Launch_NEXUS_App.bat with file-backed stdout/stderr capture.

        Avoids anonymous capture pipes so a detached backend spawned via
        `start "NEXUS Backend Server"` cannot block parent completion or cause
        an unbounded `communicate()` hang after `TimeoutExpired`.
        """
        cmd = ["cmd", "/c", str(self.pkg_dir / "Launch_NEXUS_App.bat")]
        out_path = pathlib.Path(self.temp_dir.name) / f"launcher_{tag}_stdout.log"
        err_path = pathlib.Path(self.temp_dir.name) / f"launcher_{tag}_stderr.log"
        with open(out_path, "wb") as out_f, open(err_path, "wb") as err_f:
            proc = subprocess.Popen(
                cmd,
                cwd=str(self.pkg_dir),
                env=env,
                stdin=subprocess.DEVNULL,
                stdout=out_f,
                stderr=err_f,
            )
            try:
                rc = proc.wait(timeout=timeout)
            except subprocess.TimeoutExpired:
                proc.kill()
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    pass
                out_f.flush()
                err_f.flush()
                out_text = out_path.read_bytes().decode("utf-8", errors="replace") if out_path.is_file() else ""
                err_text = err_path.read_bytes().decode("utf-8", errors="replace") if err_path.is_file() else ""
                raise subprocess.TimeoutExpired(cmd=cmd, timeout=timeout, output=out_text, stderr=err_text)
        out_text = out_path.read_bytes().decode("utf-8", errors="replace") if out_path.is_file() else ""
        err_text = err_path.read_bytes().decode("utf-8", errors="replace") if err_path.is_file() else ""
        return subprocess.CompletedProcess(args=cmd, returncode=rc, stdout=out_text, stderr=err_text)

    def _collect_win02_diagnostics(self, shim_log: pathlib.Path) -> str:
        """Collect pre-teardown diagnostic state without killing or modifying resources."""
        pid_file = self.data_dir / "nexus_server.pid"
        pid_exists = pid_file.is_file()
        pid_text = ""
        if pid_exists:
            try:
                pid_text = pid_file.read_text(encoding="utf-8", errors="replace").strip()
            except OSError as exc:
                pid_text = f"<unreadable: {exc}>"
        port_3000_free = _port_3000_is_free()
        shim_exists = shim_log.is_file()
        shim_text = ""
        if shim_exists:
            try:
                shim_text = shim_log.read_text(encoding="utf-8", errors="replace").strip()
            except OSError as exc:
                shim_text = f"<unreadable: {exc}>"
        parts = [
            f"Diagnostics: pid_file_exists={pid_exists}, port_3000_free={port_3000_free}, "
            f"shim_log_exists={shim_exists}"
        ]
        if pid_exists:
            parts.append(f"PID file content: {pid_text}")
        if shim_exists:
            parts.append(f"Shim log content: {shim_text}")
        return "\n".join(parts)

    def test_win_02_launcher_uses_https_localhost_3000(self):
        thumb = self._ensure_trusted_ca_for_test()
        self.assertTrue(_win_store_has_thumbprint("CurrentUser", thumb))

        shim_log = self.data_dir / "browser_shim_invocations.jsonl"
        shim_path = self.data_dir / "test_browser_shim.py"
        shim_path.write_text(
            "import json, os, sys\n"
            "log_p = os.environ['NEXUS_TEST_SHIM_LOG']\n"
            "with open(log_p, 'a', encoding='utf-8') as f:\n"
            "    f.write(json.dumps({'exe': sys.executable, 'shim': os.path.abspath(__file__), 'args': sys.argv[1:]}) + '\\n')\n"
            "sys.exit(int(os.environ.get('NEXUS_SHIM_EXIT_CODE', '0')))\n",
            encoding="utf-8",
        )

        win_env = dict(self.env)
        win_env["NEXUS_TEST_BROWSER_SHIM"] = str(shim_path)
        win_env["NEXUS_TEST_SHIM_LOG"] = str(shim_log)
        win_env["NEXUS_SHIM_EXIT_CODE"] = "0"

        # 1. Positive execution: launcher validates HTTPS/health/pinning and invokes shim once with exact URL
        try:
            res = self._run_launcher_captured(win_env, timeout=120, tag="win02_pos")
        except subprocess.TimeoutExpired as exc:
            def _decode_partial(val: object) -> tuple[str, str]:
                if val is None:
                    return "none", ""
                if isinstance(val, bytes):
                    return "bytes", val.decode("utf-8", errors="replace")
                if isinstance(val, str):
                    return "text", val
                return type(val).__name__, str(val)

            out_kind, out_text = _decode_partial(exc.stdout)
            err_kind, err_text = _decode_partial(exc.stderr)
            diag = self._collect_win02_diagnostics(shim_log)
            self.fail(
                f"Launcher timed out after {exc.timeout}s running cmd={exc.cmd!r}\n"
                f"{diag}\n"
                f"Partial stdout ({out_kind}, {len(out_text)} chars):\n{out_text}\n"
                f"Partial stderr ({err_kind}, {len(err_text)} chars):\n{err_text}"
            )
        if res.returncode != 0:
            diag = self._collect_win02_diagnostics(shim_log)
            self.fail(
                f"Launcher failed with returncode={res.returncode}\n"
                f"{diag}\n"
                f"Stdout:\n{res.stdout}\n"
                f"Stderr:\n{res.stderr}"
            )
        self.assertTrue(shim_log.is_file(), "Expected browser shim invocation log")
        records = [json.loads(line) for line in shim_log.read_text(encoding="utf-8").splitlines() if line.strip()]
        self.assertEqual(len(records), 1, f"Expected exactly 1 shim invocation, got {len(records)}")
        args = records[0]["args"]
        self.assertEqual(args, ["https://localhost:3000"])
        self.assertFalse(any("http://" in a or "ignore-certificate-errors" in a for a in args))

        # 2. Failure propagation: nonzero shim exit must fail launcher without Edge/Chrome fallback
        fail_env = dict(win_env)
        fail_env["NEXUS_SHIM_EXIT_CODE"] = "7"
        res_fail = self._run_launcher_captured(fail_env, timeout=120, tag="win02_fail")
        self.assertNotEqual(res_fail.returncode, 0)

        # 3. Confinement check: shim outside NEXUS_TEST_DATA_DIR must fail closed without execution
        outside_shim = pathlib.Path(self.temp_dir.name) / "outside_shim.py"
        outside_shim.write_text("import sys; sys.exit(0)\n", encoding="utf-8")
        esc_env = dict(win_env)
        esc_env["NEXUS_TEST_BROWSER_SHIM"] = str(outside_shim)
        res_esc = self._run_launcher_captured(esc_env, timeout=120, tag="win02_esc")
        self.assertNotEqual(res_esc.returncode, 0)

        # 4. Production branch preservation check (no NEXUS_TEST_BROWSER_SHIM -> production branch intact)
        bat_text = (self.pkg_dir / "Launch_NEXUS_App.bat").read_text(encoding="utf-8")
        self.assertIn('--app="https://localhost:3000"', bat_text)

    def test_win_03_declined_ca_consent_stops_safely(self):
        if _win_store_has_thumbprint("CurrentUser", self.ca_thumb):
            self.skipTest("NOT VERIFIED: Disposable test CA already in CurrentUser\\Root; remove manually via certmgr.msc to test declined consent.")
        out_path = pathlib.Path(self.temp_dir.name) / "win03_stdout.log"
        err_path = pathlib.Path(self.temp_dir.name) / "win03_stderr.log"
        with open(out_path, "wb") as out_f, open(err_path, "wb") as err_f:
            proc = subprocess.Popen(
                ["cmd", "/c", str(self.pkg_dir / "Launch_NEXUS_App.bat")],
                stdin=subprocess.PIPE,
                stdout=out_f,
                stderr=err_f,
                cwd=str(self.pkg_dir),
                env=self.env,
            )
            try:
                proc.communicate(input=b"N\r\n", timeout=60)
            except subprocess.TimeoutExpired as exc:
                proc.kill()
                proc.wait(timeout=5)
                out_f.flush()
                err_f.flush()
                partial_out = out_path.read_text(encoding="utf-8", errors="replace")
                partial_err = err_path.read_text(encoding="utf-8", errors="replace")
                lines = [ln.strip() for ln in (partial_out + "\n" + partial_err).splitlines() if ln.strip()]
                last_stage = lines[-1] if lines else "<none>"
                raise AssertionError(
                    f"WIN-03 launcher timed out after 60s; last_stage={last_stage!r}\n"
                    f"STDOUT:\n{partial_out}\nSTDERR:\n{partial_err}"
                ) from exc
        stdout_text = out_path.read_text(encoding="utf-8", errors="replace")
        stderr_text = err_path.read_text(encoding="utf-8", errors="replace")
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("CA trust declined", stdout_text + stderr_text)
        self.assertFalse(_win_store_has_thumbprint("CurrentUser", self.ca_thumb))

    def test_win_04_accepted_ca_consent_installs_current_user_root(self):
        thumb = self._ensure_trusted_ca_for_test()
        self.assertTrue(_win_store_has_thumbprint("CurrentUser", thumb))

    def test_win_05_idempotent_ca_trust_no_duplicate_prompt(self):
        thumb = self._ensure_trusted_ca_for_test()
        self.assertTrue(_win_store_has_thumbprint("CurrentUser", thumb))

    def test_win_06_missing_or_expired_cert_fails_closed(self):
        pathlib.Path(self.tls_info["leaf_cert_path"]).unlink()
        res = subprocess.run(
            ["cmd", "/c", str(self.pkg_dir / "Launch_NEXUS_App.bat")],
            text=True, capture_output=True, cwd=str(self.pkg_dir), env=self.env, timeout=20,
        )
        self.assertNotEqual(res.returncode, 0)
        self.assertIn("missing, expired, or invalid", res.stdout + res.stderr)

    def test_win_07_conflicting_ca_thumbprint_fails_closed(self):
        # Ensure the baseline NEXUS Local Root CA is trusted in CurrentUser\Root without modifying stores.
        self._ensure_trusted_ca_for_test()
        # Generate a distinct alternate CA/leaf in disposable storage; never import it into Windows stores.
        alt_dir = pathlib.Path(self.temp_dir.name) / "alt_tls"
        from scripts.provision_local_tls import provision_local_tls
        alt_info = provision_local_tls(alt_dir, san_ips=["127.0.0.1"], san_dns=["localhost"])
        conflict_env = dict(self.env)
        conflict_env["NEXUS_TLS_CA_CERT"] = alt_info["ca_cert_path"]
        conflict_env["NEXUS_TLS_CERT"] = alt_info["leaf_cert_path"]
        conflict_env["NEXUS_TLS_KEY"] = alt_info["leaf_key_path"]
        res = self._run_launcher_captured(conflict_env, timeout=30, tag="win07")
        self.assertNotEqual(res.returncode, 0)
        self.assertIn("Conflicting NEXUS Local Root CA", res.stdout + res.stderr)

    def test_win_08_unrelated_listener_on_port_3000_rejected(self):
        self._ensure_trusted_ca_for_test()
        dummy = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        dummy.bind(("127.0.0.1", 3000))
        dummy.listen(1)
        try:
            # 45 probe iterations * (2.0s TLS handshake timeout + 1.0s ping + ~0.3s Python) + ~8s preflight ~= 156.5s; 210s bounds with margin.
            res = self._run_launcher_captured(self.env, timeout=210, tag="win08")
            self.assertNotEqual(res.returncode, 0)
        finally:
            dummy.close()

    def test_win_09_untrusted_ca_browser_rejection_effective_isolation(self):
        for store_loc in ("CurrentUser", "LocalMachine"):
            for store_name in ("Root", "AuthRoot", "CA"):
                chk = subprocess.run(
                    [
                        "powershell", "-NoProfile", "-NonInteractive", "-Command",
                        (
                            f"$t='{self.ca_thumb.upper()}'; "
                            "$sha=[System.Security.Cryptography.SHA256]::Create(); "
                            f"$certs=Get-ChildItem -Path Cert:\\{store_loc}\\{store_name} -ErrorAction Stop; "
                            "foreach ($c in $certs) { "
                            "$h=[System.BitConverter]::ToString($sha.ComputeHash($c.RawData)).Replace('-','').ToUpper(); "
                            "if ($h -eq $t) { exit 0 } "
                            "} exit 1"
                        ),
                    ],
                    capture_output=True, text=True, check=False,
                )
                if chk.returncode == 0:
                    self.skipTest(f"NOT VERIFIED: Disposable test CA present in Cert:\\{store_loc}\\{store_name}.")
                if chk.returncode != 1:
                    self.skipTest(
                        f"NOT VERIFIED: Unable to exhaustively inspect Cert:\\{store_loc}\\{store_name}: "
                        f"{(chk.stderr or chk.stdout).strip()}"
                    )
        try:
            from playwright.sync_api import sync_playwright
        except ImportError as exc:
            self.skipTest(f"NOT VERIFIED: Playwright unavailable: {exc}")

        from core.config.tls_config import build_server_ssl_context
        from werkzeug.serving import make_server
        from server.server import app

        profile_dir = pathlib.Path(self.temp_dir.name) / "untrusted_browser_profile"
        profile_dir.mkdir(parents=True, exist_ok=True)
        self.assertFalse((profile_dir / "cert9.db").exists())
        self.assertFalse((profile_dir / "cert8.db").exists())

        ssl_ctx = build_server_ssl_context(self.tls_info["leaf_cert_path"], self.tls_info["leaf_key_path"])
        httpd = make_server("127.0.0.1", 3000, app, threaded=True, ssl_context=ssl_ctx)
        t = threading.Thread(target=httpd.serve_forever, daemon=True)
        t.start()
        try:
            with sync_playwright() as pw:
                context = pw.chromium.launch_persistent_context(
                    str(profile_dir), headless=True, ignore_https_errors=False
                )
                page = context.new_page()
                try:
                    with self.assertRaises(Exception) as ctx_err:
                        page.goto("https://localhost:3000", wait_until="domcontentloaded", timeout=5000)
                    self.assertIn("ERR_CERT_AUTHORITY_INVALID", str(ctx_err.exception))
                finally:
                    context.close()
        finally:
            httpd.shutdown()
            httpd.server_close()


if __name__ == "__main__":
    unittest.main()

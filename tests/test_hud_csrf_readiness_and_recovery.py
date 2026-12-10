import json
import os
import re
import subprocess
import tempfile
import unittest
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
HUD_PATH = PROJECT_ROOT / "ultron_hud.html"


def _extract_inline_scripts(html_text: str) -> list[str]:
    """Extract inline <script>...</script> bodies (without src=) from ultron_hud.html."""
    pattern = re.compile(r"<script(?![^>]*\bsrc=)[^>]*>(.*?)</script>", re.DOTALL | re.IGNORECASE)
    return pattern.findall(html_text)


def _extract_csrf_section(script_text: str) -> str:
    """Extract the CHAT-CSRF-01 auth/CSRF interceptor + checkNexusAuth block from script 1."""
    start_marker = "// --- NEXUS SECURE AUTHENTICATION & CSRF INTERCEPTOR"
    end_marker = "// Real-time Date and Clock Display"
    start_idx = script_text.index(start_marker)
    end_idx = script_text.index(end_marker, start_idx)
    return script_text[start_idx:end_idx]


class TestHudCsrfReadinessAndRecovery(unittest.TestCase):
    """Focused CHAT-CSRF-01 regression tests against the real ultron_hud.html interceptor."""

    @classmethod
    def setUpClass(cls):
        cls.html_text = HUD_PATH.read_text(encoding="utf-8")
        cls.scripts = _extract_inline_scripts(cls.html_text)
        if len(cls.scripts) < 2:
            raise RuntimeError("Expected at least 2 inline <script> blocks in ultron_hud.html")
        cls.csrf_js = _extract_csrf_section(cls.scripts[0])

    def _run_node_scenario(self, scenario_js: str) -> dict:
        """Run a self-contained Node.js scenario against the extracted ultron_hud.html CSRF JS."""
        harness = f"""
const assert = require('assert');
const vm = require('vm');

function createHarness(mockFetchImpl) {{
    const toasts = [];
    const authModals = [];
    const sandbox = {{
        location: {{ origin: 'https://localhost:3000', pathname: '/', search: '' }},
        fetch: mockFetchImpl,
        _nexusAuthenticated: false,
        _nexusDevBypassActive: false,
        document: {{
            querySelector: () => null,
            getElementById: () => null,
        }},
        URLSearchParams,
        URL,
        Headers,
        Request,
        Response,
        ReadableStream,
        TextEncoder,
        console: {{ log: () => {{}}, warn: () => {{}}, error: () => {{}} }},
        showHUDToast: (title, msg) => toasts.push({{ title, msg }}),
        showNexusAuthModal: (isSetup) => authModals.push({{ action: 'show', isSetup }}),
        hideNexusAuthModal: () => authModals.push({{ action: 'hide' }}),
        setTimeout,
        clearTimeout,
        Date,
        AbortController,
    }};
    sandbox.window = sandbox;
    const windowObj = sandbox;
    vm.createContext(sandbox);
    vm.runInContext({json.dumps(self.csrf_js)}, sandbox);
    return {{ sandbox, windowObj, toasts, authModals }};
}}

(async () => {{
    {scenario_js}
    console.log(JSON.stringify({{ ok: true }}));
}})().catch(err => {{
    console.error(err && err.stack ? err.stack : String(err));
    process.exit(1);
}});
"""
        fd, tmp_path = tempfile.mkstemp(suffix=".js")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(harness)
            res = subprocess.run(
                ["node", tmp_path],
                capture_output=True,
                text=True,
                timeout=15,
            )
            if res.returncode != 0:
                self.fail(f"Node scenario failed (exit {res.returncode}):\nSTDOUT:\n{res.stdout}\nSTDERR:\n{res.stderr}")
            return json.loads(res.stdout.strip().splitlines()[-1])
        finally:
            if os.path.exists(tmp_path):
                os.remove(tmp_path)

    def test_00_inline_scripts_valid_js_and_no_empty_csrf_headers_in_chat_callers(self):
        """All inline <script> blocks pass node --check and chat callers do not inject empty X-CSRF-Token."""
        for idx, code in enumerate(self.scripts):
            fd, tmp_path = tempfile.mkstemp(suffix=".js")
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as f:
                    f.write(code)
                res = subprocess.run(["node", "--check", tmp_path], capture_output=True, text=True, timeout=15)
                self.assertEqual(res.returncode, 0, f"Script block {idx} failed syntax check: {res.stderr}")
            finally:
                if os.path.exists(tmp_path):
                    os.remove(tmp_path)

        # Ensure no premature empty-token fallback remains in ultron_hud.html
        self.assertNotIn("'X-CSRF-Token': nexusCsrfToken || ''", self.html_text)
        self.assertNotIn("'X-CSRF-Token': (typeof nexusCsrfToken !== 'undefined' ? nexusCsrfToken : '') || ''", self.html_text)

    def test_01_initialization_race_waits_for_auth_init(self):
        """Protected POST waits for in-flight checkNexusAuth() before dispatching."""
        self._run_node_scenario("""
let resolveAuth;
const calls = [];
const mockFetch = async (url, opts = {}) => {
    calls.push({ url, method: opts.method || 'GET', headers: opts.headers });
    if (url === '/api/auth/status') {
        return await new Promise(r => { resolveAuth = r; });
    }
    return new Response(JSON.stringify({ reply: 'ok' }), { status: 200, headers: { 'Content-Type': 'application/json' } });
};
const { windowObj } = createHarness(mockFetch);
const authPromise = windowObj.checkNexusAuth();
const chatPromise = windowObj.fetch('/api/chat', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ message: 'hiii' })
});
// Wait a tick: /api/chat must NOT have been dispatched yet
await new Promise(r => setTimeout(r, 20));
assert.strictEqual(calls.length, 1);
assert.strictEqual(calls[0].url, '/api/auth/status');

resolveAuth(new Response(JSON.stringify({ authenticated: true, configured: true, csrf_token: 'tok-init-123' }), {
    status: 200, headers: { 'Content-Type': 'application/json' }
}));
await authPromise;
const chatRes = await chatPromise;
assert.strictEqual(chatRes.status, 200);
assert.strictEqual(calls.length, 2);
assert.strictEqual(calls[1].url, '/api/chat');
assert.strictEqual(calls[1].headers['X-CSRF-Token'], 'tok-init-123');
""")

    def test_02_empty_token_blocks_protected_mutation(self):
        """Empty or whitespace csrf_token from /api/auth/status never dispatches a protected mutation."""
        self._run_node_scenario("""
const calls = [];
const mockFetch = async (url, opts = {}) => {
    calls.push({ url, method: opts.method || 'GET' });
    if (url === '/api/auth/status') {
        return new Response(JSON.stringify({ authenticated: true, configured: true, csrf_token: '   ' }), {
            status: 200, headers: { 'Content-Type': 'application/json' }
        });
    }
    return new Response(JSON.stringify({ ok: true }), { status: 200 });
};
const { windowObj, authModals } = createHarness(mockFetch);
const res = await windowObj.fetch('/api/chat', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ message: 'hiii' })
});
assert.strictEqual(res.status, 401);
assert.strictEqual(calls.filter(c => c.url === '/api/chat').length, 0);
assert.ok(authModals.some(m => m.action === 'show'));
""")

    def test_03_valid_token_attached_correctly(self):
        """Current valid token is attached to mutating requests and omitted from GET requests."""
        self._run_node_scenario("""
const calls = [];
const mockFetch = async (url, opts = {}) => {
    calls.push({ url, method: opts.method || 'GET', headers: opts.headers || {} });
    if (url === '/api/auth/status') {
        return new Response(JSON.stringify({ authenticated: true, configured: true, csrf_token: 'tok-valid-abc' }), {
            status: 200, headers: { 'Content-Type': 'application/json' }
        });
    }
    return new Response(JSON.stringify({ ok: true }), { status: 200 });
};
const { windowObj } = createHarness(mockFetch);
await windowObj.checkNexusAuth();
const getRes = await windowObj.fetch('/api/chat/history');
assert.strictEqual(getRes.status, 200);
assert.strictEqual(calls[1].headers['X-CSRF-Token'], undefined);

const postRes = await windowObj.fetch('/api/chat', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ message: 'hello' })
});
assert.strictEqual(postRes.status, 200);
assert.strictEqual(calls[2].headers['X-CSRF-Token'], 'tok-valid-abc');
""")

    def test_04_concurrent_initialization_shares_single_refresh(self):
        """Concurrent mutating requests when token is unset share one /api/auth/status refresh."""
        self._run_node_scenario("""
let authCalls = 0;
let chatCalls = 0;
const mockFetch = async (url, opts = {}) => {
    if (url === '/api/auth/status') {
        authCalls++;
        await new Promise(r => setTimeout(r, 25));
        return new Response(JSON.stringify({ authenticated: true, configured: true, csrf_token: 'tok-shared-999' }), {
            status: 200, headers: { 'Content-Type': 'application/json' }
        });
    }
    chatCalls++;
    return new Response(JSON.stringify({ tokenSeen: opts.headers['X-CSRF-Token'] }), {
        status: 200, headers: { 'Content-Type': 'application/json' }
    });
};
const { windowObj } = createHarness(mockFetch);
const [r1, r2, r3] = await Promise.all([
    windowObj.fetch('/api/chat', { method: 'POST', body: '{}' }),
    windowObj.fetch('/api/chat/cancel', { method: 'POST', body: '{}' }),
    windowObj.fetch('/api/tasks/1', { method: 'DELETE' }),
]);
assert.strictEqual(authCalls, 1);
assert.strictEqual(chatCalls, 3);
assert.strictEqual((await r1.json()).tokenSeen, 'tok-shared-999');
assert.strictEqual((await r2.json()).tokenSeen, 'tok-shared-999');
assert.strictEqual((await r3.json()).tokenSeen, 'tok-shared-999');
""")

    def test_05_and_06_stale_token_403_refreshes_and_retries_once(self):
        """CSRF-specific 403 refreshes token via /api/auth/status and retries original request once."""
        self._run_node_scenario("""
let authCount = 0;
const chatAttempts = [];
const mockFetch = async (url, opts = {}) => {
    if (url === '/api/auth/status') {
        authCount++;
        const tok = authCount === 1 ? 'tok-stale' : 'tok-fresh';
        return new Response(JSON.stringify({ authenticated: true, configured: true, csrf_token: tok }), {
            status: 200, headers: { 'Content-Type': 'application/json' }
        });
    }
    chatAttempts.push(opts.headers['X-CSRF-Token']);
    if (opts.headers['X-CSRF-Token'] === 'tok-stale') {
        return new Response(JSON.stringify({
            success: false,
            error: 'Forbidden: CSRF verification failed. Missing or invalid X-CSRF-Token header.',
            code: 403
        }), { status: 403, headers: { 'Content-Type': 'application/json' } });
    }
    return new Response(JSON.stringify({ reply: 'recovered!' }), {
        status: 200, headers: { 'Content-Type': 'application/json' }
    });
};
const { windowObj } = createHarness(mockFetch);
await windowObj.checkNexusAuth();
const res = await windowObj.fetch('/api/chat', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ message: 'hiii' })
});
assert.strictEqual(res.status, 200);
const data = await res.json();
assert.strictEqual(data.reply, 'recovered!');
assert.deepStrictEqual(chatAttempts, ['tok-stale', 'tok-fresh']);
assert.strictEqual(authCount, 2);
""")

    def test_07_retry_limit_stops_after_second_csrf_403(self):
        """A second CSRF 403 is returned immediately without another refresh or retry."""
        self._run_node_scenario("""
let authCount = 0;
let chatCount = 0;
const mockFetch = async (url, opts = {}) => {
    if (url === '/api/auth/status') {
        authCount++;
        return new Response(JSON.stringify({ authenticated: true, configured: true, csrf_token: 'tok-' + authCount }), {
            status: 200, headers: { 'Content-Type': 'application/json' }
        });
    }
    chatCount++;
    return new Response(JSON.stringify({
        success: false,
        error: 'Forbidden: CSRF verification failed. Missing or invalid X-CSRF-Token header.',
        code: 403
    }), { status: 403, headers: { 'Content-Type': 'application/json' } });
};
const { windowObj } = createHarness(mockFetch);
await windowObj.checkNexusAuth();
const res = await windowObj.fetch('/api/chat', { method: 'POST', body: '{}' });
assert.strictEqual(res.status, 403);
const data = await res.json();
assert.ok(/CSRF verification failed/.test(data.error));
assert.strictEqual(chatCount, 2);
assert.strictEqual(authCount, 2);
""")

    def test_08_unrelated_403_does_not_trigger_csrf_recovery(self):
        """Ordinary permission/admin 403 does not trigger CSRF refresh or retry."""
        self._run_node_scenario("""
let authCount = 0;
let postCount = 0;
const mockFetch = async (url, opts = {}) => {
    if (url === '/api/auth/status') {
        authCount++;
        return new Response(JSON.stringify({ authenticated: true, configured: true, csrf_token: 'tok-user' }), {
            status: 200, headers: { 'Content-Type': 'application/json' }
        });
    }
    postCount++;
    return new Response(JSON.stringify({
        success: false,
        error: 'Forbidden: Administrative privileges required.',
        code: 403
    }), { status: 403, headers: { 'Content-Type': 'application/json' } });
};
const { windowObj } = createHarness(mockFetch);
await windowObj.checkNexusAuth();
const res = await windowObj.fetch('/api/shield/mode', { method: 'POST', body: '{}' });
assert.strictEqual(res.status, 403);
const data = await res.json();
assert.strictEqual(data.error, 'Forbidden: Administrative privileges required.');
assert.strictEqual(postCount, 1);
assert.strictEqual(authCount, 1);
""")

    def test_09_failed_refresh_does_not_dispatch_protected_request(self):
        """Failed token refresh does not dispatch a protected request with an invalid token."""
        self._run_node_scenario("""
let chatCount = 0;
const mockFetch = async (url, opts = {}) => {
    if (url === '/api/auth/status') {
        return new Response(JSON.stringify({ authenticated: false, configured: true, csrf_token: null }), {
            status: 200, headers: { 'Content-Type': 'application/json' }
        });
    }
    chatCount++;
    return new Response('{}', { status: 200 });
};
const { windowObj, authModals } = createHarness(mockFetch);
const res = await windowObj.fetch('/api/chat', { method: 'POST', body: '{"message":"hiii"}' });
assert.strictEqual(res.status, 401);
assert.strictEqual(chatCount, 0);
assert.ok(authModals.some(m => m.action === 'show'));
""")

    def test_10_bootstrap_endpoints_retain_existing_behavior(self):
        """Login/setup/status requests bypass CSRF readiness gating and do not trigger 403 retry."""
        self._run_node_scenario("""
const calls = [];
const mockFetch = async (url, opts = {}) => {
    calls.push({ url, method: opts.method || 'GET', headers: opts.headers || {} });
    if (url === '/api/auth/login') {
        return new Response(JSON.stringify({ success: false, error: 'Invalid credentials' }), { status: 403 });
    }
    return new Response(JSON.stringify({ authenticated: false, configured: false }), { status: 200 });
};
const { windowObj } = createHarness(mockFetch);
const loginRes = await windowObj.fetch('/api/auth/login', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ username: 'u', password: 'p' })
});
assert.strictEqual(loginRes.status, 403);
assert.strictEqual(calls.length, 1);
assert.strictEqual(calls[0].url, '/api/auth/login');
assert.strictEqual(calls[0].headers['X-CSRF-Token'], undefined);
""")

    def test_11_and_12_request_and_response_preservation_on_retry_and_failure(self):
        """Headers (including Headers instance), body, credentials, signal, and readable response survive retry."""
        self._run_node_scenario("""
let authCount = 0;
const seen = [];
const ac = new AbortController();
const mockFetch = async (url, opts = {}) => {
    if (url === '/api/auth/status') {
        authCount++;
        return new Response(JSON.stringify({ authenticated: true, configured: true, csrf_token: authCount === 1 ? 't1' : 't2' }), {
            status: 200, headers: { 'Content-Type': 'application/json' }
        });
    }
    const hdr = opts.headers instanceof Headers ? opts.headers.get('X-Custom') : opts.headers['X-Custom'];
    const csrf = opts.headers instanceof Headers ? opts.headers.get('X-CSRF-Token') : opts.headers['X-CSRF-Token'];
    seen.push({ hdr, csrf, body: opts.body, credentials: opts.credentials, hasSignal: opts.signal === ac.signal });
    if (csrf === 't1') {
        return new Response(JSON.stringify({ error: 'Forbidden: CSRF verification failed. Missing or invalid X-CSRF-Token header.' }), {
            status: 403, headers: { 'Content-Type': 'application/json' }
        });
    }
    return new Response(JSON.stringify({ ok: true, echoed: opts.body }), {
        status: 200, headers: { 'Content-Type': 'application/json' }
    });
};
const { windowObj } = createHarness(mockFetch);
await windowObj.checkNexusAuth();
const h = new Headers({ 'Content-Type': 'application/json', 'X-Custom': 'preserved-val' });
const res = await windowObj.fetch('/api/chat', {
    method: 'POST',
    headers: h,
    body: '{"message":"hiii"}',
    credentials: 'same-origin',
    signal: ac.signal
});
assert.strictEqual(res.status, 200);
const jsonBody = await res.json();
assert.strictEqual(jsonBody.ok, true);
assert.strictEqual(jsonBody.echoed, '{"message":"hiii"}');
assert.strictEqual(seen.length, 2);
assert.strictEqual(seen[1].hdr, 'preserved-val');
assert.strictEqual(seen[1].csrf, 't2');
assert.strictEqual(seen[1].body, '{"message":"hiii"}');
assert.strictEqual(seen[1].credentials, 'same-origin');
assert.strictEqual(seen[1].hasSignal, true);
""")

    def test_13_forced_refresh_supersedes_inflight_ordinary_refresh(self):
        """Test A: Forced refresh waits for in-flight ordinary refresh, performs a fresh /api/auth/status, and concurrent forced callers share it."""
        self._run_node_scenario("""
let resolveOrdinary;
let authCalls = 0;
let chatCalls = 0;
const mockFetch = async (url, opts = {}) => {
    if (url === '/api/auth/status') {
        authCalls++;
        if (authCalls === 1) {
            return await new Promise(r => { resolveOrdinary = r; });
        }
        await new Promise(r => setTimeout(r, 15));
        return new Response(JSON.stringify({ authenticated: true, configured: true, csrf_token: 'tok-forced-fresh' }), {
            status: 200, headers: { 'Content-Type': 'application/json' }
        });
    }
    chatCalls++;
    const tok = opts.headers['X-CSRF-Token'];
    if (tok === 'tok-ordinary-stale') {
        return new Response(JSON.stringify({
            success: false,
            error: 'Forbidden: CSRF verification failed. Missing or invalid X-CSRF-Token header.',
            code: 403
        }), { status: 403, headers: { 'Content-Type': 'application/json' } });
    }
    return new Response(JSON.stringify({ ok: true, tokenUsed: tok }), {
        status: 200, headers: { 'Content-Type': 'application/json' }
    });
};
const { windowObj } = createHarness(mockFetch);
// 1. Start ordinary refresh (remains pending)
const ordinaryPromise = windowObj.ensureNexusCsrfToken(false);
await new Promise(r => setTimeout(r, 15));
assert.strictEqual(authCalls, 1);

// 2. Concurrent forced recovery callers arrive while ordinary refresh is still pending
const forced1 = windowObj.ensureNexusCsrfToken(true);
const forced2 = windowObj.ensureNexusCsrfToken(true);

// 3. Ordinary refresh resolves with stale token
resolveOrdinary(new Response(JSON.stringify({ authenticated: true, configured: true, csrf_token: 'tok-ordinary-stale' }), {
    status: 200, headers: { 'Content-Type': 'application/json' }
}));

const [ordTok, fTok1, fTok2] = await Promise.all([ordinaryPromise, forced1, forced2]);
assert.strictEqual(ordTok, 'tok-ordinary-stale');
assert.strictEqual(fTok1, 'tok-forced-fresh');
assert.strictEqual(fTok2, 'tok-forced-fresh');
// Exactly 1 ordinary + 1 shared forced refresh = 2 /api/auth/status calls
assert.strictEqual(authCalls, 2);

// 4. Subsequent protected POST uses the newly refreshed token directly
const chatRes = await windowObj.fetch('/api/chat', { method: 'POST', body: '{"message":"hiii"}' });
assert.strictEqual(chatRes.status, 200);
assert.strictEqual((await chatRes.json()).tokenUsed, 'tok-forced-fresh');
assert.strictEqual(chatCalls, 1);
""")

    def test_14_request_object_cloning_and_replay(self):
        """Test B: Actual Request object with replayable body preserves method, URL, headers, body, credentials, and retries once."""
        self._run_node_scenario("""
let authCount = 0;
const attempts = [];
const mockFetch = async (input, opts = {}) => {
    if (input === '/api/auth/status') {
        authCount++;
        return new Response(JSON.stringify({
            authenticated: true,
            configured: true,
            csrf_token: authCount === 1 ? 'req-stale' : 'req-fresh'
        }), { status: 200, headers: { 'Content-Type': 'application/json' } });
    }
    assert.ok(input instanceof Request, 'Expected Request object passed to originalFetch');
    const bodyText = await input.clone().text();
    const customHdr = opts.headers instanceof Headers ? opts.headers.get('X-Custom') : opts.headers['X-Custom'];
    const csrfHdr = opts.headers instanceof Headers ? opts.headers.get('X-CSRF-Token') : opts.headers['X-CSRF-Token'];
    attempts.push({
        url: input.url,
        method: input.method,
        bodyText,
        customHdr,
        csrfHdr,
        credentials: opts.credentials || input.credentials
    });
    if (csrfHdr === 'req-stale') {
        return new Response(JSON.stringify({
            success: false,
            error: 'Forbidden: CSRF verification failed. Missing or invalid X-CSRF-Token header.',
            code: 403
        }), { status: 403, headers: { 'Content-Type': 'application/json' } });
    }
    return new Response(JSON.stringify({ ok: true, echoed: bodyText }), {
        status: 200, headers: { 'Content-Type': 'application/json' }
    });
};
const { windowObj } = createHarness(mockFetch);
await windowObj.checkNexusAuth();
const req = new Request('https://localhost:3000/api/chat', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', 'X-Custom': 'req-obj-val' },
    body: JSON.stringify({ message: 'hiii' }),
    credentials: 'same-origin'
});
const res = await windowObj.fetch(req);
assert.strictEqual(res.status, 200);
assert.strictEqual(req.bodyUsed, false);
const data = await res.json();
assert.strictEqual(data.ok, true);
assert.strictEqual(data.echoed, '{"message":"hiii"}');
assert.strictEqual(attempts.length, 2);
assert.strictEqual(attempts[0].csrfHdr, 'req-stale');
assert.strictEqual(attempts[1].csrfHdr, 'req-fresh');
assert.strictEqual(attempts[1].url, 'https://localhost:3000/api/chat');
assert.strictEqual(attempts[1].method, 'POST');
assert.strictEqual(attempts[1].bodyText, '{"message":"hiii"}');
assert.strictEqual(attempts[1].customHdr, 'req-obj-val');
assert.strictEqual(attempts[1].credentials, 'same-origin');
assert.strictEqual(authCount, 2);
""")

    def test_15_readable_stream_non_replay_protection(self):
        """Test C: Non-replayable ReadableStream body is never retried unsafely on CSRF 403 and response remains readable."""
        self._run_node_scenario("""
let authCount = 0;
let chatCount = 0;
const mockFetch = async (url, opts = {}) => {
    if (url === '/api/auth/status') {
        authCount++;
        return new Response(JSON.stringify({ authenticated: true, configured: true, csrf_token: 'stream-tok' }), {
            status: 200, headers: { 'Content-Type': 'application/json' }
        });
    }
    chatCount++;
    return new Response(JSON.stringify({
        success: false,
        error: 'Forbidden: CSRF verification failed. Missing or invalid X-CSRF-Token header.',
        code: 403
    }), { status: 403, headers: { 'Content-Type': 'application/json' } });
};
const { windowObj } = createHarness(mockFetch);
await windowObj.checkNexusAuth();
const streamBody = new ReadableStream({
    start(controller) {
        controller.enqueue(new TextEncoder().encode('{"message":"hiii"}'));
        controller.close();
    }
});
const res = await windowObj.fetch('/api/chat', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: streamBody,
    duplex: 'half'
});
assert.strictEqual(res.status, 403);
const data = await res.json();
assert.ok(/CSRF verification failed/.test(data.error));
assert.strictEqual(chatCount, 1);
assert.strictEqual(authCount, 1);
""")


if __name__ == "__main__":
    unittest.main()

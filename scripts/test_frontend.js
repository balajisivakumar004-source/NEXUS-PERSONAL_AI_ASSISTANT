/**
 * scripts/test_frontend.js
 * NEXUS Automated Frontend Test Runner.
 * Executes structural and security integration tests on HUD and companion assets.
 */

const fs = require('fs');
const path = require('path');
const assert = require('assert');

const PROJECT_ROOT = path.resolve(__dirname, '..');

function runTests() {
  console.log('='.repeat(68));
  console.log(' NEXUS AUTOMATED FRONTEND TEST SUITE');
  console.log('='.repeat(68));

  let passed = 0;
  let failed = 0;

  function test(name, fn) {
    try {
      fn();
      console.log(`[PASS] ${name}`);
      passed++;
    } catch (err) {
      console.error(`[FAIL] ${name}: ${err.message}`);
      failed++;
    }
  }

  const hudPath = path.join(PROJECT_ROOT, 'ultron_hud.html');
  const hudContent = fs.readFileSync(hudPath, 'utf8');

  // Test 1: Title and Branding
  test('HUD contains correct title and NEXUS branding', () => {
    assert(hudContent.includes('NEXUS'), 'Title must contain NEXUS');
    assert(hudContent.includes('<!DOCTYPE html>'), 'Valid HTML5 doctype required');
  });

  // Test 2: Input and Controls
  test('Chat inputs and control buttons present', () => {
    assert(hudContent.includes('id="chat-tab-input"') || hudContent.includes('id="home-input"'), 'Chat input missing');
    assert(hudContent.includes('id="chat-tab-send-btn"') || hudContent.includes('id="home-send-btn"'), 'Send button missing');
  });

  // Test 3: Stop/Cancel Handling
  test('Stop/Cancel request handler is wired in HUD JavaScript', () => {
    assert(hudContent.includes('stopCurrentRequest') || hudContent.includes('abortController') || hudContent.includes('AbortController'),
      'Stop/Cancel functionality must be wired in frontend');
  });

  // Test 4: CSRF Header Inclusion
  test('Chat API request handles CSRF protection', () => {
    assert(hudContent.includes('X-CSRF-Token') || hudContent.includes('csrf') || hudContent.includes('csrfToken'),
      'Frontend must handle or pass CSRF tokens for authenticated API calls');
  });

  // Test 5: Authentication Overlay
  test('Authentication login overlay is present', () => {
    assert(hudContent.includes('id="nexus-auth-overlay"'), 'Auth overlay element missing');
    assert(hudContent.includes('/api/auth/login'), 'Auth login endpoint missing');
  });

  // Test 6: Shield Telemetry Display
  test('Shield telemetry visual indicators exist', () => {
    assert(hudContent.includes('shield-header-score') || hudContent.includes('shield-posture-badge'), 'Shield status indicator missing');
  });

  // Test 7: Phone Companion HTML
  test('Phone companion HTML exists and is intact', () => {
    const compPath = path.join(PROJECT_ROOT, 'server', 'phone_companion.html');
    assert(fs.existsSync(compPath), 'server/phone_companion.html must exist');
    const compContent = fs.readFileSync(compPath, 'utf8');
    assert(compContent.length > 500, 'Companion HTML must not be empty');
  });

  console.log('\n' + '='.repeat(68));
  console.log(` FRONTEND TEST SUMMARY: ${passed} Passed | ${failed} Failed`);
  console.log('='.repeat(68));

  process.exit(failed === 0 ? 0 : 1);
}

runTests();

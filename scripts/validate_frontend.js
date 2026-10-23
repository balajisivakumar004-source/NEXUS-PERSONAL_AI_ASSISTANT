/**
 * scripts/validate_frontend.js
 * NEXUS Frontend Asset & HUD Architecture Validator.
 * Performs static validation of HTML/JS HUD assets without requiring external npm packages.
 */

const fs = require('fs');
const path = require('path');

const PROJECT_ROOT = path.resolve(__dirname, '..');

function validateFileExists(relPath) {
  const fullPath = path.join(PROJECT_ROOT, relPath);
  if (!fs.existsSync(fullPath)) {
    throw new Error(`Required frontend asset missing: ${relPath}`);
  }
  const stat = fs.statSync(fullPath);
  if (stat.size === 0) {
    throw new Error(`Frontend asset is empty: ${relPath}`);
  }
  return { path: relPath, size: stat.size };
}

function runValidation() {
  console.log('='.repeat(68));
  console.log(' NEXUS FRONTEND ASSET & HUD VALIDATION');
  console.log('='.repeat(68));

  const results = [];
  let errorCount = 0;

  // 1. Core HTML Entrypoints
  const corePages = ['ultron_hud.html', 'jarvis_ui.html', 'server/phone_companion.html'];
  for (const page of corePages) {
    try {
      const res = validateFileExists(page);
      console.log(`[PASS] Core view verified: ${page} (${res.size} bytes)`);
      results.push({ target: page, status: 'PASS' });
    } catch (err) {
      console.error(`[FAIL] ${err.message}`);
      results.push({ target: page, status: 'FAIL', error: err.message });
      errorCount++;
    }
  }

  // 2. HTML Structure & HUD Elements Validation in ultron_hud.html
  const hudPath = path.join(PROJECT_ROOT, 'ultron_hud.html');
  const hudContent = fs.readFileSync(hudPath, 'utf8');

  const requiredElements = [
    'chat-messages',
    'chat-tab-input',
    'chat-tab-send-btn',
    'home-input',
    'home-send-btn',
    'nexus-auth-overlay',
    'nexus-auth-form',
    'nexus-auth-user',
    'nexus-auth-pass',
    'nexus-auth-submit',
    'shield-header-score',
    'shield-posture-badge'
  ];

  console.log('\n[*] Validating critical HUD DOM anchors:');
  for (const elemId of requiredElements) {
    if (hudContent.includes(`id="${elemId}"`) || hudContent.includes(`id='${elemId}'`)) {
      console.log(`  [+] DOM element #${elemId} verified`);
    } else {
      console.error(`  [-] Missing critical DOM anchor: #${elemId}`);
      errorCount++;
    }
  }

  // 3. CDN Dependencies Verification
  console.log('\n[*] Verifying CDN dependencies:');
  const cdnPatterns = [
    { name: 'Three.js 3D Engine', pattern: 'three.min.js' },
    { name: 'GLTF Model Loader', pattern: 'GLTFLoader.js' },
    { name: 'OrbitControls', pattern: 'OrbitControls.js' },
    { name: 'FontAwesome Icons', pattern: 'font-awesome' }
  ];

  for (const cdn of cdnPatterns) {
    if (hudContent.includes(cdn.pattern)) {
      console.log(`  [+] CDN Resource verified: ${cdn.name}`);
    } else {
      console.warn(`  [!] Warning: Expected CDN pattern not detected: ${cdn.name}`);
    }
  }

  // 4. API Endpoints Referenced in Frontend
  console.log('\n[*] Verifying API route references in HUD:');
  const expectedEndpoints = [
    '/api/chat',
    '/api/auth/status',
    '/api/auth/login',
    '/api/shield/status'
  ];

  for (const ep of expectedEndpoints) {
    if (hudContent.includes(ep)) {
      console.log(`  [+] API Route wired: ${ep}`);
    } else {
      console.warn(`  [!] Warning: Expected endpoint reference missing: ${ep}`);
    }
  }

  console.log('\n' + '='.repeat(68));
  if (errorCount === 0) {
    console.log(' FRONTEND VALIDATION SUCCESS: All assets & DOM structures verified.');
    console.log('='.repeat(68));
    process.exit(0);
  } else {
    console.error(` FRONTEND VALIDATION FAILED: ${errorCount} error(s) detected.`);
    console.log('='.repeat(68));
    process.exit(1);
  }
}

runValidation();

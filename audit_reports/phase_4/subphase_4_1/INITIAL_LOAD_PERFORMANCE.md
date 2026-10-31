# NEXUS Phase 4.1 Report 03: Initial Load Performance & Network Timing

**Audit Team**: Independent Senior Engineering Audit Team  
**Scope**: Headless Chromium Playwright Benchmarks on HUD Document & Resource Load  
**Date**: October 31, 2026  
**Status**: EMPIRICALLY MEASURED & BENCHMARKED  

---

## 1. Executive Summary

HUD initial-load performance was evaluated using Playwright across 5 cold-start browser contexts (empty cache, fresh session) and 5 warm-start browser contexts (cached assets, page reload) connecting to the active NEXUS instance at `http://localhost:3000`.

### Key Findings
- **Cold Load Time**: Median **1,111.6 ms** wall-clock time (FCP median: **724.0 ms**). Spikes up to 4.15 seconds were observed when external CDNs exhibited high latency.
- **Warm Load Time**: Median **238.7 ms** wall-clock time (DOMContentLoaded median: **219.9 ms**).
- **Major Network Bottleneck**: Reliance on 5 external CDN scripts/stylesheets (Google Fonts, FontAwesome, Three.js, GLTFLoader, OrbitControls) that individually require over 3.1 seconds during initial connection on un-cached networks.
- **Image Bloat**: A single uncompressed PNG (`nexus-ai-core-final.png`) transfers **1.13 MB** on startup.

---

## 2. Empirical Performance Metrics Summary

Measurements collected across 10 distinct Playwright Chromium runs:

| Navigation Metric | Cold Load Median | Cold Load Mean | Cold Load Min / Max | Warm Load Median | Warm Load Mean | Unit |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| **DOMContentLoaded** | **734.3 ms** | 1,387.1 ms | 674.0 / 4,071.5 ms | **219.9 ms** | 256.2 ms | ms |
| **First Contentful Paint (FCP)**| **724.0 ms** | 1,300.8 ms | 664.0 / 3,700.0 ms | **< 150 ms** | < 180 ms | ms |
| **DOM Complete** | **1,084.5 ms**| 1,613.2 ms | 836.5 / 4,073.6 ms | **220.2 ms** | 256.8 ms | ms |
| **Load Event End** | **1,084.9 ms**| 1,613.7 ms | 837.1 / 4,074.4 ms | **220.7 ms** | 257.3 ms | ms |
| **Total Wall-Clock Time** | **1,111.6 ms**| 1,654.5 ms | 847.5 / 4,151.8 ms | **238.7 ms** | 283.2 ms | ms |
| **Total Asset Transfer** | **1.34 MB** | 1.34 MB | 1.33 / 1.34 MB | **1.16 MB** | 1.16 MB | MB |
| **Network Requests on Load** | **13** | 12.8 | 7 / 18 | **14** | 14.6 | reqs |

---

## 3. Resource-by-Resource Timing Breakdown (Cold Load Profile)

The detailed resource waterfall captured during cold initialization reveals the exact transfer and decoding costs:

| Resource Name / URL | Type | Transfer Size | Decoded Body Size | Measured Duration | Impact on FCP / Load |
| :--- | :---: | :---: | :---: | :---: | :--- |
| `Google Fonts (Orbitron, Outfit, etc.)`| CSS | 1.35 KB | 21.14 KB | **3,193.2 ms** | **BLOCKING**: Render-blocking external CSS sheet. |
| `Three.js Engine (r128/three.min.js)` | JS | 121.16 KB | 603.45 KB | **3,211.8 ms** | **HIGH**: Heavy script parse and compile (603 KB). |
| `FontAwesome (all.min.css)` | CSS | 19.05 KB | 102.03 KB | **3,130.7 ms** | **BLOCKING**: Render-blocking external stylesheet. |
| `GLTFLoader.js` | JS | 23.07 KB | 96.55 KB | **3,130.0 ms** | **MODERATE**: 3D model loader script. |
| `OrbitControls.js` | JS | 6.00 KB | 26.38 KB | **3,125.4 ms** | **LOW**: Camera interaction script. |
| `nexus-ai-core-final.png` | IMG | **1,129.39 KB**| **1,129.09 KB**| **60.4 ms** | **BANDWIDTH HOG**: 84% of total local payload! |
| `nexus_waving_hand.png` | IMG | 34.38 KB | 34.08 KB | **37.3 ms** | Normal branding asset. |
| `/api/auth/status` | XHR | 413 B | 113 B | **54.7 ms** | Fast JSON authentication check. |
| `/api/database/chat-history` | XHR | 402 B | 102 B | **129.2 ms** | Initial conversation restore fetch. |
| `/api/calendar/events` | XHR | 402 B | 102 B | **159.2 ms** | Calendar widget data fetch. |
| `/api/news` | XHR | 402 B | 102 B | **131.4 ms** | News aggregator initial populate. |
| `/api/phone/status?refresh=true` | XHR | 476 B | 176 B | **134.3 ms** | **WASTED**: Returns 403 Forbidden (phone disabled). |

---

## 4. Bottleneck Analysis & Root Causes

### 4.1 Render-Blocking CDN Round-Trips
The browser cannot compute First Contentful Paint until the Google Fonts stylesheet and FontAwesome CSS are retrieved and parsed. On workstations with intermittent internet access or DNS delays, FCP stretches from 724 ms to over 3.7 seconds.

### 4.2 Unoptimized Branding Graphics
`nexus-ai-core-final.png` is an uncompressed 32-bit PNG totaling **1.13 MB**. Converting this asset to modern WebP format with 85% lossy quality or optimized lossless compression will reduce its size to < 120 KB (an ~90% bandwidth reduction).

### 4.3 Startup Request Storm
Immediately following `DOMContentLoaded`, the HUD dispatches 5 simultaneous asynchronous `fetch` requests without waiting for user navigation. One of these requests (`/api/phone/status`) is guaranteed to fail with HTTP 403 Forbidden because Android Phone Control is permanently deferred.

---

## 5. Phase 4 Remediation Recommendations

1. **Vendor Asset Bundling (Phase 4.4)**: Download Three.js, GLTFLoader, OrbitControls, and FontAwesome locally into a `static/vendor/` folder, eliminating all external CDN dependencies and guaranteeing sub-200ms cold loads offline.
2. **WebP Graphic Transcoding (Phase 4.2)**: Convert `nexus-ai-core-final.png` to `nexus-ai-core-final.webp`, reducing transfer from 1.13 MB to < 120 KB.
3. **Prune Deferred Startup Polls (Phase 4.2)**: Remove the automatic `/api/phone/status` query on startup.

---

## 6. Sub-Phase Verdict

**INITIAL LOAD PERFORMANCE**: `PASS (WARM: 238ms) / AT RISK (COLD: 1,111ms DUE TO CDNs)`  
**OPTIMIZATION TARGET**: `SUB-300ms COLD LOAD VIA LOCAL BUNDLING`

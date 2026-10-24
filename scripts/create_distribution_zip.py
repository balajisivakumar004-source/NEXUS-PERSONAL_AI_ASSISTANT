"""
scripts/create_distribution_zip.py
Automated generator for clean, secure, production-grade NEXUS distribution archives under 10 MB.

Excludes:
- Live secrets (.env, credentials)
- Active session databases & personal user data (data/*)
- Large external binaries (*.apk, *.glb 3D models)
- Local build caches (.git, .venv, build, .dart_tool, __pycache__)
- Runtime logs and historical backup archives (logs/, backups/)

Includes:
- Complete Python backend (core/, server/, services/)
- All 18 unit, integration, and security test suites (tests/)
- All utility, maintenance, and verification scripts (scripts/)
- All audit reports including Phase 1 final closure (audit_reports/)
- Frontend HUD Web UI (ultron_hud.html, jarvis_ui.html, branding assets)
- Companion Flutter Mobile application source (ultron_companion/lib, etc.)
- OCR language model (eng.traineddata)
- Configuration, dependencies, and environment templates (.env.example, requirements.txt, pyproject.toml, etc.)
"""

import os
import zipfile
import time
from pathlib import Path

def create_distribution_zip(output_zip_path=None):
    project_root = Path(__file__).resolve().parent.parent
    if output_zip_path is None:
        output_zip_path = project_root / "NEXUS_Project_under_10MB.zip"
    else:
        output_zip_path = Path(output_zip_path)

    EXCLUDE_DIRS = {
        '.git', '.venv', 'venv', '__pycache__', '.pytest_cache', 'build', '.dart_tool',
        'backups', 'logs', 'node_modules', '.gradle', 'gradle', '.idea', 'data', 'scratch'
    }
    EXCLUDE_EXTS = {
        '.apk', '.zip', '.glb', '.log', '.db', '.sqlite', '.sqlite3',
        '.key', '.pem', '-shm', '-wal'
    }
    FORBIDDEN_FILES = {
        '.env', 'token.json', 'credentials.json', 'id_rsa', 'local.properties', "scratch['scan_4ebe.js']"
    }

    # Core UI branding and essential images loaded by frontend
    ESSENTIAL_ROOT_IMAGES = {
        'nexus-ai-core-final.png',
        'nexus_waving_hand.png',
        'nexus_wave_hand.png',
        'nexus_wave_hand_3d.png',
        'nexus_wave_hand_apple_3d.png',
        'nexus_orb_sphere.png',
        'nexus_orb_core.png',
        'nexus_orb_platform.png',
        'preview_hud_final_master.png'
    }

    print(f"Creating NEXUS distribution archive at: {output_zip_path}")
    t0 = time.time()
    included_count = 0
    total_uncompressed = 0

    with zipfile.ZipFile(output_zip_path, 'w', compression=zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
        for root, dirs, files in os.walk(project_root):
            # Prune excluded directories in-place
            dirs[:] = [d for d in dirs if d not in EXCLUDE_DIRS and not d.startswith('.')]
            rel_root = os.path.relpath(root, project_root)
            parts = rel_root.split(os.sep)
            if any(p in EXCLUDE_DIRS for p in parts):
                continue

            for f in sorted(files):
                if f in FORBIDDEN_FILES:
                    continue
                if f.startswith('.env') and f != '.env.example':
                    continue
                ext = os.path.splitext(f)[1].lower()
                if ext in EXCLUDE_EXTS:
                    continue
                if f.startswith('.') and f not in {'.env.example', '.gitignore'}:
                    continue
                if rel_root == '.' and ext in ('.png', '.jpg', '.jpeg'):
                    if f not in ESSENTIAL_ROOT_IMAGES:
                        continue

                full_path = os.path.join(root, f)
                rel_path = os.path.relpath(full_path, project_root).replace('\\', '/')
                zf.write(full_path, rel_path)
                included_count += 1
                try:
                    total_uncompressed += os.path.getsize(full_path)
                except Exception:
                    pass

        # Write clean data directory placeholders so paths exist for fresh deployment
        zf.writestr('data/.gitkeep', '')
        zf.writestr('data/auth/.gitkeep', '')

    elapsed = time.time() - t0
    final_size_bytes = os.path.getsize(output_zip_path)
    final_size_mb = final_size_bytes / (1024 * 1024)

    print(f"\n[SUCCESS] Archive generated successfully:")
    print(f"  - Target file:         {output_zip_path.name}")
    print(f"  - Files packaged:      {included_count}")
    print(f"  - Uncompressed size:   {total_uncompressed / (1024 * 1024):.2f} MB")
    print(f"  - Compressed size:     {final_size_mb:.2f} MB ({final_size_bytes:,} bytes)")
    print(f"  - Under 10 MB limit:   {'YES [PASS]' if final_size_mb < 10.0 else 'NO [FAIL]'}")
    print(f"  - Build duration:      {elapsed:.2f} seconds")

    return final_size_bytes

if __name__ == '__main__':
    create_distribution_zip()

"""
Builds the separate, focused NEXUS standalone application zip archive containing:
- core/
- server/
- services/
- scripts/
- ai/
- ultron_hud.html
- requirements.txt
- pyproject.toml
- setup.cfg
- .env.example (SANITIZED TEMPLATE ONLY - NO REAL SECRETS)
- config files (metadata.json, package.json, etc.)
- README.md, TODO.md, task.md
- Server execution scripts (Run_Server_Always.bat, Run_Server_Silent.vbs, Launch_NEXUS_App.bat)

SECURITY POLICY:
- STRICTLY EXCLUDES live .env, *.db, *.sqlite*, *.key, *.pem, and private user runtime data.
"""

import os
import zipfile
import time

def build_standalone_zip():
    project_root = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))

    EXCLUDE_DIRS = {
        '.git', '.vscode', '__pycache__', 'node_modules', 'build',
        '.gradle', 'gradle', '.idea', 'scratch', 'logs', '.gemini',
        '.dart_tool', '.venv', 'data', 'audit_reports'
    }
    EXCLUDE_EXTS = {
        '.zip', '.apk', '.log', '.glb', '-shm', '-wal',
        '.db', '.sqlite', '.sqlite3', '.key', '.pem', '.cert', '.pfx'
    }
    FORBIDDEN_FILES = {
        '.env', 'token.json', 'credentials.json', 'id_rsa', 'local.properties'
    }

    target_dirs = {'core', 'server', 'services', 'scripts', 'ai'}
    target_root_files = {
        'ultron_hud.html',
        'requirements.txt',
        'pyproject.toml',
        'setup.cfg',
        '.env.example',
        '.gitignore',
        'metadata.json',
        'package.json',
        'package-lock.json',
        'bun.lock',
        'README.md',
        'TODO.md',
        'task.md',
        'Run_Server_Always.bat',
        'Run_Server_Silent.vbs',
        'Launch_NEXUS_App.bat'
    }

    files_to_pack = []

    print("Collecting files for standalone distribution archive (Secure Mode)...")
    t0 = time.time()

    # 1. Root files
    for item in os.listdir(project_root):
        if item in FORBIDDEN_FILES or (item.startswith('.env') and item != '.env.example'):
            continue
        full_path = os.path.join(project_root, item)
        if os.path.isfile(full_path) and item in target_root_files:
            files_to_pack.append((full_path, item))

    # 2. Targeted directories
    for dname in target_dirs:
        dir_full = os.path.join(project_root, dname)
        if not os.path.exists(dir_full):
            continue
        for root, dirs, files in os.walk(dir_full):
            dirs[:] = [d for d in dirs if d not in EXCLUDE_DIRS and not d.startswith('.')]
            for file in files:
                if file in FORBIDDEN_FILES or (file.startswith('.env') and file != '.env.example'):
                    continue
                ext = os.path.splitext(file)[1].lower()
                if ext in EXCLUDE_EXTS:
                    continue
                if file.startswith('.') and file not in {'.env.example', '.gitignore'}:
                    continue
                file_full = os.path.join(root, file)
                if os.path.exists(file_full):
                    rel = os.path.relpath(file_full, project_root).replace('\\', '/')
                    files_to_pack.append((file_full, rel))

    # Primary target name: NEXUS_standalone.zip (and duplicate to NEXUS_app.zip)
    target_zips = [
        os.path.join(project_root, 'NEXUS_standalone.zip'),
        os.path.join(project_root, 'NEXUS_app.zip'),
    ]

    for target_zip in target_zips:
        with zipfile.ZipFile(target_zip, 'w', compression=zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
            for full_path, rel_path in files_to_pack:
                if os.path.exists(full_path):
                    try:
                        zf.write(full_path, arcname=rel_path)
                    except FileNotFoundError:
                        pass
        size_mb = os.path.getsize(target_zip) / (1024 * 1024)
        print(f"Generated {os.path.basename(target_zip)} -> {len(files_to_pack)} files | {size_mb:.2f} MB")

if __name__ == '__main__':
    build_standalone_zip()

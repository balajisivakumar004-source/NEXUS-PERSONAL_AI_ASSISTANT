"""
NEXUS Modular Zip Archive Splitter:
Splits the NEXUS project codebase into four clean, cohesive distribution archives:
1. NEXUS_core.zip            - Core AI, system protection, intelligence, perception, and device controllers
2. NEXUS_server_services.zip - Backend server, APIs, microservices, and startup scripts
3. NEXUS_ui.zip              - Frontend HUDs, companion mobile app, 3D orb textures, and media assets
4. NEXUS_tests_config.zip    - Test suites, verification scripts, configurations, and documentation

SECURITY POLICY:
- STRICTLY EXCLUDES live .env and secret files (only sanitized .env.example is included)
- EXCLUDES runtime databases (*.db, *.sqlite), private user data (data/), logs, and keys.
"""

import os
import zipfile
import sys
import time

def split_project_zips():
    project_root = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))

    EXCLUDE_DIRS = {
        '.git', '.vscode', '__pycache__', 'node_modules', 'build',
        '.gradle', 'gradle', '.idea', 'scratch', 'logs', '.gemini',
        '.dart_tool', '.venv', 'data', 'audit_reports'
    }
    EXCLUDE_EXTS = {
        '.zip', '.apk', '.log', '.glb', '.db', '.sqlite', '.sqlite3',
        '.key', '.pem', '.cert', '.pfx', '-shm', '-wal'
    }
    FORBIDDEN_FILES = {
        '.env', 'token.json', 'credentials.json', 'id_rsa', 'local.properties'
    }

    core_dirs = {
        'core', 'ai', 'llm', 'models', 'memory', 'reasoning',
        'planner', 'task_router', 'research_agent', 'logger',
        'adb_controller', 'laptop_controller', 'browser_controller', 'src'
    }
    server_dirs = {'server', 'services'}
    server_files = {
        'Run_Server_Always.bat', 'Run_Server_Silent.vbs', 'Launch_NEXUS_App.bat',
        'package.json', 'package-lock.json', 'bun.lock'
    }
    ui_dirs = {'android', 'ultron_companion', 'ui'}
    ui_files = {'ultron_hud.html', 'jarvis_ui.html', 'eng.traineddata'}
    test_config_dirs = {'tests', 'scripts'}
    test_config_files = {
        '.env.example', '.gitignore', 'README.md',
        'TODO.md', 'task.md', 'metadata.json', 'test_req.json',
        'requirements.txt', 'pyproject.toml', 'setup.cfg'
    }

    categories = {
        'NEXUS_core.zip': [],
        'NEXUS_server_services.zip': [],
        'NEXUS_ui.zip': [],
        'NEXUS_tests_config.zip': []
    }

    print("Scanning workspace files for modular archive splitting (Secure Mode)...")
    t0 = time.time()

    for root, dirs, files in os.walk(project_root):
        dirs[:] = [d for d in dirs if d not in EXCLUDE_DIRS and not d.startswith('.')]
        for file in files:
            # Enforce secrets and database exclusion
            if file in FORBIDDEN_FILES:
                continue
            if file.startswith('.env') and file != '.env.example':
                continue
            ext = os.path.splitext(file)[1].lower()
            if ext in EXCLUDE_EXTS:
                continue
            if file.startswith('.') and file not in {'.env.example', '.gitignore'}:
                continue

            full_path = os.path.join(root, file)
            if not os.path.exists(full_path):
                continue
            rel_path = os.path.relpath(full_path, project_root).replace('\\', '/')

            top = rel_path.split('/')[0] if '/' in rel_path else rel_path
            is_in_dir = '/' in rel_path

            if is_in_dir:
                if top in core_dirs:
                    target_zip = 'NEXUS_core.zip'
                elif top in server_dirs:
                    target_zip = 'NEXUS_server_services.zip'
                elif top in ui_dirs:
                    target_zip = 'NEXUS_ui.zip'
                elif top in test_config_dirs:
                    target_zip = 'NEXUS_tests_config.zip'
                else:
                    target_zip = 'NEXUS_tests_config.zip'
            else:
                if rel_path in server_files:
                    target_zip = 'NEXUS_server_services.zip'
                elif rel_path in ui_files or rel_path.endswith('.png') or rel_path.endswith('.jpg'):
                    target_zip = 'NEXUS_ui.zip'
                elif rel_path in test_config_files or rel_path.startswith('test_'):
                    target_zip = 'NEXUS_tests_config.zip'
                elif top in core_dirs:
                    target_zip = 'NEXUS_core.zip'
                else:
                    target_zip = 'NEXUS_tests_config.zip'

            categories[target_zip].append((full_path, rel_path))

    results = {}
    print("\nCompressing split archives with maximum DEFLATE compression (level 9)...")
    for zip_name, file_list in categories.items():
        zip_path = os.path.join(project_root, zip_name)
        with zipfile.ZipFile(zip_path, 'w', compression=zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
            for full_path, rel_path in file_list:
                if os.path.exists(full_path):
                    try:
                        zf.write(full_path, arcname=rel_path)
                    except FileNotFoundError:
                        pass
        size_mb = os.path.getsize(zip_path) / (1024 * 1024)
        results[zip_name] = (len(file_list), size_mb)
        print(f"Generated {zip_name} -> {len(file_list)} files | {size_mb:.2f} MB")

    total_time = time.time() - t0
    print(f"\nAll 4 split archives created securely in {total_time:.2f}s:")
    for name, (count, size) in results.items():
        print(f"  * {name:28}: {count:4d} files | {size:6.2f} MB")

if __name__ == '__main__':
    split_project_zips()

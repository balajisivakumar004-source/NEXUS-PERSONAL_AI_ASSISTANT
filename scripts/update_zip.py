import os
import zipfile
import sys

# Ensure project root is in sys.path
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))
from scripts.split_project_zips import split_project_zips
from scripts.build_standalone_zip import build_standalone_zip

def package_project():
    project_root = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
    
    complete_zip = os.path.join(project_root, 'NEXUS_Project_Complete.zip')
    
    ALLOWED_ZIPS = {
        'NEXUS_Project_Complete.zip',
        'NEXUS_core.zip',
        'NEXUS_server_services.zip',
        'NEXUS_ui.zip',
        'NEXUS_tests_config.zip',
        'NEXUS_standalone.zip',
        'NEXUS_app.zip'
    }
    
    # Clean only rogue temporary zip files if any exist
    for fname in os.listdir(project_root):
        if fname.endswith('.zip') and fname not in ALLOWED_ZIPS:
            try:
                os.remove(os.path.join(project_root, fname))
                print(f"Deleted old temp zip: {fname}")
            except Exception as e:
                print(f"Note on {fname}: {e}")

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

    files_to_zip = []

    for root, dirs, files in os.walk(project_root):
        dirs[:] = [d for d in dirs if d not in EXCLUDE_DIRS and not d.startswith('.')]
        for file in files:
            if file in FORBIDDEN_FILES or (file.startswith('.env') and file != '.env.example'):
                continue
            ext = os.path.splitext(file)[1].lower()
            if ext in EXCLUDE_EXTS:
                continue
            if file.startswith('.') and file not in {'.env.example', '.gitignore'}:
                continue
            full_path = os.path.join(root, file)
            if not os.path.exists(full_path):
                continue
            rel_path = os.path.relpath(full_path, project_root)
            files_to_zip.append((full_path, rel_path))

    with zipfile.ZipFile(complete_zip, 'w', compression=zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
        for full_path, rel_path in files_to_zip:
            if os.path.exists(full_path):
                try:
                    zf.write(full_path, arcname=rel_path)
                except FileNotFoundError:
                    pass
    size_mb = os.path.getsize(complete_zip) / (1024 * 1024)
    print(f"Updated {os.path.basename(complete_zip)} (Secure Mode) -> {size_mb:.2f} MB")

    # Generate the 4 modular split archives
    print("\n--- Generating Split Modular Zip Archives ---")
    split_project_zips()

    # Generate the separate standalone application archive
    print("\n--- Generating Standalone Application Zip Archive ---")
    build_standalone_zip()

if __name__ == '__main__':
    package_project()

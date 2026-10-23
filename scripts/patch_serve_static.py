import os
import re

path = os.path.abspath('server/server.py')
with open(path, 'r', encoding='utf-8') as f:
    content = f.read()

target = "def serve_static(filename):"
idx = content.find(target)
if idx != -1:
    end_marker = "return resp"
    end_idx = content.find(end_marker, idx)
    if end_idx != -1:
        end_idx += len(end_marker)
        new_fn = """def serve_static(filename):
    root_dir = os.path.abspath(
        os.path.join(
            os.path.dirname(__file__),
            '..'
        )
    )

    ALLOWED_STATIC_EXTS = {
        '.html', '.css', '.js', '.mjs', '.png', '.jpg', '.jpeg',
        '.gif', '.svg', '.webp', '.ico', '.woff', '.woff2', '.ttf',
        '.otf', '.eot', '.mp3', '.wav', '.glb'
    }
    FORBIDDEN_DIR_PREFIXES = (
        'data', 'server', 'core', 'ai', 'scripts', 'tests', 'audit_reports',
        'services', 'backups', 'task_router', 'research_agent', 'node_modules', '.venv', '.git'
    )

    norm = os.path.normpath(filename).replace('\\\\', '/').lower().lstrip('/')
    if '..' in norm or norm.startswith('/') or any(norm == p or norm.startswith(f'{p}/') for p in FORBIDDEN_DIR_PREFIXES):
        return jsonify({'error': 'Access forbidden: protected directory'}), 403

    ext = os.path.splitext(filename)[1].lower()
    if ext not in ALLOWED_STATIC_EXTS:
        return jsonify({'error': 'Access forbidden: unsupported file type'}), 403

    file_path = os.path.join(root_dir, filename)
    if os.path.isfile(file_path):
        resp = send_from_directory(root_dir, filename)
        resp.headers['Cache-Control'] = 'no-cache, no-store, must-revalidate'
        resp.headers['Pragma'] = 'no-cache'
        resp.headers['Expires'] = '0'
        return resp"""
        content = content[:idx] + new_fn + content[end_idx:]
        with open(path, 'w', encoding='utf-8') as f:
            f.write(content)
        print("Successfully replaced serve_static in server/server.py")
    else:
        print("Could not find end marker return resp")
else:
    print("Could not find def serve_static")

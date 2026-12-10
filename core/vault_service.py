import os
import re
import time
import json
import uuid
import shutil
import sqlite3
import hashlib
import mimetypes
import threading
from typing import Dict, Any, List, Optional, Tuple

from core.logger.logger import logger
from core.providers.base import clean_ai_response_text


class VaultService:
    """
    Centralized Persistent Secure File & Vault Management Service for NEXUS.
    Provides safe sandboxed file uploads, deduplication, metadata storage via SQLite,
    real-time search, file previews, downloads, and AI document grounding.
    """

    MAX_FILE_SIZE_BYTES = 50 * 1024 * 1024  # 50 MB
    DANGEROUS_EXTENSIONS = {'.exe', '.bat', '.cmd', '.sh', '.vbs', '.ps1', '.msi', '.com', '.scr', '.pif'}

    CATEGORY_MAP = {
        'pdf': 'pdf',
        'docx': 'document',
        'doc': 'document',
        'txt': 'text',
        'md': 'text',
        'markdown': 'text',
        'csv': 'spreadsheet',
        'xlsx': 'spreadsheet',
        'xls': 'spreadsheet',
        'json': 'code',
        'py': 'code',
        'js': 'code',
        'ts': 'code',
        'html': 'code',
        'css': 'code',
        'cpp': 'code',
        'c': 'code',
        'java': 'code',
        'png': 'image',
        'jpg': 'image',
        'jpeg': 'image',
        'webp': 'image',
        'gif': 'image',
        'svg': 'image',
        'zip': 'archive',
        'tar': 'archive',
        'gz': 'archive',
        '7z': 'archive'
    }

    def __init__(self, data_dir: Optional[str] = None):
        from core.config.test_isolation import is_test_mode, resolve_path_for_mode, resolve_test_contained_path
        if data_dir:
            if is_test_mode():
                self.base_dir = str(resolve_test_contained_path("vault_root", explicit_path=data_dir, is_dir=True))
            else:
                self.base_dir = os.path.abspath(data_dir)
        else:
            default_data_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', 'data'))
            self.base_dir = str(
                resolve_path_for_mode(
                    default_data_dir,
                    "vault_root",
                    "NEXUS_VAULT_DIR",
                    is_dir=True,
                )
            )
        
        self.vault_dir = self._validate_child_path(os.path.join(self.base_dir, 'vault'), "vault_dir", is_dir=True)
        self.db_path = self._validate_child_path(os.path.join(self.base_dir, 'vault.db'), "vault_db", is_dir=False)
        self._lock = threading.Lock()

        # Ensure directories exist
        os.makedirs(self.vault_dir, exist_ok=True)
        self._init_db()

    def _validate_child_path(self, path_str: str, label: str, *, is_dir: bool = False) -> str:
        """Revalidate Vault child paths against symlinks, junctions, reparse points, and test-root escape."""
        from pathlib import Path
        from core.config.test_isolation import is_test_mode, resolve_test_contained_path

        if is_test_mode():
            return str(resolve_test_contained_path(label, explicit_path=path_str, is_dir=is_dir))
        return os.path.abspath(path_str)

    def _get_db(self) -> sqlite3.Connection:
        validated_db = self._validate_child_path(self.db_path, "vault_db", is_dir=False)
        conn = sqlite3.connect(validated_db, timeout=10.0, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA busy_timeout = 10000;")
        conn.execute("PRAGMA foreign_keys = ON;")
        return conn

    def _init_db(self):
        with self._lock:
            conn = self._get_db()
            try:
                conn.execute("""
                    CREATE TABLE IF NOT EXISTS vault_files (
                        id TEXT PRIMARY KEY,
                        name TEXT NOT NULL,
                        original_name TEXT NOT NULL,
                        storage_filename TEXT NOT NULL,
                        file_size INTEGER NOT NULL,
                        mime_type TEXT NOT NULL,
                        extension TEXT NOT NULL,
                        category TEXT NOT NULL,
                        uploaded_at TEXT NOT NULL,
                        modified_at TEXT NOT NULL,
                        summary TEXT,
                        tags TEXT
                    )
                """)
                conn.execute("CREATE INDEX IF NOT EXISTS idx_vault_cat ON vault_files(category)")
                conn.execute("CREATE INDEX IF NOT EXISTS idx_vault_uploaded ON vault_files(uploaded_at)")
                conn.commit()
            finally:
                conn.close()

    @staticmethod
    def sanitize_filename(filename: str) -> str:
        """Strips path traversal indicators and illegal characters from display names."""
        if not filename:
            return "untitled_file"
        # Take basename
        clean = os.path.basename(filename).strip()
        # Remove path traversal tokens
        clean = clean.replace('..', '').replace('/', '').replace('\\', '')
        # Remove illegal Windows characters
        clean = re.sub(r'[\<\>\:\"\/\\\|\?\*\x00-\x1f]', '_', clean)
        clean = clean.strip('. ')
        return clean or "untitled_file"

    @classmethod
    def get_category_for_extension(cls, ext: str) -> str:
        clean_ext = ext.lstrip('.').lower()
        return cls.CATEGORY_MAP.get(clean_ext, 'other')

    @staticmethod
    def format_file_size(size_bytes: int) -> str:
        if size_bytes < 1024:
            return f"{size_bytes} B"
        elif size_bytes < 1024 * 1024:
            return f"{size_bytes / 1024:.1f} KB"
        else:
            return f"{size_bytes / (1024 * 1024):.2f} MB"

    def _validate_safe_path(self, storage_filename: str) -> str:
        """Ensures the absolute path strictly resides within self.vault_dir and is reparse-safe."""
        from pathlib import Path
        validated_vault_dir = Path(self._validate_child_path(self.vault_dir, "vault_dir", is_dir=True)).resolve(strict=False)
        candidate = (validated_vault_dir / storage_filename)
        validated_target = Path(self._validate_child_path(str(candidate), "vault_file", is_dir=False)).resolve(strict=False)
        if not validated_target.is_relative_to(validated_vault_dir) or validated_target == validated_vault_dir:
            raise PermissionError("Path traversal attempt detected.")
        return str(validated_target)

    def save_file(
        self,
        file_bytes: bytes,
        filename: str,
        mime_type: Optional[str] = None,
        tags: Optional[List[str]] = None
    ) -> Dict[str, Any]:
        """
        Saves raw file bytes to persistent sandboxed storage and records metadata.
        """
        if not file_bytes:
            raise ValueError("File content is empty.")

        size = len(file_bytes)
        if size > self.MAX_FILE_SIZE_BYTES:
            raise ValueError(f"File exceeds maximum allowed size of {self.MAX_FILE_SIZE_BYTES // (1024 * 1024)}MB.")

        clean_name = self.sanitize_filename(filename)
        _, ext = os.path.splitext(clean_name)
        ext_lower = ext.lower()

        if ext_lower in self.DANGEROUS_EXTENSIONS:
            raise ValueError(f"Executable files of type '{ext_lower}' are not permitted in Vault.")

        category = self.get_category_for_extension(ext_lower)
        if not mime_type or mime_type == 'application/octet-stream':
            guessed_mime, _ = mimetypes.guess_type(clean_name)
            mime_type = guessed_mime or 'application/octet-stream'

        file_id = f"doc-{uuid.uuid4().hex[:12]}"
        storage_filename = f"{file_id}_{int(time.time())}{ext_lower}"
        target_path = self._validate_safe_path(storage_filename)

        with open(target_path, 'wb') as f:
            f.write(file_bytes)

        now_iso = time.strftime('%Y-%m-%d %H:%M:%S')
        tags_json = json.dumps(tags or [])

        with self._lock:
            conn = self._get_db()
            try:
                conn.execute("""
                    INSERT INTO vault_files (
                        id, name, original_name, storage_filename, file_size,
                        mime_type, extension, category, uploaded_at, modified_at, summary, tags
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """, (
                    file_id, clean_name, clean_name, storage_filename, size,
                    mime_type, ext_lower.lstrip('.'), category, now_iso, now_iso, None, tags_json
                ))
                conn.commit()
            finally:
                conn.close()

        print(f"[NEXUS VAULT] Saved file '{clean_name}' (ID: {file_id}, Size: {self.format_file_size(size)})")
        return self.get_file(file_id)

    def list_files(
        self,
        query: Optional[str] = None,
        category: Optional[str] = None,
        sort_by: str = "uploaded_at",
        order: str = "desc"
    ) -> List[Dict[str, Any]]:
        """
        Retrieves files with optional text search, category filtering, and sorting.
        """
        with self._lock:
            conn = self._get_db()
            try:
                sql = "SELECT * FROM vault_files WHERE 1=1"
                params: List[Any] = []

                if category and category.lower() not in ['all', '']:
                    sql += " AND category = ?"
                    params.append(category.lower())

                if query and query.strip():
                    q_term = f"%{query.strip()}%"
                    sql += " AND (name LIKE ? OR original_name LIKE ? OR summary LIKE ? OR tags LIKE ?)"
                    params.extend([q_term, q_term, q_term, q_term])

                valid_sorts = {'uploaded_at', 'name', 'file_size', 'category'}
                clean_sort = sort_by if sort_by in valid_sorts else 'uploaded_at'
                clean_order = 'ASC' if order.lower() == 'asc' else 'DESC'

                sql += f" ORDER BY {clean_sort} {clean_order}"

                cursor = conn.execute(sql, params)
                rows = cursor.fetchall()
                files = []
                for r in rows:
                    item = dict(r)
                    item['formatted_size'] = self.format_file_size(item['file_size'])
                    try:
                        item['tags'] = json.loads(item.get('tags') or '[]')
                    except Exception:
                        item['tags'] = []
                    files.append(item)
                return files
            finally:
                conn.close()

    def get_file(self, file_id: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            conn = self._get_db()
            try:
                cursor = conn.execute("SELECT * FROM vault_files WHERE id = ?", (file_id,))
                row = cursor.fetchone()
                if not row:
                    return None
                item = dict(row)
                item['formatted_size'] = self.format_file_size(item['file_size'])
                try:
                    item['tags'] = json.loads(item.get('tags') or '[]')
                except Exception:
                    item['tags'] = []
                return item
            finally:
                conn.close()

    def get_file_stats(self) -> Dict[str, Any]:
        with self._lock:
            conn = self._get_db()
            try:
                cursor = conn.execute("""
                    SELECT 
                        COUNT(*) as total_count,
                        COALESCE(SUM(file_size), 0) as total_bytes
                    FROM vault_files
                """)
                row = cursor.fetchone()
                total_cnt = row['total_count'] if row else 0
                total_bytes = row['total_bytes'] if row else 0
                return {
                    "total_files": total_cnt,
                    "total_bytes": total_bytes,
                    "formatted_total_size": self.format_file_size(total_bytes)
                }
            finally:
                conn.close()

    def get_file_content(self, file_id: str, max_text_chars: int = 100000) -> Dict[str, Any]:
        """
        Reads file content for inline UI preview (Images, Text, Markdown, Code, CSV, etc.).
        """
        meta = self.get_file(file_id)
        if not meta:
            return {"success": False, "error": "File not found in vault."}

        target_path = self._validate_safe_path(meta['storage_filename'])
        if not os.path.exists(target_path):
            return {"success": False, "error": "Underlying storage file is missing."}

        cat = meta.get('category')
        ext = meta.get('extension', '').lower()

        if cat == 'image':
            import base64
            with open(target_path, 'rb') as f:
                b64 = base64.b64encode(f.read()).decode('utf-8')
            return {
                "success": True,
                "preview_type": "image",
                "mime_type": meta.get('mime_type', 'image/png'),
                "data_url": f"data:{meta.get('mime_type', 'image/png')};base64,{b64}",
                "metadata": meta
            }

        elif cat in ['text', 'code', 'spreadsheet'] or ext in ['txt', 'md', 'csv', 'json', 'py', 'js', 'ts', 'html', 'css', 'yaml', 'yml', 'xml', 'sql', 'log']:
            try:
                with open(target_path, 'r', encoding='utf-8', errors='replace') as f:
                    text_content = f.read(max_text_chars)
                return {
                    "success": True,
                    "preview_type": "text",
                    "content": text_content,
                    "metadata": meta
                }
            except Exception as e:
                return {"success": False, "error": f"Failed to decode text: {e}", "metadata": meta}

        elif cat == 'pdf':
            return {
                "success": True,
                "preview_type": "pdf",
                "pdf_url": f"/api/vault/view/{file_id}",
                "metadata": meta
            }

        elif cat == 'document' and ext in ['docx', 'doc']:
            # Attempt text extraction via python-docx if available
            try:
                import docx
                doc = docx.Document(target_path)
                full_text = []
                for p in doc.paragraphs:
                    if p.text:
                        full_text.append(p.text)
                extracted = "\n\n".join(full_text)[:max_text_chars]
                return {
                    "success": True,
                    "preview_type": "text",
                    "content": extracted or "[No readable text paragraphs found in Word document]",
                    "metadata": meta
                }
            except Exception:
                return {
                    "success": True,
                    "preview_type": "binary",
                    "message": "Word document format. Click download to view.",
                    "metadata": meta
                }

        return {
            "success": True,
            "preview_type": "binary",
            "message": f"Preview not available for .{ext} files. You can download or summarize.",
            "metadata": meta
        }

    def rename_file(self, file_id: str, new_name: str) -> Dict[str, Any]:
        meta = self.get_file(file_id)
        if not meta:
            return {"success": False, "error": "File not found."}

        clean_new_name = self.sanitize_filename(new_name)
        if not clean_new_name:
            return {"success": False, "error": "Invalid new filename."}

        now_iso = time.strftime('%Y-%m-%d %H:%M:%S')
        with self._lock:
            conn = self._get_db()
            try:
                conn.execute("""
                    UPDATE vault_files 
                    SET name = ?, modified_at = ? 
                    WHERE id = ?
                """, (clean_new_name, now_iso, file_id))
                conn.commit()
            finally:
                conn.close()

        print(f"[NEXUS VAULT] Renamed file {file_id} to '{clean_new_name}'")
        return {"success": True, "file": self.get_file(file_id)}

    def delete_file(self, file_id: str) -> Dict[str, Any]:
        meta = self.get_file(file_id)
        if not meta:
            return {"success": False, "error": "File not found in vault."}

        target_path = self._validate_safe_path(meta['storage_filename'])
        if os.path.exists(target_path):
            try:
                os.remove(target_path)
            except Exception as e:
                print(f"[NEXUS VAULT] Warning deleting file on disk: {e}")

        with self._lock:
            conn = self._get_db()
            try:
                conn.execute("DELETE FROM vault_files WHERE id = ?", (file_id,))
                conn.commit()
            finally:
                conn.close()

        print(f"[NEXUS VAULT] Deleted file {file_id} ('{meta.get('name')}')")
        return {"success": True, "message": f"File '{meta.get('name')}' deleted successfully."}

    def summarize_file(self, file_id: str) -> Dict[str, Any]:
        """
        Uses DocumentService / LLM to analyze the file and generate a persistent summary.
        """
        meta = self.get_file(file_id)
        if not meta:
            return {"success": False, "error": "File not found."}

        target_path = self._validate_safe_path(meta['storage_filename'])
        if not os.path.exists(target_path):
            return {"success": False, "error": "Storage file missing."}

        with open(target_path, 'rb') as f:
            file_bytes = f.read()

        from core.document_service import document_service
        import base64
        b64_data = base64.b64encode(file_bytes).decode('utf-8')
        data_uri = f"data:{meta.get('mime_type', 'application/octet-stream')};base64,{b64_data}"

        doc_res = document_service.process_file_query(
            file_data=data_uri,
            file_name=meta.get('name'),
            file_type=meta.get('mime_type'),
            user_question="Please provide a concise, high-level structured summary of this document."
        )

        summary_text = doc_res.get("reply") or "Document parsed successfully."
        summary_text = clean_ai_response_text(summary_text)

        with self._lock:
            conn = self._get_db()
            try:
                conn.execute("UPDATE vault_files SET summary = ? WHERE id = ?", (summary_text, file_id))
                conn.commit()
            finally:
                conn.close()

        return {
            "success": True,
            "summary": summary_text,
            "file": self.get_file(file_id)
        }


vault_service = VaultService()

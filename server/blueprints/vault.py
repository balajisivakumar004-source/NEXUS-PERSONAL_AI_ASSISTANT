"""
NEXUS Vault & Document Intelligence Routes Blueprint
Phase 2, Step 2.5A Controlled Architectural Extraction
"""
import os
from flask import Blueprint, request, jsonify, send_from_directory

vault_bp = Blueprint("vault", __name__)



@vault_bp.route('/api/documents/upload', methods=['POST'])

def api_documents_upload():

    try:

        from core.document_service import document_service

        data = request.json or {}

        file_data = data.get("file_data") or data.get("file")

        file_name = data.get("file_name") or data.get("filename") or "document"

        file_type = data.get("file_type") or data.get("mime_type")

        conversation_id = data.get("conversationId") or data.get("conversation_id")

        question = data.get("question") or data.get("message") or ""



        if not file_data:

            return jsonify({"success": False, "error": "No file_data provided."}), 400



        result = document_service.process_file_query(

            file_data=file_data,

            file_name=file_name,

            file_type=file_type,

            user_question=question,

            conversation_id=conversation_id

        )

        return jsonify(result)

    except Exception as e:

        return jsonify({"success": False, "error": str(e)}), 500





@vault_bp.route('/api/documents/query', methods=['POST'])

def api_documents_query():

    try:

        from core.document_service import document_service

        data = request.json or {}

        question = data.get("question") or data.get("message") or ""

        file_id = data.get("file_id") or data.get("fileId")

        file_ids = data.get("file_ids") or ([file_id] if file_id else None)

        conversation_id = data.get("conversationId") or data.get("conversation_id")



        if not question:

            return jsonify({"success": False, "error": "No question provided."}), 400



        if file_ids:

            qa_res = document_service.query_files(file_ids=file_ids, question=question, session_id=conversation_id)

            return jsonify(qa_res.to_dict())

        else:

            result = document_service.process_file_query(

                user_question=question,

                conversation_id=conversation_id

            )

            return jsonify(result)

    except Exception as e:

        return jsonify({"success": False, "error": str(e)}), 500





@vault_bp.route('/api/documents/summarize', methods=['POST'])

def api_documents_summarize():

    try:

        from core.document_service import document_service

        data = request.json or {}

        file_id = data.get("file_id") or data.get("fileId")

        conversation_id = data.get("conversationId") or data.get("conversation_id")



        if file_id:

            res = document_service.summarize_file(file_id=file_id, session_id=conversation_id)

            return jsonify(res.to_dict())

        else:

            result = document_service.process_file_query(

                user_question="Summarize this document and list key findings",

                conversation_id=conversation_id

            )

            return jsonify(result)

    except Exception as e:

        return jsonify({"success": False, "error": str(e)}), 500





@vault_bp.route('/api/documents/clear', methods=['POST'])

def api_documents_clear():

    try:

        from core.document_service import document_service

        data = request.json or {}

        conversation_id = data.get("conversationId") or data.get("conversation_id")

        document_service.clear_session_document(conversation_id)

        return jsonify({"success": True, "message": "Document session cleared."})

    except Exception as e:

        return jsonify({"success": False, "error": str(e)}), 500





# ---------------------------------------------------------

# NEXUS SECURE FILES & VAULT API

# ---------------------------------------------------------



@vault_bp.route('/api/vault/files', methods=['GET'])

@vault_bp.route('/api/files', methods=['GET'])

def get_vault_files():

    try:

        from core.vault_service import vault_service

        q = request.args.get('q') or request.args.get('query') or request.args.get('search')

        category = request.args.get('category')

        sort_by = request.args.get('sort_by') or 'uploaded_at'

        order = request.args.get('order') or 'desc'

        files = vault_service.list_files(query=q, category=category, sort_by=sort_by, order=order)

        stats = vault_service.get_file_stats()

        return jsonify({"success": True, "files": files, "count": len(files), "stats": stats}), 200

    except Exception as e:

        return jsonify({"success": False, "error": str(e), "files": []}), 500





@vault_bp.route('/api/vault/stats', methods=['GET'])

def get_vault_stats():

    try:

        from core.vault_service import vault_service

        stats = vault_service.get_file_stats()

        return jsonify({"success": True, "stats": stats}), 200

    except Exception as e:

        return jsonify({"success": False, "error": str(e)}), 500





@vault_bp.route('/api/vault/upload', methods=['POST'])

@vault_bp.route('/api/upload', methods=['POST'])

def upload_vault_file():

    try:

        from core.vault_service import vault_service

        import base64



        # 1. Multi-part form-data

        if 'file' in request.files:

            uploaded_f = request.files['file']

            if not uploaded_f.filename:

                return jsonify({"success": False, "error": "No file selected."}), 400

            file_bytes = uploaded_f.read()

            mime_type = uploaded_f.mimetype or 'application/octet-stream'

            file_meta = vault_service.save_file(file_bytes, uploaded_f.filename, mime_type=mime_type)

            return jsonify({"success": True, "file": file_meta, "message": "File uploaded to Vault successfully."}), 201



        # 2. JSON Payload (Base64 data or Data URI)

        data = request.json or {}

        file_data = data.get("file_data") or data.get("file") or data.get("data")

        file_name = data.get("file_name") or data.get("name") or "uploaded_file"

        mime_type = data.get("file_type") or data.get("mime_type")



        if not file_data:

            return jsonify({"success": False, "error": "No file content provided."}), 400



        # Decode base64

        if isinstance(file_data, str) and file_data.startswith("data:"):

            header, b64_str = file_data.split(",", 1)

            if not mime_type and ";" in header:

                mime_type = header.split(";", 1)[0].replace("data:", "")

            file_bytes = base64.b64decode(b64_str)

        elif isinstance(file_data, str):

            file_bytes = base64.b64decode(file_data)

        else:

            return jsonify({"success": False, "error": "Invalid file data format."}), 400



        file_meta = vault_service.save_file(file_bytes, file_name, mime_type=mime_type)

        return jsonify({"success": True, "file": file_meta, "message": "File uploaded to Vault successfully."}), 201



    except ValueError as ve:

        return jsonify({"success": False, "error": str(ve)}), 400

    except PermissionError as pe:

        return jsonify({"success": False, "error": str(pe)}), 403

    except Exception as e:

        print(f"[server.py] Vault upload error: {e}")

        return jsonify({"success": False, "error": str(e)}), 500





@vault_bp.route('/api/vault/files/<file_id>', methods=['GET'])

def get_vault_file_meta(file_id):

    try:

        from core.vault_service import vault_service

        meta = vault_service.get_file(file_id)

        if not meta:

            return jsonify({"success": False, "error": "File not found."}), 404

        return jsonify({"success": True, "file": meta}), 200

    except Exception as e:

        return jsonify({"success": False, "error": str(e)}), 500





@vault_bp.route('/api/vault/files/<file_id>/content', methods=['GET'])

def get_vault_file_content(file_id):

    try:

        from core.vault_service import vault_service

        res = vault_service.get_file_content(file_id)

        status_code = 200 if res.get("success") else 404

        return jsonify(res), status_code

    except Exception as e:

        return jsonify({"success": False, "error": str(e)}), 500





@vault_bp.route('/api/vault/view/<file_id>', methods=['GET'])

def view_vault_file(file_id):

    try:

        from core.vault_service import vault_service

        meta = vault_service.get_file(file_id)

        if not meta:

            return jsonify({"success": False, "error": "File not found."}), 404

        target_path = vault_service._validate_safe_path(meta['storage_filename'])

        if not os.path.exists(target_path):

            return jsonify({"success": False, "error": "File missing on disk."}), 404

        return send_from_directory(

            vault_service.vault_dir,

            meta['storage_filename'],

            mimetype=meta.get('mime_type', 'application/octet-stream'),

            as_attachment=False

        )

    except Exception as e:

        return jsonify({"success": False, "error": str(e)}), 500





@vault_bp.route('/api/vault/download/<file_id>', methods=['GET'])

def download_vault_file(file_id):

    try:

        from core.vault_service import vault_service

        meta = vault_service.get_file(file_id)

        if not meta:

            return jsonify({"success": False, "error": "File not found."}), 404

        target_path = vault_service._validate_safe_path(meta['storage_filename'])

        if not os.path.exists(target_path):

            return jsonify({"success": False, "error": "File missing on disk."}), 404

        return send_from_directory(

            vault_service.vault_dir,

            meta['storage_filename'],

            mimetype=meta.get('mime_type', 'application/octet-stream'),

            as_attachment=True,

            download_name=meta.get('name', 'download')

        )

    except Exception as e:

        return jsonify({"success": False, "error": str(e)}), 500





@vault_bp.route('/api/vault/files/<file_id>', methods=['PUT', 'PATCH'])

def rename_vault_file(file_id):

    try:

        from core.vault_service import vault_service

        data = request.json or {}

        new_name = data.get("name") or data.get("filename")

        if not new_name:

            return jsonify({"success": False, "error": "New name required."}), 400

        res = vault_service.rename_file(file_id, new_name)

        status_code = 200 if res.get("success") else 400

        return jsonify(res), status_code

    except Exception as e:

        return jsonify({"success": False, "error": str(e)}), 500





@vault_bp.route('/api/vault/files/<file_id>', methods=['DELETE'])

def delete_vault_file(file_id):

    try:

        from core.vault_service import vault_service

        res = vault_service.delete_file(file_id)

        status_code = 200 if res.get("success") else 404

        return jsonify(res), status_code

    except Exception as e:

        return jsonify({"success": False, "error": str(e)}), 500





@vault_bp.route('/api/vault/files/<file_id>/summarize', methods=['POST'])

def summarize_vault_file(file_id):

    try:

        from core.vault_service import vault_service

        res = vault_service.summarize_file(file_id)

        status_code = 200 if res.get("success") else 400

        return jsonify(res), status_code

    except Exception as e:

        return jsonify({"success": False, "error": str(e)}), 500





# =========================================================


__all__ = [
    "vault_bp",
    "api_documents_upload",
    "api_documents_query",
    "api_documents_summarize",
    "api_documents_clear",
    "get_vault_files",
    "get_vault_stats",
    "upload_vault_file",
    "get_vault_file_meta",
    "get_vault_file_content",
    "view_vault_file",
    "download_vault_file",
    "rename_vault_file",
    "delete_vault_file",
    "summarize_vault_file",
]

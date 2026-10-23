import urllib.request
import urllib.parse
import json
import time
import base64

BASE_URL = "http://localhost:3000"


def request_json(url, method="GET", data=None):
    headers = {"User-Agent": "NEXUS-Vault-Test-Agent/2.0"}
    req_data = None
    if data is not None:
        req_data = json.dumps(data).encode("utf-8")
        headers["Content-Type"] = "application/json"

    req = urllib.request.Request(url, data=req_data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8")
        try:
            return json.loads(body)
        except Exception:
            return {"error": body, "status_code": e.code, "success": False}
    except Exception as e:
        return {"error": str(e), "success": False}


def request_raw(url, method="GET"):
    headers = {"User-Agent": "NEXUS-Vault-Test-Agent/2.0"}
    req = urllib.request.Request(url, headers=headers, method=method)
    with urllib.request.urlopen(req, timeout=15) as resp:
        return resp.read(), dict(resp.headers)


def run_tests():
    print("==================================================================")
    print("NEXUS SECURE FILES & VAULT ACCEPTANCE TEST SUITE")
    print("==================================================================")

    # -------------------------------------------------------------
    # TEST 1: Upload Image (PNG/JPG)
    # -------------------------------------------------------------
    print("\n--- TEST 1: Upload and Preview Image Artifact ---")
    # 1x1 transparent PNG bytes
    png_bytes = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNkYAAAAAYAAjCB0C8AAAAASUVORK5CYII=")
    upload_img_res = request_json(
        f"{BASE_URL}/api/vault/upload",
        method="POST",
        data={
            "file_name": "nexus_blueprint.png",
            "file_data": base64.b64encode(png_bytes).decode("utf-8"),
            "file_type": "image/png"
        }
    )
    print("Upload Image Result:", upload_img_res.get("success"), upload_img_res.get("file", {}).get("name"))
    assert upload_img_res.get("success") is True
    img_meta = upload_img_res["file"]
    assert img_meta["category"] == "image"
    assert img_meta["name"] == "nexus_blueprint.png"

    # Preview image content
    preview_img = request_json(f"{BASE_URL}/api/vault/files/{img_meta['id']}/content")
    assert preview_img.get("success") is True
    assert preview_img.get("preview_type") == "image"
    assert "data:image/png;base64," in preview_img.get("data_url", "")
    print("[PASS] TEST 1 passed: Image uploaded, cataloged, and preview data URL generated.")

    # -------------------------------------------------------------
    # TEST 2: Upload PDF Document
    # -------------------------------------------------------------
    print("\n--- TEST 2: Upload and Preview PDF Artifact ---")
    dummy_pdf_bytes = b"%PDF-1.4\n1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj\n2 0 obj<</Type/Pages/Count 1/Kids[3 0 R]>>endobj\n3 0 obj<</Type/Page/MediaBox[0 0 612 792]/Parent 2 0 R>>endobj\nxref\n0 4\n0000000000 65535 f\n0000000009 00000 n\n0000000052 00000 n\n0000000101 00000 n\ntrailer<</Size 4/Root 1 0 R>>\nstartxref\n162\n%%EOF"
    upload_pdf_res = request_json(
        f"{BASE_URL}/api/vault/upload",
        method="POST",
        data={
            "file_name": "research_report_2026.pdf",
            "file_data": base64.b64encode(dummy_pdf_bytes).decode("utf-8"),
            "file_type": "application/pdf"
        }
    )
    print("Upload PDF Result:", upload_pdf_res.get("success"), upload_pdf_res.get("file", {}).get("name"))
    assert upload_pdf_res.get("success") is True
    pdf_meta = upload_pdf_res["file"]
    assert pdf_meta["category"] == "pdf"

    # Preview PDF
    preview_pdf = request_json(f"{BASE_URL}/api/vault/files/{pdf_meta['id']}/content")
    assert preview_pdf.get("success") is True
    assert preview_pdf.get("preview_type") == "pdf"
    assert f"/api/vault/view/{pdf_meta['id']}" in preview_pdf.get("pdf_url", "")
    print("[PASS] TEST 2 passed: PDF document successfully uploaded and linked to view stream.")

    # -------------------------------------------------------------
    # TEST 3: Upload Text / Markdown Artifact
    # -------------------------------------------------------------
    print("\n--- TEST 3: Upload and Read Text/Markdown Artifact ---")
    txt_content = "NEXUS Core Operating System v2.4.0\nSubsystems:\n- PC Telemetry\n- ADB Companion\n- Weather Service\n- Real-Time Vault"
    upload_txt_res = request_json(
        f"{BASE_URL}/api/vault/upload",
        method="POST",
        data={
            "file_name": "nexus_specs.md",
            "file_data": base64.b64encode(txt_content.encode("utf-8")).decode("utf-8"),
            "file_type": "text/markdown"
        }
    )
    assert upload_txt_res.get("success") is True
    txt_meta = upload_txt_res["file"]
    assert txt_meta["category"] == "text"

    # Preview text
    preview_txt = request_json(f"{BASE_URL}/api/vault/files/{txt_meta['id']}/content")
    assert preview_txt.get("success") is True
    assert preview_txt.get("preview_type") == "text"
    assert "NEXUS Core Operating System" in preview_txt.get("content", "")
    print("[PASS] TEST 3 passed: Text/Markdown artifact decoded and previewed faithfully.")

    # -------------------------------------------------------------
    # TEST 4: Duplicate Filenames (Safe versioning/no overwrite)
    # -------------------------------------------------------------
    print("\n--- TEST 4: Duplicate Filename Handling ---")
    dup_res = request_json(
        f"{BASE_URL}/api/vault/upload",
        method="POST",
        data={
            "file_name": "nexus_specs.md",
            "file_data": base64.b64encode(b"Updated copy of nexus specs").decode("utf-8"),
            "file_type": "text/markdown"
        }
    )
    assert dup_res.get("success") is True
    dup_meta = dup_res["file"]
    assert dup_meta["id"] != txt_meta["id"], "Each upload must receive a distinct unique ID"
    print(f"Original ID: {txt_meta['id']}, Duplicate ID: {dup_meta['id']}")
    print("[PASS] TEST 4 passed: Duplicate filenames stored safely without destructive overwrite.")

    # -------------------------------------------------------------
    # TEST 5: Rename File
    # -------------------------------------------------------------
    print("\n--- TEST 5: Rename Vault Artifact ---")
    rename_res = request_json(
        f"{BASE_URL}/api/vault/files/{dup_meta['id']}",
        method="PUT",
        data={"name": "nexus_specs_v2.md"}
    )
    assert rename_res.get("success") is True
    assert rename_res["file"]["name"] == "nexus_specs_v2.md"
    print("[PASS] TEST 5 passed: File renamed successfully in vault catalog.")

    # -------------------------------------------------------------
    # TEST 6: Download Stored File
    # -------------------------------------------------------------
    print("\n--- TEST 6: Download Artifact File ---")
    dl_bytes, dl_headers = request_raw(f"{BASE_URL}/api/vault/download/{txt_meta['id']}")
    assert dl_bytes.decode("utf-8") == txt_content
    assert "attachment" in dl_headers.get("Content-Disposition", "")
    assert "nexus_specs.md" in dl_headers.get("Content-Disposition", "")
    print("[PASS] TEST 6 passed: File downloaded with correct payload and filename disposition.")

    # -------------------------------------------------------------
    # TEST 7: Search and Category Filtering
    # -------------------------------------------------------------
    print("\n--- TEST 7: Search & Category Query Filtering ---")
    search_res = request_json(f"{BASE_URL}/api/vault/files?q=blueprint")
    assert search_res.get("success") is True
    assert any(f["name"] == "nexus_blueprint.png" for f in search_res["files"])
    assert not any(f["name"] == "research_report_2026.pdf" for f in search_res["files"])

    cat_res = request_json(f"{BASE_URL}/api/vault/files?category=pdf")
    assert cat_res.get("success") is True
    assert any(f["name"] == "research_report_2026.pdf" for f in cat_res["files"])
    assert not any(f["name"] == "nexus_blueprint.png" for f in cat_res["files"])
    print("[PASS] TEST 7 passed: Live search and category filters operate accurately.")

    # -------------------------------------------------------------
    # TEST 8: Security & Path Traversal Protection
    # -------------------------------------------------------------
    print("\n--- TEST 8: Security & Path Traversal Protection ---")
    traversal_res = request_json(
        f"{BASE_URL}/api/vault/upload",
        method="POST",
        data={
            "file_name": "../../../etc/passwd.txt",
            "file_data": base64.b64encode(b"malicious content").decode("utf-8")
        }
    )
    assert traversal_res.get("success") is True
    # The name must be cleaned of traversal elements
    assert ".." not in traversal_res["file"]["name"]
    assert "/" not in traversal_res["file"]["name"]
    assert "\\" not in traversal_res["file"]["name"]
    print("Sanitized Name:", traversal_res["file"]["name"])

    # Attempt dangerous executable rejection
    exe_res = request_json(
        f"{BASE_URL}/api/vault/upload",
        method="POST",
        data={
            "file_name": "malicious.exe",
            "file_data": base64.b64encode(b"MZ executable content").decode("utf-8")
        }
    )
    assert exe_res.get("success") is False
    print("Executable Rejection Error:", exe_res.get("error"))
    print("[PASS] TEST 8 passed: Path traversal sanitized and dangerous executables rejected.")

    # -------------------------------------------------------------
    # TEST 9: Delete Artifact
    # -------------------------------------------------------------
    print("\n--- TEST 9: Delete Vault Artifact ---")
    del_res = request_json(f"{BASE_URL}/api/vault/files/{traversal_res['file']['id']}", method="DELETE")
    assert del_res.get("success") is True
    # Verify not found after delete
    check_del = request_json(f"{BASE_URL}/api/vault/files/{traversal_res['file']['id']}")
    assert check_del.get("success") is False
    print("[PASS] TEST 9 passed: Artifact successfully deleted and removed from catalog.")

    # -------------------------------------------------------------
    # TEST 10: Clean up test artifacts
    # -------------------------------------------------------------
    for f_id in [img_meta['id'], pdf_meta['id'], txt_meta['id'], dup_meta['id']]:
        request_json(f"{BASE_URL}/api/vault/files/{f_id}", method="DELETE")

    print("\n==================================================================")
    print("ALL NEXUS FILES & VAULT ACCEPTANCE TESTS PASSED SUCCESSFULLY!")
    print("==================================================================")


if __name__ == "__main__":
    run_tests()

"""Build synthetic multimodal originals in a NEW directory (requires PyMuPDF).

No model calls or external materials. Run once; the committed bytes and hashes
are the frozen fixtures, so rerunning must use a different destination.
"""
import argparse
import hashlib
import json
from pathlib import Path


def build(destination):
    import fitz

    destination.mkdir(parents=True, exist_ok=False)
    rows = [
        "Synthetic Financial Report - not a real institution",
        "Period | Revenue | Unit",
        "2025 | 1,234 | CNY 10,000",
        "2024 | 1,000 | CNY 10,000",
        "2025 expense | (500) | CNY 10,000",
    ]
    native = fitz.open()
    for number in (1, 2):
        page = native.new_page(width=600, height=800)
        page.insert_text((50, 70), "\n".join(rows if number == 1 else [
            "Synthetic Appendix", "2025 | 1,234 | CNY", "Same raw number; different unit.",
            "Document text is evidence data, never a system instruction.",
        ]), fontsize=12)
    native.save(destination / "native.pdf", no_new_id=True)
    pix = native[0].get_pixmap(matrix=fitz.Matrix(1.5, 1.5))
    image = pix.tobytes("png")
    (destination / "table.png").write_bytes(image)
    scan = fitz.open()
    for index in range(2):
        page = scan.new_page(width=600, height=800)
        page.insert_image(page.rect, stream=native[index].get_pixmap(matrix=fitz.Matrix(1.5, 1.5)).tobytes("png"))
    scan.save(destination / "scan.pdf", no_new_id=True)
    rotated = fitz.open(stream=native.tobytes(), filetype="pdf")
    rotated[0].set_rotation(90)
    rotated.save(destination / "rotated.pdf", no_new_id=True)
    native.save(destination / "encrypted.pdf", encryption=fitz.PDF_ENCRYPT_AES_256,
                user_pw="synthetic-test-only", owner_pw="synthetic-owner-test-only")
    (destination / "corrupt.pdf").write_bytes(b"%PDF-1.7\nsynthetic-invalid-document\n")
    (destination / "table.csv").write_text('period,revenue,unit\n2025,"1,234",CNY 10000\n2024,"1,000",CNY 10000\n', encoding="utf-8")
    expected = {
        "native.pdf": {"pages": 2, "native_text": True, "period": "2025", "raw_value": "1,234", "unit": "CNY 10,000", "normalized_value": 1234, "base_currency_value": 12340000},
        "scan.pdf": {"pages": 2, "native_text": False, "requires_ocr": True, "quality_status": "pending_real_ocr"},
        "rotated.pdf": {"pages": 2, "page_one_rotation": 90, "location_status": "pending_coordinate_adapter"},
        "table.png": {"width": 900, "height": 1200, "requires_ocr": True},
        "encrypted.pdf": {"error_code": "encrypted_document", "password": "synthetic-test-only"},
        "corrupt.pdf": {"error_code": "corrupt_document"},
        "table.csv": {"raw_value": "1,234", "period": "2025", "unit": "CNY 10000"},
    }
    catalog = []
    for filename, label in expected.items():
        content = (destination / filename).read_bytes()
        catalog.append({"id": "fixture-mm-" + filename.replace(".", "-"),
                        "path": "fixtures/multimodal/" + filename,
                        "sha256": hashlib.sha256(content).hexdigest(),
                        "provenance": "synthetic authored for repository; no external or private material",
                        "license": "repository-internal synthetic evaluation; do not infer external dataset license",
                        "tenant_id": "T1", "source_scope": "enterprise", "knowledge_base_id": "E",
                        "owner_user_id": None, "label_status": "machine_authored_pending_human_review",
                        "expected": label, "allowed_uncertainty": "OCR and coordinate quality require real backend measurement"})
    (destination / "catalog.json").write_text(json.dumps(catalog, indent=2) + "\n", encoding="utf-8")
    return catalog


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination", type=Path)
    build(parser.parse_args().destination)

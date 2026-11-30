import hashlib

import pytest
from zhixu_core import Asset

from processors import AssetRef, ProcessingError
from processors.documents import DocumentProcessor
from processors.ocr import ImageProcessor


def reference(path, mime):
    data = path.read_bytes()
    return AssetRef(
        asset=Asset(
            hashlib.sha256(data).hexdigest(),
            "d73693f2-3117-487b-8b24-d69bc0ba9409",
            mime,
            len(data),
            path.name,
        ),
        path=path,
        local_revision=1,
    )


def test_document_text_returns_original_revision_and_page(tmp_path):
    path = tmp_path / "text.txt"
    path.write_text("合成文本", encoding="utf-8")
    reference_ = reference(path, "text/plain")
    result = DocumentProcessor().run(reference_, {})
    assert result.result == "合成文本"
    assert result.input_sha256 == reference_.asset.sha256
    assert result.evidence[0].page == 1
    assert path.read_text() == result.result


def test_fake_pdf_fails_before_external_parser(tmp_path):
    path = tmp_path / "forged.pdf"
    path.write_bytes(b"not PDF")
    with pytest.raises(ProcessingError, match="PDF"):
        DocumentProcessor().run(reference(path, "application/pdf"), {})
    assert path.read_bytes() == b"not PDF"


def test_png_dimensions_checked_before_ocr(tmp_path):
    import struct
    import zlib

    header = struct.pack(">2I5B", 100_000, 100_000, 8, 2, 0, 0, 0)
    chunk = b"IHDR" + header
    path = tmp_path / "large.png"
    path.write_bytes(
        b"\x89PNG\r\n\x1a\n"
        + struct.pack(">I", len(header))
        + chunk
        + struct.pack(">I", zlib.crc32(chunk))
    )
    with pytest.raises(ProcessingError, match="pixel"):
        ImageProcessor().run(reference(path, "image/png"), {})


def test_pdf_page_limit_stops_before_extraction(tmp_path):
    path = tmp_path / "pages.pdf"
    path.write_bytes(b"%PDF-1.6\n% Synthetic fixture")
    calls = []

    def runner(command, **kwargs):
        calls.append(command[0])
        return b"Pages:    3\n"

    with pytest.raises(ProcessingError, match="page count"):
        DocumentProcessor(runner=runner).run(reference(path, "application/pdf"), {"max_pages": 2})
    assert calls == ["pdfinfo"]


def test_pdf_extracts_quoted_text_with_original_pages(tmp_path):
    path = tmp_path / "pages.pdf"
    path.write_bytes(b"%PDF-1.6\n% Synthetic fixture")

    def runner(command, **kwargs):
        if command[0] == "pdfinfo":
            return b"Pages:    3\n"
        return b"first\f\fthird\f"

    result = DocumentProcessor(runner=runner).run(reference(path, "application/pdf"), {})
    assert [(item.page, item.quote) for item in result.evidence] == [(1, "first"), (3, "third")]

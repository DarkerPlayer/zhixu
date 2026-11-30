"""Opt-in PNG/JPEG OCR. Only visible text becomes evidence."""

from __future__ import annotations

import struct
import zlib
from pathlib import Path

from zhixu_core import Derivation, Evidence

from .. import (
    MIB,
    AssetRef,
    BoundedProcessor,
    ProcessingError,
    Runner,
    bounded_option,
    create_derivation,
)
from ..execution import MAX_TEXT_OUTPUT, run_media_command

_MAX_PIXELS = 40_000_000
_JPEG_SOF = frozenset(marker for marker in range(0xC0, 0xD0) if marker not in {0xC4, 0xC8, 0xCC})


def _image_size(path: Path, mime: str) -> tuple[int, int]:
    if mime == "image/png":
        with path.open("rb") as source:
            header = source.read(33)
        if (
            len(header) != 33
            or header[:16] != b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR"
            or zlib.crc32(header[12:29]) != int.from_bytes(header[29:], "big")
        ):
            raise ProcessingError("invalid PNG signature or header")
        return struct.unpack_from(">2I", header, 16)
    with path.open("rb") as source:
        if source.read(2) != b"\xff\xd8":
            raise ProcessingError("invalid JPEG signature")
        while source.tell() < MIB and source.read(1) == b"\xff":
            marker = source.read(1)
            while marker == b"\xff" and source.tell() < MIB:
                marker = source.read(1)
            if not marker or marker[0] in {0xD9, 0xDA} or source.tell() >= MIB:
                break
            length = int.from_bytes(source.read(2), "big")
            if length < 2:
                break
            if marker[0] in _JPEG_SOF and length >= 8:
                shape = source.read(5)
                if len(shape) == 5:
                    height, width = struct.unpack_from(">2H", shape, 1)
                    return width, height
                break
            source.seek(length - 2, 1)
    raise ProcessingError("invalid JPEG dimensions")


class ImageProcessor(BoundedProcessor):
    formats = {"image/png": ".png", "image/jpeg": ".jpg"}
    max_bytes = 25 * MIB

    def __init__(self, *, runner: Runner = run_media_command) -> None:
        super().__init__()
        self._runner = runner

    def run(self, asset: AssetRef, options: dict) -> Derivation:
        with self.working_copy(asset, options) as (path, cancel, timeout):
            width, height = _image_size(path, asset.asset.mime)
            if not 0 < width * height <= bounded_option(options, "max_pixels", _MAX_PIXELS):
                raise ProcessingError("image pixel count is invalid or exceeds the limit")
            data = self._runner(
                ["tesseract", path.name, "stdout"],
                cwd=path.parent,
                cancel=cancel,
                timeout=timeout,
                output_limit=MAX_TEXT_OUTPUT,
            )
            try:
                result = data.decode("utf-8").strip()
            except UnicodeDecodeError as error:
                raise ProcessingError("OCR returned invalid text") from error
            evidence = (
                [Evidence(asset.asset.record_id, asset.local_revision, result, page=1)]
                if result
                else []
            )
            return create_derivation(
                asset, task="ocr", processor="ocr/1", profile="tesseract-default", evidence=evidence
            )

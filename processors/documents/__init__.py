"""Plain-text and PDF text-layer extraction with page citations."""

from __future__ import annotations

import re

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

_MAX_PAGES = 300


class DocumentProcessor(BoundedProcessor):
    formats = {"text/plain": ".txt", "text/markdown": ".md", "application/pdf": ".pdf"}
    max_bytes = 25 * MIB

    def __init__(self, *, runner: Runner = run_media_command) -> None:
        super().__init__()
        self._runner = runner

    def run(self, asset: AssetRef, options: dict) -> Derivation:
        with self.working_copy(asset, options) as (path, cancel, timeout):
            if asset.asset.mime == "application/pdf":
                with path.open("rb") as source:
                    if not re.fullmatch(rb"%PDF-[12]\.\d\r?\n?", source.read(8)):
                        raise ProcessingError("missing or invalid PDF signature")
                maximum = bounded_option(options, "max_pages", _MAX_PAGES)
                tool_options = {"cwd": path.parent, "cancel": cancel, "timeout": timeout}
                info = self._runner(["pdfinfo", path.name], output_limit=64 * 1024, **tool_options)
                pages = re.search(rb"^Pages:\s+([0-9]+)\s*$", info, re.MULTILINE)
                if not pages or not 0 < int(pages[1]) <= maximum:
                    raise ProcessingError("PDF page count is invalid or exceeds the limit")
                data = self._runner(
                    ["pdftotext", "-enc", "UTF-8", path.name, "-"],
                    output_limit=MAX_TEXT_OUTPUT,
                    **tool_options,
                )
                contents = self._decode(data).removesuffix("\f").split("\f")
                if len(contents) > int(pages[1]):
                    raise ProcessingError("PDF extractor returned more pages than reported")
            else:
                contents = [self._decode(path.read_bytes())]
            evidence = [
                Evidence(asset.asset.record_id, asset.local_revision, text, page=page)
                for page, text in enumerate(contents, 1)
                if text.strip()
            ]
            return create_derivation(
                asset,
                task="extract_text",
                processor="documents/1",
                profile="text-layer",
                evidence=evidence,
            )

    @staticmethod
    def _decode(data: bytes) -> str:
        try:
            return data.decode("utf-8-sig")
        except UnicodeDecodeError as error:
            raise ProcessingError("document text is not valid UTF-8") from error

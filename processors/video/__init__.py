"""Video audio and timed text. Video frames are never interpreted."""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from hashlib import sha256
from pathlib import Path
from threading import Event

from zhixu_core import Derivation, Evidence

from .. import (
    MIB,
    AssetRef,
    BoundedProcessor,
    ProcessingError,
    Runner,
    Unsupported,
    bounded_option,
    check_cancel,
    create_derivation,
)
from ..execution import MAX_TEXT_OUTPUT, run_media_command

_MAX_DURATION = 120 * 60
_TIMESTAMP = re.compile(r"(?:(\d{2,3}):)?([0-5]\d):([0-5]\d)[.,](\d{3})")
_TEXT_SUBTITLE_CODECS = {"subrip", "webvtt", "mov_text", "ass", "ssa", "text"}
_SUBTITLE_TYPES = {"application/x-subrip": ".srt", "text/vtt": ".vtt"}


@dataclass(frozen=True, slots=True)
class Cue:
    start_ms: int
    end_ms: int
    text: str


def _milliseconds(value: str) -> int:
    match = _TIMESTAMP.fullmatch(value)
    if not match:
        raise ProcessingError("invalid subtitle timestamp")
    hour, minute, second, milli = (int(part or 0) for part in match.groups())
    return ((hour * 60 + minute) * 60 + second) * 1000 + milli


def _parse_subtitles(data: bytes, suffix: str) -> list[Cue]:
    try:
        contents = data.decode("utf-8-sig").replace("\r\n", "\n").replace("\r", "\n")
    except UnicodeDecodeError as error:
        raise ProcessingError("subtitles must contain UTF-8 text") from error
    blocks = re.split(r"\n[\t ]*\n+", contents.strip())
    if suffix == ".vtt":
        header, *blocks = blocks
        if not re.match(r"^WEBVTT(?:[\t ]|$)", header.split("\n", 1)[0]):
            raise ProcessingError("missing WEBVTT header")
    result = []
    for block in blocks:
        if not block or (suffix == ".vtt" and re.match(r"^(NOTE|STYLE|REGION)(\s|$)", block)):
            continue
        lines = block.split("\n")
        if "-->" not in lines[0] and len(lines) >= 2:
            lines = lines[1:]
        timing = lines[0].split("-->", 1)
        if len(timing) != 2 or not timing[1].split():
            raise ProcessingError("invalid subtitle cue")
        text = "\n".join(lines[1:]).strip()
        if text:
            result.append(
                Cue(
                    _milliseconds(timing[0].strip()),
                    _milliseconds(timing[1].split()[0]),
                    text,
                )
            )
    return result


def _input_arguments(path: Path) -> tuple[list[str], str]:
    with path.open("rb") as source:
        signature = source.read(12)
    if path.suffix == ".mp4" and signature[4:8] == b"ftyp":
        return ["-f", "mov", "-enable_drefs", "0", "-use_absolute_path", "0"], "mp4"
    if path.suffix in {".mkv", ".webm"} and signature[:4] == b"\x1a\x45\xdf\xa3":
        return ["-f", "matroska"], "matroska"
    raise Unsupported("video container signature does not match MP4, MKV or WebM")


class VideoProcessor(BoundedProcessor):
    formats = {"video/mp4": ".mp4", "video/x-matroska": ".mkv", "video/webm": ".webm"}
    max_bytes = 512 * MIB

    def __init__(
        self,
        *,
        runner: Runner = run_media_command,
        transcribe: Callable[[Path, Event], Iterable[Cue]] | None = None,
        model_profile: str = "local-asr",
    ) -> None:
        super().__init__()
        if not isinstance(model_profile, str) or not 0 < len(model_profile) <= 128:
            raise ValueError("model_profile must contain 1–128 characters")
        self._runner = runner
        self._transcribe = transcribe
        self._model_profile = model_profile

    def run(self, asset: AssetRef, options: dict) -> Derivation:
        max_seconds = bounded_option(options, "max_duration_seconds", _MAX_DURATION)
        with self.working_copy(asset, options) as (path, cancel, timeout):
            arguments, expected_format = _input_arguments(path)
            local_input = ["-protocol_whitelist", "file,pipe", *arguments, "-i", path.name]
            tool_options = {"cwd": path.parent, "cancel": cancel, "timeout": timeout}
            metadata = self._runner(
                [
                    "ffprobe",
                    "-v",
                    "error",
                    "-show_entries",
                    "format=format_name,duration:stream=codec_type,codec_name",
                    "-of",
                    "json",
                    *local_input,
                ],
                output_limit=MIB,
                **tool_options,
            )
            duration_ms, streams = self._metadata(metadata, expected_format, max_seconds)
            check_cancel(cancel)
            profile = "subtitle"
            task = "extract_subtitles"
            sidecar = options.get("subtitle")
            input_sha256 = asset.asset.sha256
            if sidecar is not None:
                cues = self._read_sidecar(sidecar, asset, path.parent, cancel)
                input_sha256 = sha256(
                    b"zhixu-video-sidecar-v1\0"
                    + bytes.fromhex(input_sha256)
                    + bytes.fromhex(sidecar.asset.sha256)
                ).hexdigest()
            else:
                cues = self._read_embedded(streams, local_input, tool_options)
            if not cues:
                if not any(stream["codec_type"] == "audio" for stream in streams):
                    raise Unsupported("video has no usable audio or text subtitles")
                if self._transcribe is None:
                    raise Unsupported("video audio requires a configured local ASR provider")
                cues = self._read_audio(local_input, path.parent, tool_options, duration_ms)
                if not cues:
                    raise ProcessingError("ASR provider returned no timed cues")
                profile, task = self._model_profile, "transcribe_audio"

            evidence = self._evidence(asset, cues, duration_ms)
            return create_derivation(
                asset,
                task=task,
                processor="video/1",
                profile=profile,
                evidence=evidence,
                input_sha256=input_sha256,
            )

    @staticmethod
    def _metadata(data: bytes, expected_format: str, max_seconds: int) -> tuple[int, list[dict]]:
        try:
            metadata = json.loads(data)
            metadata_format = metadata["format"]
            format_names = metadata_format["format_name"].split(",")
            duration = Decimal(metadata_format["duration"])
            streams = metadata["streams"]
            if not isinstance(streams, list) or any(
                not isinstance(stream, dict) or not isinstance(stream.get("codec_type"), str)
                for stream in streams
            ):
                raise ValueError("invalid stream list")
        except (KeyError, AttributeError, TypeError, ValueError, InvalidOperation) as error:
            raise ProcessingError("invalid or missing video probe metadata") from error
        if expected_format not in format_names:
            raise Unsupported("decoder did not recognize the claimed video container format")
        if not duration.is_finite() or not 0 < duration <= max_seconds:
            raise ProcessingError("video duration is invalid or exceeds the limit")
        if not any(stream["codec_type"] == "video" for stream in streams):
            raise Unsupported("asset does not contain a video stream")
        return int(duration * 1000), streams

    def _read_embedded(
        self, streams: list[dict], local_input: list[str], tool_options: dict
    ) -> list[Cue]:
        subtitle_index = 0
        for stream in streams:
            if stream["codec_type"] != "subtitle":
                continue
            if stream.get("codec_name") in _TEXT_SUBTITLE_CODECS:
                data = self._runner(
                    [
                        "ffmpeg",
                        "-nostdin",
                        "-v",
                        "error",
                        *local_input,
                        "-map",
                        f"0:s:{subtitle_index}",
                        "-f",
                        "webvtt",
                        "-",
                    ],
                    output_limit=MAX_TEXT_OUTPUT,
                    **tool_options,
                )
                return _parse_subtitles(data, ".vtt")
            subtitle_index += 1
        return []

    def _read_sidecar(
        self, sidecar: AssetRef, video: AssetRef, cwd: Path, cancel: Event
    ) -> list[Cue]:
        if not isinstance(sidecar, AssetRef) or (
            sidecar.asset.record_id != video.asset.record_id
            or sidecar.local_revision != video.local_revision
        ):
            raise ProcessingError("subtitle must belong to the same record revision")
        suffix = _SUBTITLE_TYPES.get(sidecar.asset.mime)
        if suffix is None:
            raise Unsupported("sidecar subtitles require an SRT or WebVTT asset")
        if not 0 < sidecar.asset.bytes <= MAX_TEXT_OUTPUT:
            raise ProcessingError("subtitle exceeds the size limit")
        path = cwd / ("subtitle" + suffix)
        self._copy_verified(sidecar, path, cancel, MAX_TEXT_OUTPUT)
        return _parse_subtitles(path.read_bytes(), suffix)

    def _read_audio(
        self, local_input: list[str], cwd: Path, tool_options: dict, duration_ms: int
    ) -> list[Cue]:
        assert self._transcribe is not None
        name = "audio.wav"
        # Mono PCM16 at 16 kHz plus room for the WAV header.
        max_bytes = (duration_ms + 1000) * 32 + 4096
        self._runner(
            [
                "ffmpeg",
                "-nostdin",
                "-v",
                "error",
                *local_input,
                "-map",
                "0:a:0",
                "-vn",
                "-ac",
                "1",
                "-ar",
                "16000",
                "-c:a",
                "pcm_s16le",
                "-t",
                str(Decimal(duration_ms) / 1000),
                "-fs",
                str(max_bytes),
                name,
            ],
            output_limit=MIB,
            **tool_options,
        )
        path = cwd / name
        if not path.is_file() or not 0 < path.stat().st_size <= max_bytes:
            raise ProcessingError("decoder produced an invalid or oversized audio work file")
        try:
            return list(self._transcribe(path, tool_options["cancel"]))
        except ProcessingError:
            raise
        except Exception as error:
            raise ProcessingError("ASR provider failed") from error

    @staticmethod
    def _evidence(asset: AssetRef, cues: list[Cue], duration_ms: int) -> list[Evidence]:
        evidence = []
        for cue in cues:
            if not isinstance(cue, Cue) or not (
                type(cue.start_ms) is int
                and type(cue.end_ms) is int
                and 0 <= cue.start_ms < cue.end_ms <= duration_ms
                and isinstance(cue.text, str)
                and cue.text.strip()
            ):
                raise ProcessingError("subtitle or transcript cue is outside the media duration")
            evidence.append(
                Evidence(
                    asset.asset.record_id,
                    asset.local_revision,
                    cue.text,
                    start_ms=cue.start_ms,
                    end_ms=cue.end_ms,
                )
            )
        return evidence

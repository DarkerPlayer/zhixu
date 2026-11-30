from threading import Event

import pytest
from test_documents import reference

from processors import ProcessingError, Unsupported
from processors.video import VideoProcessor


def video_file(tmp_path):
    path = tmp_path / "generated.mp4"
    path.write_bytes(bytes.fromhex("000000186674797069736f6d") + b"\x00" * 12)
    return reference(path, "video/mp4")


class Runner:
    def __init__(self, streams, duration="3"):
        self.streams = streams
        self.duration = duration
        self.audio_copy = None
        self.calls = []

    def __call__(self, command, *, cwd, cancel, timeout, output_limit):
        import json

        self.calls.append(command)
        assert isinstance(cancel, Event)
        assert timeout > 0
        if command[0] == "ffprobe":
            return json.dumps(
                {
                    "format": {"format_name": "mov,mp4,m4a,3gp,3g2,mj2", "duration": self.duration},
                    "streams": [
                        {
                            "codec_type": stream,
                            "codec_name": "webvtt" if stream == "subtitle" else "synthetic",
                        }
                        for stream in self.streams
                    ],
                }
            ).encode()
        if command[-1] == "-":
            return "WEBVTT\n\n00:00:00.150 --> 00:00:01.700\n合成字幕\n".encode()
        self.audio_copy = cwd / command[-1]
        self.audio_copy.write_bytes(b"synthetic PCM")
        return b""


def test_video_uses_subtitle_offsets_and_keeps_original(tmp_path):
    asset = video_file(tmp_path)
    original = asset.path.read_bytes()
    runner = Runner(["video", "subtitle"])
    result = VideoProcessor(runner=runner).run(asset, {})
    assert result.result == "合成字幕"
    evidence = result.evidence[0]
    assert (evidence.start_ms, evidence.end_ms) == (150, 1700)
    assert result.input_sha256 == asset.asset.sha256
    assert asset.path.read_bytes() == original


def test_video_extracts_audio_and_releases_working_copy(tmp_path):
    asset = video_file(tmp_path)
    runner = Runner(["video", "audio"])

    def transcribe(path, cancel):
        assert path.read_bytes() == b"synthetic PCM"
        from processors.video import Cue

        return [Cue(250, 2100, "合成转写")]

    result = VideoProcessor(runner=runner, transcribe=transcribe).run(asset, {})
    assert result.evidence[0].start_ms == 250
    assert result.result == "合成转写"
    assert not runner.audio_copy.exists()


def test_video_without_audio_or_subtitle_is_unsupported(tmp_path):
    with pytest.raises(Unsupported, match="audio.*subtitle"):
        VideoProcessor(runner=Runner(["video"])).run(video_file(tmp_path), {})


def test_duration_rejected_before_decoding(tmp_path):
    runner = Runner(["video", "audio"], "7201")
    with pytest.raises(ProcessingError, match="duration"):
        VideoProcessor(runner=runner).run(video_file(tmp_path), {})
    assert len(runner.calls) == 1


def test_sidecar_srt_clamps_to_duration_without_touching_original(tmp_path):
    video = video_file(tmp_path)
    subtitle_path = tmp_path / "cue.srt"
    subtitle_path.write_text("1\n00:00:01,000 --> 00:00:03,500\n合成字幕\n", encoding="utf-8")
    subtitle = reference(subtitle_path, "application/x-subrip")
    with pytest.raises(ProcessingError, match="outside the media duration"):
        VideoProcessor(runner=Runner(["video"])).run(video, {"subtitle": subtitle})
    assert "合成字幕" in subtitle_path.read_text()


def test_real_video_audio_and_webvtt(tmp_path):
    import shutil
    import subprocess
    import sys
    import wave

    from processors.video import Cue

    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg or not shutil.which("ffprobe"):
        pytest.skip("local ffmpeg and ffprobe are required")
    if sys.platform != "darwin" and not (
        sys.platform.startswith("linux") and shutil.which("bwrap")
    ):
        pytest.skip("the default native runner needs macOS sandbox-exec or Linux bubblewrap")
    video_path = tmp_path / "synthetic.mp4"
    subtitle_path = tmp_path / "synthetic.vtt"
    subtitle_path.write_text(
        "WEBVTT\n\n00:00:00.100 --> 00:00:00.900\n合成字幕\n", encoding="utf-8"
    )
    subprocess.run(
        [
            ffmpeg,
            "-nostdin",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "color=s=32x32:r=10",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=440:sample_rate=16000",
            "-t",
            "1",
            "-c:v",
            "mpeg4",
            "-c:a",
            "aac",
            str(video_path),
        ],
        check=True,
        timeout=15,
        capture_output=True,
    )
    asset = reference(video_path, "video/mp4")

    def verify_audio(path, cancel):
        assert not cancel.is_set()
        with wave.open(str(path)) as source:
            assert source.getnchannels() == 1
            assert source.getframerate() == 16000
            assert source.getnframes() > 12000
        # A deterministic test provider verifies the ASR hand-off.
        return [Cue(100, 900, "测试提供器")]

    processor = VideoProcessor(transcribe=verify_audio, model_profile="fixture-provider")
    assert processor.run(asset, {}).result == "测试提供器"
    result = processor.run(asset, {"subtitle": reference(subtitle_path, "text/vtt")})
    assert result.result == "合成字幕"
    assert result.evidence[0].end_ms == 900


def test_processor_cancel_propagates_and_removes_staging_directory(tmp_path):
    from concurrent.futures import ThreadPoolExecutor

    from processors import Cancelled

    resource = video_file(tmp_path)
    running = Event()
    input_copy = None

    def runner(command, *, cwd, cancel, timeout, output_limit):
        nonlocal input_copy
        input_copy = cwd / "input.mp4"
        assert input_copy.read_bytes() == resource.path.read_bytes()
        running.set()
        assert cancel.wait(3)
        raise Cancelled("fixture runner cancelled")

    processor = VideoProcessor(runner=runner)
    with ThreadPoolExecutor() as pool:
        operation = pool.submit(processor.run, resource, {"job_id": "fixture"})
        assert running.wait(2)
        assert processor.cancel("fixture")
        with pytest.raises(Cancelled):
            operation.result(timeout=3)
    assert resource.path.exists()
    assert not input_copy.exists()
    assert not processor.cancel("fixture")


def test_video_input_digest_identifies_exact_sidecar_bytes(tmp_path):
    asset = video_file(tmp_path)
    subtitle_path = tmp_path / "subtitles.vtt"
    processor = VideoProcessor(runner=Runner(["video"]))
    subtitle_path.write_text("WEBVTT\n\n00:00:00.100 --> 00:00:00.900\nFirst\n")
    first = reference(subtitle_path, "text/vtt")
    result = processor.run(asset, {"subtitle": first})
    assert processor.run(asset, {"subtitle": first}).input_sha256 == result.input_sha256
    subtitle_path.write_text("WEBVTT\n\n00:00:00.100 --> 00:00:00.900\nSecond\n")
    replacement = processor.run(asset, {"subtitle": reference(subtitle_path, "text/vtt")})
    assert replacement.input_sha256 != result.input_sha256
    assert result.input_sha256 != asset.asset.sha256


def test_video_rejects_empty_asr_result(tmp_path):
    runner = Runner(["video", "audio"])
    processor = VideoProcessor(runner=runner, transcribe=lambda path, cancel: iter([]))
    with pytest.raises(ProcessingError, match="no.*cue"):
        processor.run(video_file(tmp_path), {})
    assert not runner.audio_copy.exists()

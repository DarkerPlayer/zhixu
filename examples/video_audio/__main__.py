import json
import subprocess
from dataclasses import asdict
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from uuid import uuid4
from wave import open as open_wave

from zhixu_core import Asset

from processors import AssetRef
from processors.video import Cue, VideoProcessor


def asset(path: Path, record_id: str, mime: str) -> AssetRef:
    data = path.read_bytes()
    return AssetRef(
        Asset(sha256(data).hexdigest(), record_id, mime, len(data), path.name),
        path,
        local_revision=1,
    )


def fixture_provider(path: Path, cancelled: Event) -> list[Cue]:
    with open_wave(str(path)) as audio:
        if cancelled.is_set() or audio.getframerate() != 16_000 or audio.getnframes() == 0:
            raise RuntimeError("audio hand-off failed")
    return [Cue(100, 900, "音频接口测试标记（合成正弦波）")]


def main() -> None:
    with TemporaryDirectory(prefix="zhixu-video-example-") as directory:
        work = Path(directory)
        video = work / "synthetic.mp4"
        subtitle = work / "synthetic.vtt"
        subprocess.run(
            [
                "ffmpeg",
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
                str(video),
            ],
            capture_output=True,
            check=True,
            timeout=15,
        )
        subtitle.write_text("WEBVTT\n\n00:00:00.100 --> 00:00:00.900\n合成字幕\n", encoding="utf-8")
        record_id = str(uuid4())
        original = asset(video, record_id, "video/mp4")
        subtitles = VideoProcessor().run(
            original, {"subtitle": asset(subtitle, record_id, "text/vtt")}
        )
        audio = VideoProcessor(
            transcribe=fixture_provider, model_profile="synthetic-fixture-provider"
        ).run(original, {})
        if asset(video, record_id, "video/mp4").asset.sha256 != original.asset.sha256:
            raise RuntimeError("original changed during processing")
        for result in (subtitles, audio):
            print(json.dumps(asdict(result), ensure_ascii=False, default=str))


if __name__ == "__main__":
    main()

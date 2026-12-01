"""Run the installed CLI against real, locally synthesized media."""

import csv
import hashlib
import json
import os
import subprocess
import sys
import wave
from pathlib import Path

import pytest
from PIL import Image

EXAMPLE = Path(__file__).resolve().parents[1] / "examples/sample-event"


def call(*args, error=None):
    result = subprocess.run([str(arg) for arg in args], capture_output=True, encoding="utf-8")
    if error is None:
        assert result.returncode == 0, result.stderr
    else:
        assert result.returncode != 0 and error.lower() in result.stderr.lower(), result.stderr
    return result.stdout


def cli(*args, **kwargs):
    return call(sys.executable, "-m", "batch_shorts_pipeline", *args, **kwargs)


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def initial_files(root):
    return {
        p.name: (hashlib.sha256(p.read_bytes()).hexdigest(), p.stat().st_mtime_ns)
        for p in root.iterdir()
    }


@pytest.fixture
def demo(tmp_path):
    root = tmp_path / "样片 [A] O'Brien"
    call(sys.executable, EXAMPLE / "make_demo.py", root)
    return root


def test_ffmpeg_end_to_end(demo):
    runs = demo / "runs"
    raw = demo / "footage"
    # Relative manifest paths and absolute ffprobe output must survive native code pages.
    original_name = "footage/lights.mp4"
    new_name = "footage/灯光 [A].mp4"
    (demo / original_name).rename(demo / new_name)
    plan = read(demo / "shots.json")
    plan["shots"][0]["source"] = new_name
    (demo / "shots.json").write_text(json.dumps(plan, ensure_ascii=False), encoding="utf-8-sig")
    script = read(demo / "script.json")
    timing = read(demo / "timing.json")
    script["items"][0]["text"] = timing["expected"] = "灯亮了。Doors open."
    timing["word_timestamps"][:2] = [{"word": "灯亮了", "start": 0.0, "end": 0.72}]
    (demo / "script.json").write_text(json.dumps(script, ensure_ascii=False), encoding="utf-8")
    (demo / "timing.json").write_text(json.dumps(timing, ensure_ascii=False), encoding="utf-8-sig")
    font = os.environ.get("BSP_TEST_FONT")
    (raw / "bad.mov").write_bytes(b"not a movie")
    snapshot = initial_files(raw)
    cli("prepare", "--source", raw, "--output", raw / "run", error="separate")
    cli(
        "prepare",
        "--source",
        raw,
        "--output",
        runs / "inventory",
        "--sampling",
        "uniform",
        "--samples",
        2,
        *(["--font", font] if font else []),
    )
    prep = runs / "inventory"
    assert len(read(prep / "inventory.json")) == 3
    with (prep / "inventory.csv").open(encoding="utf-8-sig", newline="") as f:
        assert "灯光 [A].mp4" in {row["relative_path"] for row in csv.DictReader(f)}
    info = json.loads(
        call("ffprobe", "-v", "error", "-show_format", "-of", "json", demo / new_name)
    )
    assert Path(info["format"]["filename"]) == demo / new_name
    assert [e["stage"] for e in read(prep / "errors.json")] == ["probe"]
    frames = read(prep / "frames.json")
    assert len(frames) == 4 and all(Path(r["path"]).exists() for r in frames)
    assert sorted({r["time_seconds"] for r in frames}) == [1, 2]
    sheet = read(prep / "contact_sheets.json")[0]
    with Image.open(prep / sheet["sheet"]) as image:
        image.verify()
    assert sheet["frame_ids"] == [r["id"] for r in frames]
    cli("prepare", "--source", raw, "--output", prep, error="exists")
    cli(
        "tempo",
        "--input",
        demo / "script.json",
        "--audio-dir",
        demo / "narration",
        "--speed",
        1.25,
        "--output",
        runs / "tempo",
    )
    audio = runs / "tempo/01.wav"
    with wave.open(str(audio)) as wav:
        assert wav.getframerate() == 24000
        assert 1.85 < wav.getnframes() / wav.getframerate() < 2.0
    assert len(read(runs / "tempo/tempo-record.json")["items"]) == 2
    cli(
        "subtitle",
        "--input",
        demo / "timing.json",
        "--audio",
        audio,
        "--output",
        runs / "captions",
        "--width",
        360,
        "--height",
        640,
        "--font-size",
        25,
        "--margin-bottom",
        65,
        *(["--font", "Noto Sans CJK SC"] if font else []),
    )
    assert [c["text"] for c in read(runs / "captions/01.json")["cues"]] == [
        "灯亮了",
        "Doors open",
    ]
    if font:
        # libass can silently finish with empty glyphs. Check the native font provider, too.
        result = subprocess.run(
            [
                "ffmpeg",
                "-nostdin",
                "-v",
                "verbose",
                "-f",
                "lavfi",
                "-i",
                "color=s=360x640",
                "-vf",
                "ass=01.ass",
                "-frames:v",
                "1",
                "-f",
                "null",
                "-",
            ],
            cwd=runs / "captions",
            check=True,
            capture_output=True,
            encoding="utf-8",
        )
        selected = [
            line.partition("->")[2]
            for line in result.stderr.splitlines()
            if "fontselect:" in line and "->" in line
        ]
        assert any("noto" in face.lower() for face in selected), result.stderr
        assert "failed to find any fallback" not in result.stderr.lower(), result.stderr
    # Exercise a real per-shot lookup table as well as crop, fit, ASS and music looping.
    lut = demo / "grades" / "soft 'look'.cube"
    lut.parent.mkdir()
    lut.write_text(
        "LUT_3D_SIZE 2\n"
        + "\n".join(f"{r} {g} {b}" for b in (0, 1) for g in (0, 1) for r in (0, 1))
        + "\n"
    )
    plan = read(demo / "shots.json")
    plan["shots"][0]["lut"] = str(lut.relative_to(demo))
    manifest = demo / "shots.json"
    manifest.write_text(json.dumps(plan, ensure_ascii=False), encoding="utf-8-sig")
    cli("render", manifest, "--output", raw / "renders", error="separate")
    cli("render", manifest, "--output", runs / "review")
    output = runs / "review/01.mp4"
    probe = json.loads(call("ffprobe", "-v", "error", "-show_streams", "-of", "json", output))
    video, sound = probe["streams"]
    assert (
        video["codec_name"],
        video["width"],
        video["height"],
        video["avg_frame_rate"],
        video["pix_fmt"],
        int(video["nb_frames"]),
    ) == ("h264", 360, 640, "25/1", "yuv420p", 60)
    assert (sound["codec_name"], sound["sample_rate"], sound["channels"]) == ("aac", "48000", 2)
    assert abs(float(sound["duration"]) - 2.4) < 0.025
    call(
        "ffmpeg", "-nostdin", "-v", "error", "-xerror", "-i", output, "-map", "0", "-f", "null", "-"
    )
    record = read(runs / "review/render-record.json")
    assert record["full_decode"] == "passed"
    assert record["sha256"] == hashlib.sha256(output.read_bytes()).hexdigest()
    cli("render", manifest, "--output", runs / "review", error="exists")
    assert initial_files(raw) == snapshot
    original = read(demo / "script.json")
    original["items"][0]["text"] = "Updated copy."
    (demo / "script.json").write_text(json.dumps(original))
    cli("render", manifest, "--output", runs / "rev2", error="revision mismatch")
    cli(
        "tempo",
        "--input",
        demo / "script.json",
        "--audio-dir",
        runs / "tempo",
        "--speed",
        1,
        "--output",
        runs / "mismatch",
        error="revision mismatch",
    )


def test_narration_cannot_overrun_or_loop(demo):
    manifest = demo / "shots.json"
    plan = read(manifest)
    plan.pop("subtitles")
    plan.pop("music")
    plan["shots"] = [dict(plan["shots"][0], duration=0.5)]
    plan["voice"] = "narration/01.wav"
    manifest.write_text(json.dumps(plan, ensure_ascii=False), encoding="utf-8-sig")
    cli("render", manifest, "--output", demo / "out", error="Narration exceeds")
    assert not (demo / "out").exists()
    plan["voice"] = {"source": plan["voice"], "loop": True}
    manifest.write_text(json.dumps(plan, ensure_ascii=False), encoding="utf-8-sig")
    cli("render", manifest, "--output", demo / "out", error="Only music can loop")


def test_timing_and_caption_fingerprints(demo):
    run = demo / "runs"
    raw = demo / "narration/01.wav"
    cli(
        "tempo",
        "--file",
        raw,
        "--id",
        "01",
        "--text",
        "Lights on. Doors open.",
        "--speed",
        1.25,
        "--output",
        run / "tempo",
    )
    audio = run / "tempo/01.wav"
    times = read(demo / "timing.json")
    times.update(audio=str(audio), audio_sha256=hashlib.sha256(audio.read_bytes()).hexdigest())
    (demo / "words.json").write_text(json.dumps(times))
    cli(
        "subtitle",
        "--input",
        demo / "words.json",
        "--audio",
        raw,
        "--output",
        run / "bad-audio",
        error="fingerprint mismatch",
    )
    cli(
        "subtitle",
        "--input",
        demo / "words.json",
        "--output",
        run / "captions",
        "--width",
        360,
        "--height",
        640,
        "--font-size",
        25,
    )
    captions = run / "captions/01.ass"
    captions.write_text(
        captions.read_text(encoding="utf-8").replace("Lights on", "Rewritten"), encoding="utf-8"
    )
    cli("render", demo / "shots.json", "--output", run / "bad-captions", error="ASS fingerprint")
    assert not (run / "bad-captions").exists()

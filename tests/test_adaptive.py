"""Shot-aware preparation against a short, variable-frame-rate source."""

import pytest
from PIL import Image

from batch_shorts_pipeline import media
from batch_shorts_pipeline.cli import parser
from batch_shorts_pipeline.common import digest, read_json, run


@pytest.fixture
def clip(tmp_path):
    source = tmp_path / "read only"
    source.mkdir()
    # Blue appears for only 200 ms, before any of the three uniform samples.
    # Dropping half the frames in the middle gives a real change in cadence.
    base = tmp_path / "base.mp4"
    run(
        "ffmpeg",
        "-nostdin",
        "-v",
        "error",
        "-f",
        "lavfi",
        "-i",
        "color=red:s=160x90:r=20:d=6,"
        "drawbox=color=blue:t=fill:enable='between(t,0.65,0.84)',"
        "select='if(between(t,1,3),not(mod(n,2)),1)'",
        "-fps_mode",
        "vfr",
        "-c:v",
        "libx264",
        base,
    )
    # FFmpeg 7 dropped the legacy rotation tag when copying streams.
    rotate = (
        ["-display_rotation", "90", "-i", base]
        if "-display_rotation" in run("ffmpeg", "-hide_banner", "-h", "full")
        else ["-i", base, "-metadata:s:v:0", "rotate=90"]
    )
    run("ffmpeg", "-nostdin", "-v", "error", *rotate, "-c", "copy", source / "vertical.mp4")
    return parser().parse_args(
        [
            "prepare",
            "--source",
            str(source),
            "--output",
            str(tmp_path / "run"),
            "--sampling",
            "adaptive",
            "--samples",
            "3",
        ]
    )


def test_short_insert_and_rotated_frame(clip):
    raw = clip.source / "vertical.mp4"
    before = digest(raw), raw.stat().st_mtime_ns
    media.prepare(clip)
    assert (digest(raw), raw.stat().st_mtime_ns) == before
    assert read_json(clip.output / "errors.json") == []
    collection = read_json(clip.output / "collection.json")
    assert collection["sampling"] == "adaptive" and collection["samples"] == 3
    frames = read_json(clip.output / "frames.json")
    assert len(frames) == 3
    assert [f["id"] for f in frames] == ["000001_01", "000001_02", "000001_03"]
    assert [f["shot_start_seconds"] for f in frames] == pytest.approx([0, 0.65, 0.85])
    for frame in frames:
        assert frame["shot_start_seconds"] <= frame["time_seconds"] < frame["shot_end_seconds"]
        image = clip.output / frame["image"]
        assert digest(image) == frame["sha256"]
        with Image.open(image) as thumb:
            assert thumb.height > thumb.width
            red, _, blue = thumb.getpixel((10, 10))
            assert (blue > red) == (frame is frames[1])

    # Compare the same clip at the same budget against the original sampler.
    clip.output = clip.output.with_name("uniform")
    clip.sampling = "uniform"
    media.prepare(clip)
    baseline = read_json(clip.output / "frames.json")
    assert [f["time_seconds"] for f in baseline] == [1.5, 3, 4.5]
    for frame in baseline:
        with Image.open(clip.output / frame["image"]) as thumb:
            red, _, blue = thumb.getpixel((10, 10))
            assert red > blue


def test_scan_failure_is_local_and_visible(clip, monkeypatch):
    def fail(*args):
        raise ValueError("missing metadata filter")

    monkeypatch.setattr(media, "_scan_shots", fail)
    clip.samples = 2
    media.prepare(clip)
    (error,) = read_json(clip.output / "errors.json")
    assert error["stage"] == "scene_scan" and error["fallback"] == "uniform"
    frames = read_json(clip.output / "frames.json")
    assert [f["time_seconds"] for f in frames] == [2, 4]
    assert all("shot_start_seconds" not in f for f in frames)


@pytest.mark.parametrize(
    "sampling, requested, actual",
    [("representative", [0.5], [0.6]), ("uniform", [1 / 3, 2 / 3], [0.4, 0.8])],
)
def test_frame_times_use_source_relative_decoded_pts(tmp_path, sampling, requested, actual):
    source = tmp_path / "footage"
    source.mkdir()
    run(
        "ffmpeg",
        "-nostdin",
        "-v",
        "error",
        "-f",
        "lavfi",
        "-i",
        "color=red:s=144x90:r=5:d=1",
        "-c:v",
        "libx264",
        "-output_ts_offset",
        "9",
        source / "offset.mp4",
    )
    args = parser().parse_args(
        [
            "prepare",
            "--source",
            str(source),
            "--output",
            str(tmp_path / "run"),
            "--sampling",
            sampling,
            "--samples",
            "2",
        ]
    )
    media.prepare(args)
    frames = read_json(args.output / "frames.json")
    assert [f["time_seconds"] for f in frames] == actual
    assert [f["requested_time_seconds"] for f in frames] == requested


def test_slot_limit_and_temporal_coverage():
    continuous = media._Shot(0, 10, [i / 10 for i in range(100)], 0)
    assert [t for t, _ in media._adaptive_samples([continuous], 4)] == [2, 4, 6, 8]
    sparse = media._Shot(0, 2, [0, 1], 0)
    assert [t for t, _ in media._adaptive_samples([sparse], 30)] == [0, 1]
    shots = [
        media._Shot(0, 1, [0], 1),
        media._Shot(1, 1.2, [1], 2),
        media._Shot(1.2, 9, [1.2, 5], 1),
    ]
    assert [t for t, _ in media._adaptive_samples(shots, 1)] == [1]
    assert [t for t, _ in media._adaptive_samples(shots, 2)] == [1, 5]


def test_representative_default_and_adaptive_limits(tmp_path):
    args = parser().parse_args(["prepare", "--source", str(tmp_path), "--output", "unused"])
    assert args.sampling == "representative"
    args.sampling = "adaptive"
    for count in (0, 31):
        args.samples = count
        with pytest.raises(ValueError, match="1–30"):
            media.prepare(args)

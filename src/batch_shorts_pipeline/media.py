"""Inventory read-only footage and make time-labelled contact sheets."""

import csv
import re
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path

from .common import digest, duration, extra_roots, new_run, probe, run, save, stream

VIDEO = {".mp4", ".mov", ".mxf", ".avi", ".mkv", ".m4v", ".webm", ".mts", ".m2ts"}
SCENE_THRESHOLD = 0.25
ANCHORS_PER_SAMPLE = 8
MAX_ANCHOR_STEP = 0.5
FIELDS = (
    "relative_path",
    "path",
    "folder",
    "size",
    "mtime_ns",
    "duration_seconds",
    "width",
    "height",
    "fps",
    "video_codec",
    "audio_codec",
    "rotation",
    "error",
)


def sources(root):
    return sorted(p for p in root.rglob("*") if p.suffix.lower() in VIDEO and p.is_file())


def snapshot(root, paths):
    entries = []
    for path in paths:
        stat = path.stat()
        entries.append(
            {
                "relative_path": path.relative_to(root).as_posix(),
                "path": str(path.resolve()),
                "size": stat.st_size,
                "mtime_ns": stat.st_mtime_ns,
            }
        )
    return entries


@dataclass
class _Shot:
    start: float
    end: float
    times: list[float]
    contrast: float

    @property
    def center(self):
        return (self.start + self.end) / 2


def _scan_shots(path, index, length, count):
    # Keep presentation times rather than deriving them from average FPS. FFmpeg
    # autorotates here and during JPEG extraction. Only cuts and sparse timeline
    # anchors leave the decoder, even when the source has a high frame rate.
    # In longer videos retain interior frames of short shots, too.
    step = min(MAX_ANCHOR_STEP, length / (ANCHORS_PER_SAMPLE * count))
    report = run(
        "ffmpeg",
        "-nostdin",
        "-v",
        "error",
        "-i",
        path,
        "-map",
        f"0:{index}",
        "-vf",
        "settb=AVTB,scale=64:36:flags=fast_bilinear,format=rgb24,"
        f"select='gte(scene,{SCENE_THRESHOLD})+isnan(prev_selected_t)"
        f"+gte(t-prev_selected_t,{step:.9f})',metadata=print:key=lavfi.scene_score:file=-",
        "-f",
        "null",
        "-",
    )
    shots = []
    for pts, value in re.findall(r"\bpts:\s*(-?\d+).*\nlavfi\.scene_score=([\d.]+)", report):
        t, score = int(pts) / 1_000_000, float(value)
        if not 0 <= t < length or (shots and t <= shots[-1].times[-1]):
            continue
        if not shots or score >= SCENE_THRESHOLD:
            if shots:
                shots[-1].end = t
                shots[-1].contrast += score
            shots.append(_Shot(t, length, [], score))
        shots[-1].times.append(t)
    if not shots:
        raise ValueError("Scene scan returned no usable timestamps")
    return shots


def _adaptive_samples(shots, count):
    # Give each shot a chance before repeating one. Under a tight budget,
    # favor strong transitions on both sides and spread picks across the clip.
    slots = {}

    def priority(i):
        shot = shots[i]
        if i in slots:
            return (0, (shot.end - shot.start) / (slots[i] + 1))
        gap = min((abs(shot.center - shots[j].center) for j in slots), default=1)
        return (1, gap * (1 + shot.contrast), shot.end - shot.start)

    for _ in range(count):
        candidates = (i for i, s in enumerate(shots) if slots.get(i, 0) < len(s.times))
        best = max(candidates, key=priority, default=None)
        if best is None:
            break
        slots[best] = slots.get(best, 0) + 1

    samples = []
    for i, n in slots.items():
        shot = shots[i]
        times = shot.times.copy()
        for j in range(1, n + 1):
            target = shot.start + (shot.end - shot.start) * j / (n + 1)
            t = min(times, key=lambda x: abs(x - target))
            times.remove(t)
            samples.append((t, {"shot_start_seconds": shot.start, "shot_end_seconds": shot.end}))
    return sorted(samples)


def sheets(output, frames, font_path):
    from PIL import Image, ImageDraw, ImageFont

    font = ImageFont.truetype(str(font_path), 13) if font_path else ImageFont.load_default(size=13)
    groups = defaultdict(list)
    for frame in frames:
        groups[frame["folder"]].append(frame)
    directory = output / "contact_sheets"
    directory.mkdir()
    index = []
    for group, (folder, rows) in enumerate(groups.items(), 1):
        for first in range(0, len(rows), 24):
            page = rows[first : first + 24]
            sheet = Image.new("RGB", (1024, 178 * ((len(page) + 3) // 4)), "#151515")
            draw = ImageDraw.Draw(sheet)
            for slot, row in enumerate(page):
                x, y = (slot % 4) * 256, (slot // 4) * 178
                with Image.open(output / row["image"]) as image:
                    image.thumbnail((256, 144))
                    sheet.paste(
                        image, (x + (256 - image.width) // 2, y + (144 - image.height) // 2)
                    )
                draw.text(
                    (x + 3, y + 145),
                    f"{row['id']} {Path(row['relative_path']).stem[:16]}",
                    font=font,
                )
                draw.text(
                    (x + 3, y + 160),
                    f"{row['time_seconds']:.2f}s / {row['duration_seconds']:.2f}s",
                    font=font,
                )
            target = directory / f"{group:03}_{first // 24 + 1:03}.jpg"
            sheet.save(target, quality=87)
            index.append(
                {
                    "sheet": target.relative_to(output).as_posix(),
                    "folder": folder,
                    "frame_ids": [r["id"] for r in page],
                }
            )
    save(output / "contact_sheets.json", index)


def prepare(args):
    root = args.source.expanduser().resolve(strict=True)
    if not root.is_dir() or not 1 <= args.samples <= 30:
        raise ValueError("Choose a source directory and 1–30 samples.")
    paths = sources(root)
    if not paths:
        raise ValueError("No supported video files in source directory.")
    before = snapshot(root, paths)
    protected = {root, *(p.resolve().parent for p in paths), *extra_roots(args)}
    with new_run(args.output, protected) as output:
        (output / "frames").mkdir()
        frames, inventory, errors = [], [], []
        for i, entry in enumerate(before, 1):
            path = Path(entry["path"])
            folder = str(Path(entry["relative_path"]).parent)
            row = dict(entry, folder=folder, error="")
            inventory.append(row)
            try:
                info = probe(path)
                video = stream(info, "video")
                length = duration(info, video)
                audio = next((s for s in info["streams"] if s.get("codec_type") == "audio"), {})
                rotation = next(
                    (s["rotation"] for s in video.get("side_data_list", []) if "rotation" in s),
                    video.get("tags", {}).get("rotate", 0),
                )
                row.update(
                    duration_seconds=length,
                    width=video["width"],
                    height=video["height"],
                    fps=video.get("avg_frame_rate"),
                    video_codec=video.get("codec_name"),
                    audio_codec=audio.get("codec_name"),
                    rotation=rotation,
                )
            except (ValueError, KeyError) as exc:
                row["error"] = str(exc)
                errors.append({"path": str(path), "stage": "probe", "error": str(exc)})
                continue
            if args.sampling == "representative":
                samples = [(min(length / 2, 6), {})]
            else:
                samples = [
                    (length * j / (args.samples + 1), {}) for j in range(1, args.samples + 1)
                ]
            if args.sampling == "adaptive":
                try:
                    shots = _scan_shots(path, video["index"], length, args.samples)
                    samples = _adaptive_samples(shots, args.samples)
                except ValueError as exc:
                    errors.append(
                        {
                            "path": str(path),
                            "stage": "scene_scan",
                            "error": str(exc),
                            "fallback": "uniform",
                        }
                    )
            for j, (t, fields) in enumerate(samples, 1):
                ident = f"{i:06}_{j:02}"
                image = Path("frames") / (ident + ".jpg")
                target = output / image
                try:
                    # Preserve the decoded PTS relative to the source start. A seek
                    # between frames may return an image from beyond a shot's end.
                    report = run(
                        "ffmpeg",
                        "-nostdin",
                        "-v",
                        "error",
                        "-n",
                        "-ss",
                        f"{t:.6f}",
                        "-copyts",
                        "-start_at_zero",
                        "-i",
                        path,
                        "-map",
                        f"0:{video['index']}",
                        "-frames:v",
                        "1",
                        "-vf",
                        "settb=AVTB,metadata=mode=add:key=bsp:value=1,"
                        "metadata=print:key=bsp:file=-,scale=512:-2",
                        "-q:v",
                        "3",
                        target,
                    )
                    if not target.is_file() or not target.stat().st_size:
                        raise ValueError("No frame at the requested time")
                    stamp = re.search(r"\bpts:\s*(-?\d+)", report)
                    if not stamp:
                        raise ValueError("Missing decoded frame timestamp")
                    actual = int(stamp[1]) / 1_000_000
                    if actual != t:
                        fields["requested_time_seconds"] = t
                    if "shot_start_seconds" in fields and not (
                        fields["shot_start_seconds"] <= actual < fields["shot_end_seconds"]
                    ):
                        raise ValueError("Decoded frame outside the detected shot")
                    frames.append(
                        dict(
                            entry,
                            id=ident,
                            image=image.as_posix(),
                            sha256=digest(target),
                            folder=folder,
                            time_seconds=actual,
                            duration_seconds=length,
                            **fields,
                        )
                    )
                except ValueError as exc:
                    target.unlink(missing_ok=True)
                    errors.append(
                        {"path": str(path), "stage": "frame", "time_seconds": t, "error": str(exc)}
                    )
        save(output / "inventory.json", inventory)
        with (output / "inventory.csv").open("w", newline="", encoding="utf-8-sig") as f:
            writer = csv.DictWriter(f, fieldnames=FIELDS)
            writer.writeheader()
            writer.writerows(inventory)
        save(output / "frames.json", frames)
        save(output / "errors.json", errors)
        sheets(output, frames, args.font)
        if not frames:
            raise ValueError(f"No usable frames. Inspect {output / 'errors.json'}")
        if before != snapshot(root, sources(root)):
            raise ValueError("Source files changed during prepare.")
        collection = {
            "source": str(root),
            "sources": before,
            "sampling": args.sampling,
            "samples": args.samples,
        }
        if args.sampling == "adaptive":
            collection["adaptive"] = {
                "version": 1,
                "scene_threshold": SCENE_THRESHOLD,
                "anchors_per_sample": ANCHORS_PER_SAMPLE,
                "max_anchor_step_seconds": MAX_ANCHOR_STEP,
            }
        save(output / "collection.json", collection)
    print(f"{len(inventory)} files, {len(frames)} frames, {len(errors)} errors: {output}")

"""Render an explicit shot list at playback speed, then decode the entire output."""

import errno
import math
import shutil
from fractions import Fraction
from pathlib import Path
from tempfile import TemporaryDirectory

from .common import (
    check_id,
    complete,
    digest,
    duration,
    extra_roots,
    narration_ledger,
    narration_text,
    new_run,
    probe,
    read_json,
    run,
    save,
    script_items,
    stream,
)


def number(value, name):
    if isinstance(value, bool):
        raise TypeError(f"{name} must be numeric")
    try:
        result = float(value)
    except (ValueError, TypeError) as exc:
        raise ValueError(f"{name} must be numeric") from exc
    if not math.isfinite(result):
        raise ValueError(f"{name} must be finite")
    return result


def asset(base, name):
    if not isinstance(name, str) or not name:
        raise ValueError("Missing asset path.")
    path = (base / Path(name).expanduser()).resolve(strict=True)
    if not path.is_file():
        raise ValueError(f"Expected a file: {path}")
    complete(path.parent)
    return path


def audio_spec(base, value, kind):
    if value is None:
        return None
    spec = {"source": value} if isinstance(value, str) else value
    if not isinstance(spec, dict):
        raise TypeError(f"Invalid {kind} specification")
    path = asset(base, spec.get("source"))
    info = probe(path)
    entry = stream(info, "audio")
    loop = spec.get("loop", False)
    if not isinstance(loop, bool) or (kind == "voice" and loop):
        raise ValueError("Only music can loop; use true or false.")
    return {
        "path": path,
        "index": entry["index"],
        "duration": duration(info, entry),
        "gain": number(spec.get("gain_db", 0), "gain_db"),
        "loop": loop,
    }


def shot_list(base, values, fps):
    shots = []
    endpoint = Fraction(0)
    frames = 0
    for shot in values:
        if not isinstance(shot, dict):
            raise TypeError("Each shot must be an object.")
        path = asset(base, shot.get("source"))
        info = probe(path)
        video = stream(info, "video")
        start = number(shot.get("start", 0), "start")
        length = number(shot.get("duration"), "duration")
        if start < 0 or length <= 0 or start + length > duration(info, video) + 0.000001:
            raise ValueError(f"Shot outside source duration: {path.name}")
        mode = shot.get("display", "crop")
        center = number(shot.get("center", 0.5), "center")
        if mode not in ("crop", "fit") or not 0 <= center <= 1:
            raise ValueError("Use crop or fit and a center between 0 and 1.")
        lut = asset(base, shot["lut"]) if shot.get("lut") else None
        if lut and lut.suffix.lower() != ".cube":
            raise ValueError("LUTs must be .cube files.")
        endpoint += Fraction(str(length))
        next_frame = math.ceil(endpoint * fps)
        if next_frame == frames:
            raise ValueError("A shot occupies less than one output frame.")
        shots.append(
            {
                "path": path,
                "index": video["index"],
                "start": start,
                "length": length,
                "frames": next_frame - frames,
                "mode": mode,
                "center": center,
                "lut": lut,
            }
        )
        frames = next_frame
    return shots, frames, float(endpoint)


def caption_input(base, value, voice, expected, ident, size):
    if value is None:
        return None
    external = isinstance(value, dict)
    path = asset(base, value["source"] if external else value)
    if path.suffix.lower() != ".ass":
        raise ValueError("Subtitles must use ASS.")
    if external:
        bound = value.get("audio_sha256")
    else:
        report = read_json(path.with_suffix(".json"))
        if report["ass_sha256"] != digest(path) or (report["width"], report["height"]) != size:
            raise ValueError("ASS fingerprint or canvas mismatch.")
        if (expected is not None and report["expected"] != expected) or (
            ident and report["id"] != ident
        ):
            raise ValueError("Script and subtitle revision mismatch.")
        bound = report.get("audio_sha256")
    if voice and bound != digest(voice["path"]):
        raise ValueError("Subtitles require the matching final narration fingerprint.")
    return path


def video_graph(shots, width, height, fps, work):
    graph = []
    for i, shot in enumerate(shots):
        # Timestamp resets remove source offsets. Cumulative frame boundaries avoid
        # accumulating one rounding error per cut on fractional-length timelines.
        chain = f"[{i}:{shot['index']}]setpts=PTS-STARTPTS,fps={fps}:round=up,setsar=1"
        if shot["lut"]:
            name = f"grade{i}.cube"
            shutil.copyfile(shot["lut"], work / name)
            chain += f",lut3d=file={name}:interp=tetrahedral"
        chain += f",tpad=stop_mode=clone:stop_duration=1,trim=end_frame={shot['frames']},setpts=PTS-STARTPTS"
        fill = f"scale={width}:{height}:force_original_aspect_ratio=increase"
        if shot["mode"] == "crop":
            x = f"max(0,min(iw-ow,iw*{shot['center']}-ow/2))"
            graph.append(
                chain + f",{fill},crop={width}:{height}:x='{x}':y='(ih-oh)/2',setsar=1[v{i}]"
            )
        else:
            graph.append(chain + f",split[bg{i}][fg{i}]")
            radius = min(20, width // 4, height // 4)
            graph.append(
                f"[bg{i}]{fill},crop={width}:{height},boxblur={radius}:2,eq=brightness=-0.18[blur{i}]"
            )
            graph.append(
                f"[fg{i}]scale={width}:{height}:force_original_aspect_ratio=decrease[front{i}]"
            )
            graph.append(f"[blur{i}][front{i}]overlay=(W-w)/2:(H-h)/2:shortest=1,setsar=1[v{i}]")
    graph.append(
        "".join(f"[v{i}]" for i in range(len(shots))) + f"concat=n={len(shots)}:v=1:a=0[cut]"
    )
    return graph


def encode(shots, audio, captions, size, fps, length, target, work):
    width, height = size
    args = ["ffmpeg", "-nostdin", "-v", "error", "-xerror", "-n", "-filter_complex_threads", "2"]
    for shot in shots:
        args.extend(["-ss", shot["start"], "-t", shot["length"], "-i", shot["path"]])
    for spec in audio:
        if spec["loop"]:
            args.extend(["-stream_loop", "-1"])
        args.extend(["-i", spec["path"]])
    graph = video_graph(shots, width, height, fps, work)
    if captions:
        shutil.copyfile(captions, work / "captions.ass")
    graph.append("[cut]ass=filename=captions.ass[vout]" if captions else "[cut]null[vout]")
    for j, spec in enumerate(audio):
        graph.append(
            f"[{len(shots) + j}:{spec['index']}]aresample=48000,"
            f"aformat=sample_fmts=fltp:channel_layouts=stereo,volume={spec['gain']}dB,"
            f"apad,atrim=duration={length:.9f},asetpts=PTS-STARTPTS[a{j}]"
        )
    if len(audio) == 2:
        graph.append(
            "[a0][a1]amix=inputs=2:duration=first:normalize=0,alimiter=limit=0.95:latency=1[mix]"
        )
    args.extend(["-filter_complex", ";".join(graph), "-map", "[vout]"])
    if audio:
        args.extend(["-map", "[mix]" if len(audio) == 2 else "[a0]", "-c:a", "aac", "-b:a", "192k"])
    else:
        args.append("-an")
    run(
        *args,
        # concat uses a microsecond time base; give the muxer the final frame duration.
        "-r",
        str(fps),
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-crf",
        "20",
        "-pix_fmt",
        "yuv420p",
        "-movflags",
        "+faststart",
        target,
        cwd=work,
    )


def publish(video, target):
    try:
        target.hardlink_to(video)
    except OSError as exc:
        # FAT/exFAT volumes cannot publish with a hard link. Keep no-clobber semantics.
        if exc.errno not in (errno.EPERM, errno.ENOTSUP, errno.ENOSYS) and getattr(
            exc, "winerror", None
        ) not in (1, 50):
            raise
        with video.open("rb") as src, target.open("xb") as dst:
            shutil.copyfileobj(src, dst)


def render(args):
    manifest = args.manifest.resolve(strict=True)
    base = manifest.parent
    data = read_json(manifest)
    if not isinstance(data, dict) or not isinstance(data.get("shots"), list) or not data["shots"]:
        raise ValueError("Manifest requires a nonempty shots array.")
    size = (data.get("width", 720), data.get("height", 1280))
    if any(type(n) is not int or n < 2 or n % 2 for n in size):
        raise ValueError("Width and height must be positive even integers.")
    fps = Fraction(str(data.get("fps", 25)))
    if fps <= 0:
        raise ValueError("FPS must be positive.")
    shots, frames, length = shot_list(base, data["shots"], fps)
    ident = check_id(data.get("id", manifest.stem))
    expected = None
    if data.get("script"):
        items = {r["id"]: r["text"] for r in script_items(asset(base, data["script"]))}
        if ident not in items:
            raise ValueError("Shot ID missing from approved script.")
        expected = items[ident]
    voice = audio_spec(base, data.get("voice"), "voice")
    music = audio_spec(base, data.get("music"), "music")
    if voice and voice["duration"] > length + 1e-6:
        raise ValueError(
            f"Narration exceeds timeline ({voice['duration']:.3f}s > {length:.3f}s). Extend the shots."
        )
    if voice:
        narration_text(
            narration_ledger(voice["path"].parent), ident, digest(voice["path"]), expected
        )
    captions = caption_input(base, data.get("subtitles"), voice, expected, ident, size)
    audio = [a for a in (voice, music) if a]
    roots = [
        *(s["path"].parent for s in shots),
        *(s["lut"].parent for s in shots if s["lut"]),
        *(a["path"].parent for a in audio),
        *extra_roots(args),
    ]
    if captions:
        roots.append(captions.parent)
    if data.get("source_root"):
        root = (base / data["source_root"]).resolve(strict=True)
        if not root.is_dir() or any(not s["path"].is_relative_to(root) for s in shots):
            raise ValueError("Shot outside declared source_root.")
        roots.append(root)
    source_stamps = {
        s["path"]: (s["path"].stat().st_size, s["path"].stat().st_mtime_ns) for s in shots
    }
    companions = {manifest, *(a["path"] for a in audio), *(s["lut"] for s in shots if s["lut"])}
    if captions:
        companions.add(captions)
    if data.get("script"):
        companions.add(asset(base, data["script"]))
    hashes = {str(path): digest(path) for path in sorted(companions)}
    with new_run(args.output, roots) as output:
        target = output / (ident + ".mp4")
        with TemporaryDirectory(dir=output) as tmp:
            work = Path(tmp)
            video = work / "encoded.mp4"
            encode(shots, audio, captions, size, fps, float(frames / fps), video, work)
            info = probe(video)
            v = stream(info, "video")
            if (
                (v["width"], v["height"]) != size
                or int(v["nb_frames"]) != frames
                or v["codec_name"] != "h264"
                or Fraction(v["avg_frame_rate"]) != fps
            ):
                raise ValueError("Encoded video differs from planned frames, codec, size or rate.")
            if audio:
                sound = stream(info, "audio")
                if (
                    sound["codec_name"] != "aac"
                    or int(sound["sample_rate"]) != 48000
                    or sound["channels"] != 2
                    or abs(duration(info, sound) - float(frames / fps)) > 0.025
                ):
                    raise ValueError("Encoded audio differs from the planned format or duration.")
            run(
                "ffmpeg",
                "-nostdin",
                "-v",
                "error",
                "-xerror",
                "-i",
                video,
                "-map",
                "0",
                "-f",
                "null",
                "-",
            )
            if any(digest(Path(p)) != h for p, h in hashes.items()) or any(
                (p.stat().st_size, p.stat().st_mtime_ns) != stamp
                for p, stamp in source_stamps.items()
            ):
                raise ValueError("Inputs changed during rendering.")
            publish(video, target)
        save(
            output / "render-record.json",
            {
                "id": ident,
                "manifest": str(manifest),
                "manifest_sha256": hashes[str(manifest)],
                "input_sha256": hashes,
                "sources": [
                    {"path": str(p), "size": stamp[0], "mtime_ns": stamp[1]}
                    for p, stamp in source_stamps.items()
                ],
                "output": target.name,
                "sha256": digest(target),
                "width": size[0],
                "height": size[1],
                "video_codec": v["codec_name"],
                "audio_codec": sound["codec_name"] if audio else None,
                "frames": frames,
                "fps": str(fps),
                "duration_seconds": float(frames / fps),
                "full_decode": "passed",
                "editorial_review": "pending",
            },
        )
    print(target)

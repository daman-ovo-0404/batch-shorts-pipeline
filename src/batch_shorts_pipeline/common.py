"""Shared contracts for inputs, provenance and output ownership."""

import hashlib
import json
import math
import re
import subprocess
from contextlib import contextmanager
from pathlib import Path

ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,79}\Z")


def read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def save(path, value):
    path.write_text(
        json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8"
    )


def digest(path):
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def check_id(value):
    if not isinstance(value, str) or not ID.fullmatch(value):
        raise ValueError(f"Invalid item ID: {value!r}")
    return value


def script_items(path):
    data = read_json(path)
    items = data.get("items") if isinstance(data, dict) else None
    if not isinstance(items, list) or not items:
        raise ValueError("Script requires a nonempty items array.")
    seen = set()
    for item in items:
        if not isinstance(item, dict):
            raise TypeError("Each script item must be an object.")
        ident = check_id(item.get("id")).casefold()
        if ident in seen:
            raise ValueError(f"Duplicate script ID: {ident}")
        if not isinstance(item.get("text"), str) or not item["text"].strip():
            raise ValueError(f"Empty script text: {ident}")
        seen.add(ident)
    return items


def narration_ledger(root):
    for name in ("tempo-record.json", "voice-record.json"):
        path = root / name
        if path.exists():
            records = {}
            for entry in read_json(path)["items"]:
                ident = check_id(entry["id"])
                if ident in records:
                    raise ValueError(f"Duplicate ID in narration ledger: {ident}")
                records[ident] = entry
            return records
    return None


def narration_text(records, ident, sha, text):
    if records is None:
        return text
    entry = records.get(ident)
    if not entry or entry["audio_sha256"] != sha or (text is not None and text != entry["text"]):
        raise ValueError(
            f"Narration revision mismatch: {ident}. Use the matching script and audio."
        )
    return entry["text"]


def guard_directory(output, roots):
    output = Path(output).expanduser()
    if output.is_symlink():
        raise ValueError(f"Output cannot be a symlink: {output}")
    output = output.resolve()
    for root in roots:
        root = Path(root).expanduser().resolve()
        if output.is_relative_to(root) or root.is_relative_to(output):
            raise ValueError(f"Output must be separate from input directory: {root}")
    return output


@contextmanager
def new_run(output, roots):
    output = guard_directory(output, roots)
    output.mkdir(parents=True, exist_ok=False)
    # Leave failed runs identifiable. Consumers must never accept partial output.
    marker = output / ".incomplete"
    marker.touch(exist_ok=False)
    yield output
    marker.unlink()


def complete(directory):
    if (directory / ".incomplete").exists():
        raise ValueError(f"Incomplete input run: {directory}")


def run(*args, cwd=None):
    result = subprocess.run([str(x) for x in args], cwd=cwd, check=False, capture_output=True)
    if result.returncode:
        detail = result.stderr.decode("utf-8", errors="replace").strip()
        raise ValueError(f"{args[0]} failed: {detail}")
    return result.stdout.decode("utf-8")


def probe(path):
    return json.loads(
        run("ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", path)
    )


def stream(info, kind):
    for entry in info.get("streams", []):
        if entry.get("codec_type") == kind and not entry.get("disposition", {}).get("attached_pic"):
            return entry
    raise ValueError(f"Missing {kind} stream")


def duration(info, entry):
    for value in (entry.get("duration"), info.get("format", {}).get("duration")):
        try:
            number = float(value)
        except (ValueError, TypeError):
            continue
        if math.isfinite(number) and number > 0:
            return number
    raise ValueError("Missing positive stream duration")


def extra_roots(args):
    return getattr(args, "protect", [])

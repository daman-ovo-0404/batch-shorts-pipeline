"""Command-line interface for traceable short-video production."""

import argparse
import os
import sqlite3
import sys
from pathlib import Path

from . import media, render, semantic, subtitle, voice


def output(parser):
    parser.add_argument(
        "--output", type=Path, required=True, help="New run directory (must not exist)"
    )
    parser.add_argument(
        "--protect",
        type=Path,
        action="append",
        default=[],
        metavar="SOURCE_ROOT",
        help="Also forbid writes inside this source tree; repeat for multiple collections",
    )


def collection(parser):
    parser.add_argument("--prepared", type=Path, required=True, help="Completed prepare run")
    parser.add_argument(
        "--model", type=Path, required=True, help="Local multimodal model directory"
    )


def audio(parser):
    inputs = parser.add_mutually_exclusive_group(required=True)
    inputs.add_argument("--audio-dir", type=Path, help="Directory of ID.wav files")
    inputs.add_argument("--file", type=Path, help="One recording")
    parser.add_argument("--input", type=Path, help="Approved script JSON for --audio-dir")
    parser.add_argument("--id", help="Override ID in single-file mode")
    parser.add_argument("--text", help="Approved text in single-file mode")
    output(parser)


def parser():
    root = argparse.ArgumentParser(prog="batch-shorts-pipeline", description=__doc__)
    sub = root.add_subparsers(dest="command", required=True)
    p = sub.add_parser("prepare", help="Inventory footage, sample frames and build contact sheets")
    p.add_argument("--source", type=Path, required=True)
    p.add_argument("--sampling", choices=["representative", "uniform"], default="representative")
    p.add_argument("--samples", type=int, default=3, help="Frames per clip in uniform mode (1–30)")
    p.add_argument("--font", type=Path, help="Optional font file for sheet labels")
    output(p)
    p.set_defaults(func=media.prepare)

    p = sub.add_parser("index", help="Build or explicitly resume a local semantic index")
    collection(p)
    output(p)
    p.add_argument("--resume", action="store_true", help="Continue a matching SQLite checkpoint")
    p.set_defaults(func=semantic.index)

    p = sub.add_parser("search", help="Print candidate frames as JSON; inspect original footage")
    collection(p)
    p.add_argument("--index-dir", type=Path, required=True)
    p.add_argument("--query", required=True)
    p.add_argument("--top", type=int, default=20)
    p.set_defaults(func=semantic.search)

    p = sub.add_parser("tempo", help="Set narration speed while preserving pitch")
    audio(p)
    p.add_argument("--speed", type=float, required=True, help="Playback factor from 0.5 to 2.0")
    p.add_argument("--sample-rate", type=int, default=24000)
    p.set_defaults(func=voice.tempo)

    p = sub.add_parser("transcribe", help="Time final narration with a local Whisper model")
    audio(p)
    p.add_argument("--backend", choices=["mlx-whisper", "faster-whisper"], default="faster-whisper")
    p.add_argument("--model", type=Path, required=True)
    p.add_argument("--language", help="Language code; default is automatic detection")
    p.set_defaults(func=voice.transcribe)

    p = sub.add_parser("subtitle", help="Align approved text and write ASS plus per-cue quality")
    p.add_argument("--input", type=Path, required=True, help="Single transcript JSON")
    p.add_argument("--audio", type=Path, help="Bind imported timestamps to their final WAV")
    p.add_argument("--width", type=int, default=720)
    p.add_argument("--height", type=int, default=1280)
    p.add_argument("--font", default="sans-serif")
    p.add_argument("--font-size", type=int, default=39)
    p.add_argument("--margin-x", type=int, default=38)
    p.add_argument("--margin-bottom", type=int, default=210)
    p.add_argument("--punctuation", choices=["keep", "remove"], default="remove")
    output(p)
    p.set_defaults(func=subtitle.subtitle)

    p = sub.add_parser("render", help="Render and fully decode a time-coded shot manifest")
    p.add_argument("manifest", type=Path)
    output(p)
    p.set_defaults(func=render.render)
    return root


def main(argv=None):
    # Redirected Windows streams otherwise use the local ANSI code page.
    if sys.platform == "win32" and not os.environ.get("PYTHONIOENCODING"):
        for stream in (sys.stdout, sys.stderr):
            if hasattr(stream, "reconfigure") and not stream.isatty():
                stream.reconfigure(encoding="utf-8", errors=stream.errors)
    args = parser().parse_args(argv)
    try:
        args.func(args)
    except (
        ValueError,
        OSError,
        RuntimeError,
        KeyError,
        TypeError,
        sqlite3.Error,
        ZeroDivisionError,
    ) as exc:
        print(f"batch-shorts-pipeline: {exc}", file=sys.stderr)
        return 1
    return 0

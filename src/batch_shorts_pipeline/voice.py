"""Ingest narration and obtain word timing from a local Whisper backend."""

import difflib
import platform
import sys

from .common import (
    check_id,
    complete,
    digest,
    extra_roots,
    narration_ledger,
    narration_text,
    new_run,
    run,
    save,
    script_items,
)


def recordings(args):
    if args.audio_dir:
        if not args.input or args.id or args.text:
            raise ValueError("--audio-dir requires --input. Use --id/--text with --file.")
        root = args.audio_dir.expanduser().resolve(strict=True)
        items = [(r["id"], root / (r["id"] + ".wav"), r["text"]) for r in script_items(args.input)]
    else:
        if args.input:
            raise ValueError("Use --input with --audio-dir.")
        path = args.file.expanduser().resolve(strict=True)
        root = path.parent
        items = [(check_id(args.id or path.stem), path, args.text)]
    complete(root)
    saved = narration_ledger(root)
    if saved is None:
        print(
            "Importing unbound audio. Verify each supplied recording against this script by ear.",
            file=sys.stderr,
        )
    records = []
    for ident, path, text in items:
        path = path.resolve(strict=True)
        sha = digest(path)
        text = narration_text(saved, ident, sha, text)
        records.append((ident, path, text, sha))
    return records, [root, *(r[1].parent for r in records), *extra_roots(args)]


def tempo(args):
    if not 0.5 <= args.speed <= 2 or args.sample_rate < 1:
        raise ValueError("Speed must be 0.5–2.0 and sample rate must be positive.")
    records, roots = recordings(args)
    entries = []
    with new_run(args.output, roots) as output:
        for ident, source, expected, sha in records:
            target = output / (ident + ".wav")
            run(
                "ffmpeg",
                "-nostdin",
                "-v",
                "error",
                "-n",
                "-i",
                source,
                "-map",
                "0:a:0",
                "-af",
                f"atempo={args.speed}",
                "-ar",
                args.sample_rate,
                "-ac",
                "1",
                "-c:a",
                "pcm_s16le",
                target,
            )
            if sha != digest(source):
                raise ValueError(f"Narration changed during tempo: {source}")
            entries.append(
                {
                    "id": ident,
                    "source": str(source),
                    "source_sha256": sha,
                    "output": target.name,
                    "audio_sha256": digest(target),
                    "text": expected,
                    "speed": args.speed,
                    "sample_rate": args.sample_rate,
                }
            )
        save(output / "tempo-record.json", {"items": entries})
    print(output)


def load_backend(backend, model, language):
    if backend == "mlx-whisper":
        if platform.system() != "Darwin" or platform.machine() != "arm64":
            raise ValueError(
                "mlx-whisper requires native arm64 Python on an Apple silicon Mac. "
                "Use --backend faster-whisper and install the faster extra: pip install '.[faster]'"
            )
        try:
            import mlx.core as mx

            if not mx.metal.is_available():
                raise RuntimeError("Metal is unavailable")
            import mlx_whisper
        except (ImportError, OSError, RuntimeError) as exc:
            raise ValueError(
                f"mlx-whisper needs Metal on Apple silicon and the mlx extra: pip install '.[mlx]' ({exc})"
            ) from exc

        def recognize(path):
            result = mlx_whisper.transcribe(
                str(path),
                path_or_hf_repo=str(model),
                language=language,
                verbose=False,
                condition_on_previous_text=False,
                word_timestamps=True,
            )
            words = [
                {"word": w["word"], "start": w["start"], "end": w["end"]}
                for s in result["segments"]
                for w in s.get("words", [])
            ]
            return result["text"].strip(), words
    else:
        try:
            from faster_whisper import WhisperModel
        except (ImportError, OSError) as exc:
            raise ValueError("Install the faster-whisper backend: pip install '.[faster]'") from exc
        engine = WhisperModel(str(model), device="cpu", compute_type="int8", local_files_only=True)

        def recognize(path):
            segments, _ = engine.transcribe(
                str(path), language=language, word_timestamps=True, condition_on_previous_text=False
            )
            segments = list(segments)
            words = [
                {"word": w.word, "start": w.start, "end": w.end}
                for s in segments
                for w in (s.words or [])
            ]
            return "".join(s.text for s in segments).strip(), words

    return recognize


def transcribe(args):
    records, roots = recordings(args)
    model = args.model.expanduser().resolve(strict=True)
    if not model.is_dir():
        raise ValueError("Supply a local model directory in the selected backend's format.")
    recognize = load_backend(args.backend, model, args.language)
    with new_run(args.output, [*roots, model]) as output:
        for ident, source, expected, sha in records:
            observed, words = recognize(source)
            if not words:
                raise ValueError(f"No word timestamps for {ident}. Check the final narration.")
            if digest(source) != sha:
                raise ValueError(f"Audio changed while transcribing: {source}")
            data = {
                "id": ident,
                "audio": str(source),
                "audio_sha256": sha,
                "model": str(model),
                "backend": args.backend,
                "expected": expected,
                "automatic_transcript": observed,
                "word_timestamps": words,
            }
            if expected:
                ref, obs = (
                    "".join(c.casefold() for c in s if c.isalnum()) for s in (expected, observed)
                )
                matcher = difflib.SequenceMatcher(None, ref, obs, autojunk=False)
                data["similarity"] = matcher.ratio()
                data["differences"] = [
                    {"operation": op, "expected": ref[i:j], "recognized": obs[k:l]}
                    for op, i, j, k, l in matcher.get_opcodes()
                    if op != "equal"
                ]
            save(output / (ident + ".json"), data)
    print(output)

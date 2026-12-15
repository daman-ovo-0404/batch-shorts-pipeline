"""Checkpoint local media embeddings and search a collection in one model session."""

import hashlib
import json
import sqlite3
from collections import OrderedDict
from contextlib import closing
from itertools import groupby
from pathlib import Path

from .common import complete, digest, extra_roots, guard_directory, read_json
from .encoder_backend import open_encoder as encoder
from .media import snapshot, sources
from .retrieval import excluded_sources, queries, rank


def batch_size(args):
    size = getattr(args, "batch_size", 1)
    if not 1 <= size <= 128:
        raise ValueError("Choose --batch-size from 1 to 128.")
    return size


def load_encoder(path, args):
    device = getattr(args, "device", "auto")
    return encoder(path) if device == "auto" else encoder(path, device)


def encode(model, values, dimension):
    import numpy as np

    vectors = np.asarray(
        model.encode(
            values,
            batch_size=len(values),
            normalize_embeddings=True,
            truncate_dim=768,
            show_progress_bar=False,
        ),
        dtype="<f4",
    )
    if vectors.ndim != 2 or len(vectors) != len(values) or not vectors.shape[1]:
        raise ValueError("Encoder returned an invalid batch.")
    if dimension and vectors.shape[1] != dimension:
        raise ValueError("Encoder dimensions changed.")
    norms = np.linalg.norm(vectors, axis=1, keepdims=True)
    if not np.isfinite(norms).all() or not (norms > 0).all():
        raise ValueError("Encoder returned an invalid vector.")
    return vectors / norms


def model_digest(root):
    if not root.is_dir():
        raise ValueError("Supply a local multimodal model directory.")
    h = hashlib.sha256()
    files = sorted(
        p
        for p in root.rglob("*")
        if p.is_file() and not {".git", ".cache"}.intersection(p.relative_to(root).parts)
    )
    if not files:
        raise ValueError("Model directory is empty.")
    for path in files:
        h.update(path.relative_to(root).as_posix().encode() + b"\0" + bytes.fromhex(digest(path)))
    return h.hexdigest()


def inputs(args):
    prepared = args.prepared.expanduser().resolve(strict=True)
    complete(prepared)
    collection = read_json(prepared / "collection.json")
    source = Path(collection["source"])
    if snapshot(source, sources(source)) != collection["sources"]:
        raise ValueError("Source collection changed. Run prepare in a fresh directory.")
    manifest = prepared / "frames.json"
    rows = read_json(manifest)
    if not rows:
        raise ValueError("Empty frame manifest.")
    for row in rows:
        path = (prepared / row["image"]).resolve()
        if not path.is_relative_to(prepared) or digest(path) != row["sha256"]:
            raise ValueError(f"Prepared frame changed: {row['id']}")
    model = args.model.expanduser().resolve(strict=True)
    signature = {
        "schema": 1,
        "model": str(model),
        "model_sha256": model_digest(model),
        "prepared": str(prepared),
        "frames_sha256": digest(manifest),
        "collection_sha256": digest(prepared / "collection.json"),
        "truncate_dim": 768,
        "query_prefix": "task: search result | query: ",
    }
    roots = [
        source,
        model,
        prepared,
        *(Path(row["path"]).parent for row in rows),
        *extra_roots(args),
    ]
    return prepared, rows, model, signature, roots


def check(db, signature, total):
    saved = db.execute("SELECT signature FROM metadata").fetchall()
    if saved != [(json.dumps(signature, sort_keys=True),)]:
        raise ValueError(
            "Index has a different model, clip settings or frame manifest. Start a new index."
        )
    count, first, last, shortest, longest = db.execute(
        "SELECT count(*),min(pos),max(pos),min(length(vector)),max(length(vector)) FROM frames"
    ).fetchone()
    if count and (
        count > total
        or first != 0
        or last != count - 1
        or shortest != longest
        or not shortest
        or shortest % 4
    ):
        raise ValueError("Checkpoint vector count, positions or dimensions are inconsistent.")
    return count, (shortest or 0) // 4


def windows(rows, signature, size):
    if type(size) is not int or not 1 <= size <= 16:
        raise ValueError("Choose --clip-frames from 1 to 16.")
    if size == 1:
        return rows  # Preserve the original frame-only index and its signature.

    signature.update(schema=2, clip_frames=size, grouping="ordered-shot-chunks-v1")
    clips = []

    def shot(row):
        return row["path"], row.get("shot_start_seconds"), row.get("shot_end_seconds")

    for _, group in groupby(rows, key=shot):
        frames = sorted(group, key=lambda row: row["time_seconds"])
        for i in range(0, len(frames), size):
            chunk = frames[i : i + size]
            clips.append(
                dict(
                    chunk[len(chunk) // 2],
                    frame_ids=[r["id"] for r in chunk],
                    sample_times=[r["time_seconds"] for r in chunk],
                    images=[r["image"] for r in chunk],
                )
            )
    return clips


def media_input(prepared, row):
    if len(row.get("images", ())) > 1:
        return {"video": [str(prepared / image) for image in row["images"]]}
    return {"image": str(prepared / row["image"])}


def _index_batches(db, prepared, rows, model, size, count, dimension):
    # Reuse exact duplicate stills, never merge timestamps or video windows.
    cache = OrderedDict()
    while count < len(rows):
        batch = []
        missing = {}
        batch_is_video = len(rows[count].get("images", ())) > 1
        for pos in range(count, min(count + size, len(rows))):
            row = rows[pos]
            video = len(row.get("images", ())) > 1
            if video != batch_is_video:
                break  # Keep each model call homogeneous, including singleton tails.
            key = pos if video else row["sha256"]
            batch.append(key)
            if key not in cache and key not in missing:
                missing[key] = media_input(prepared, row)

        if missing:
            vectors = encode(model, list(missing.values()), dimension)
            dimension = vectors.shape[1]
            for key, vector in zip(missing, vectors):
                cache[key] = vector.astype("<f4", copy=False).tobytes()
        with db:
            db.executemany(
                "INSERT INTO frames VALUES (?,?)",
                ((pos, cache[key]) for pos, key in enumerate(batch, count)),
            )
        count += len(batch)
        while len(cache) > 512:
            cache.popitem(last=False)


def index(args):
    size = batch_size(args)
    prepared, frames, model_path, signature, roots = inputs(args)
    rows = windows(frames, signature, getattr(args, "clip_frames", 1))
    root = guard_directory(args.output, roots)
    db_path = root / "index.sqlite3"
    if args.resume:
        if db_path.is_symlink() or not db_path.is_file():
            raise ValueError("Missing local index checkpoint for --resume.")
    else:
        root.mkdir(parents=True, exist_ok=False)
    with closing(sqlite3.connect(db_path)) as db:
        if not args.resume:
            with db:
                db.execute("CREATE TABLE metadata(signature TEXT NOT NULL)")
                db.execute("CREATE TABLE frames(pos INTEGER PRIMARY KEY, vector BLOB NOT NULL)")
                db.execute(
                    "INSERT INTO metadata VALUES (?)", (json.dumps(signature, sort_keys=True),)
                )
        count, dimension = check(db, signature, len(rows))
        if count < len(rows):
            model = load_encoder(model_path, args)
            _index_batches(db, prepared, rows, model, size, count, dimension)
        check(db, signature, len(rows))
    print(f"{len(frames)} frames indexed in {len(rows)} vectors: {root}")


def search(args):
    size = batch_size(args)
    threshold = getattr(args, "min_score", None)
    required = getattr(args, "require_match", False)
    margin = getattr(args, "min_margin", None)
    if margin is not None:
        if not 0 <= margin <= 2:
            raise ValueError("Choose a finite --min-margin from 0 to 2.")
        if getattr(args, "manifest", None):
            raise ValueError("--min-margin compares different files. Use --query or --queries.")
    if args.top < 1:
        raise ValueError("Provide a positive --top.")
    if threshold is not None and not -1 <= threshold <= 1:
        raise ValueError("Choose a finite --min-score from -1 to 1.")
    if required and threshold is None:
        raise ValueError("Use --require-match with a calibrated --min-score.")
    items = queries(args)
    _, frames, model_path, signature, _ = inputs(args)
    db_path = (args.index_dir / "index.sqlite3").resolve(strict=True)
    with closing(sqlite3.connect(db_path.as_uri() + "?mode=ro", uri=True)) as db:
        meta = db.execute("SELECT signature FROM metadata").fetchone()
        if not meta or not isinstance(stored := json.loads(meta[0]), dict):
            raise ValueError("Invalid index metadata.")
        clip_frames = stored.get("clip_frames", 1)
        rows = windows(frames, signature, clip_frames)
        count, dimension = check(db, signature, len(rows))
        if count != len(rows):
            raise ValueError("Incomplete index. Finish with index --resume first.")
        excluded = excluded_sources(rows, getattr(args, "exclude_source", ()))
        model = load_encoder(model_path, args)
        # Duplicate shot descriptions across different versions cost one inference.
        texts = list(dict.fromkeys(item["query"] for item in items))
        vectors = {}
        for i in range(0, len(texts), size):
            batch = texts[i : i + size]
            inputs_ = [signature["query_prefix"] + text for text in batch]
            vectors.update(zip(batch, encode(model, inputs_, dimension)))
        results = rank(db, rows, items, vectors, dimension, args.top, threshold, excluded, margin)

    report = {
        "indexed_frames": len(frames),
        "total_frames": len(frames),
        "indexed_vectors": count,
        "excluded_sources": sorted(excluded),
        "clip_frames": clip_frames,
        "model": str(model_path),
        "device": getattr(model, "device", "unknown"),
        "scope": "Candidates only. Verify each source clip.",
        "editorial_review": "pending",
        "min_score": threshold,
        "min_margin": margin,
    }
    if getattr(args, "query", None) is not None:
        report.update(results[0])
    else:
        report["results"] = results
    print(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False))
    if required and any(not result["hits"] for result in results):
        return 2

"""Transactional per-frame checkpoints for a local image/text encoder."""

import hashlib
import heapq
import json
import math
import sqlite3
import struct
from contextlib import closing
from pathlib import Path

from .common import complete, digest, extra_roots, guard_directory, read_json
from .media import snapshot, sources


def encoder(model):
    try:
        import torch
        from sentence_transformers import SentenceTransformer
    except ImportError as exc:
        raise ValueError("Install the semantic extra: pip install '.[semantic]'") from exc
    return SentenceTransformer(
        str(model), device="cpu", local_files_only=True, model_kwargs={"dtype": torch.float32}
    )


def encode(model, value):
    vector = model.encode(
        [value], normalize_embeddings=True, truncate_dim=768, show_progress_bar=False
    )[0]
    if not len(vector) or not all(math.isfinite(x) for x in vector):
        raise ValueError("Encoder returned an invalid vector.")
    return vector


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
        raise ValueError("Index has a different model or frame manifest. Start a new index.")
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


def index(args):
    prepared, rows, model_path, signature, roots = inputs(args)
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
            model = encoder(model_path)
            for i in range(count, len(rows)):
                vector = encode(model, {"image": str(prepared / rows[i]["image"])})
                dimension = dimension or len(vector)
                if len(vector) != dimension:
                    raise ValueError("Encoder dimensions changed.")
                with db:
                    db.execute(
                        "INSERT OR IGNORE INTO frames VALUES (?,?)",
                        (i, struct.pack(f"<{dimension}f", *vector)),
                    )
        check(db, signature, len(rows))
    print(f"{len(rows)} frames indexed: {root}")


def search(args):
    if args.top < 1 or not args.query.strip():
        raise ValueError("Provide a nonempty query and positive --top.")
    _, rows, model_path, signature, _ = inputs(args)
    db_path = (args.index_dir / "index.sqlite3").resolve(strict=True)
    with closing(sqlite3.connect(db_path.as_uri() + "?mode=ro", uri=True)) as db:
        count, dimension = check(db, signature, len(rows))
        if count != len(rows):
            raise ValueError("Incomplete index. Finish with index --resume first.")
        vector = encode(encoder(model_path), signature["query_prefix"] + args.query)
        if len(vector) != dimension:
            raise ValueError("Query and index dimensions differ.")

        def scores():
            for pos, blob in db.execute("SELECT pos,vector FROM frames ORDER BY pos"):
                values = struct.unpack(f"<{dimension}f", blob)
                yield sum(float(x) * y for x, y in zip(vector, values)), -pos

        hits = [
            dict(rows[-pos], rank=rank, score=score, source_status="unchanged")
            for rank, (score, pos) in enumerate(heapq.nlargest(args.top, scores()), 1)
        ]
    print(
        json.dumps(
            {
                "query": args.query,
                "indexed_frames": count,
                "total_frames": len(rows),
                "model": str(model_path),
                "scope": "Candidates only. Verify each source clip.",
                "hits": hits,
            },
            ensure_ascii=False,
            indent=2,
        )
    )

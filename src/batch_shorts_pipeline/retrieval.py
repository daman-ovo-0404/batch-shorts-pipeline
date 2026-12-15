"""Candidate retrieval and optional time-bounded shot checks."""

from collections import defaultdict
from pathlib import Path

from .common import check_id, read_json
from .render import asset, number


def _shots(paths):
    for path in paths:
        path = path.expanduser().resolve(strict=True)
        data = read_json(path)
        shots = data.get("shots") if isinstance(data, dict) else None
        if not isinstance(shots, list) or not shots:
            raise ValueError(f"Expected a nonempty shots array in {path}")
        ident = check_id(data.get("id", path.stem))
        for i, shot in enumerate(shots, 1):
            if not isinstance(shot, dict):
                raise TypeError(f"Invalid shot {i} in {path}")
            start = number(shot.get("start", 0), "start")
            length = number(shot.get("duration"), "duration")
            if start < 0 or length <= 0:
                raise ValueError(f"Invalid shot range {i} in {path}")
            yield {
                "id": f"{ident}.{i}",
                "manifest": str(path),
                "shot": i,
                "source": str(asset(path.parent, shot.get("source"))),
                "start": start,
                "duration": length,
                "query": shot.get("query"),
            }


def queries(args):
    if getattr(args, "manifest", None):
        items = list(_shots(args.manifest))
    elif getattr(args, "queries", None):
        data = read_json(args.queries)
        items = data.get("items") if isinstance(data, dict) else None
        if not isinstance(items, list) or not items:
            raise ValueError("Expected a nonempty items array for --queries.")
        if any(not isinstance(row, dict) or row.keys() - {"query", "id"} for row in items):
            raise ValueError("Use id and query only. For time-bounded checks use --manifest.")
        for row in items:
            check_id(row.get("id"))
    else:
        items = [{"query": args.query}]

    seen = set()
    for item in items:
        ident = item.get("id", "").casefold()
        if ident in seen:
            raise ValueError(f"Duplicate query ID: {ident}")
        seen.add(ident)
        if not isinstance(item.get("query"), str) or not item["query"].strip():
            raise ValueError(f"Missing visual query for {ident or '--query'}.")
        item["query"] = item["query"].strip()
    return items


def excluded_sources(rows, paths):
    excluded = set()
    sources = {row["path"] for row in rows}
    for path in paths:
        root = path.expanduser().resolve(strict=True)
        matches = {source for source in sources if Path(source).is_relative_to(root)}
        if not matches:
            raise ValueError(f"No indexed sources match --exclude-source {root}")
        excluded.update(matches)
    return excluded


def _tick(seconds):
    # FFmpeg seeks in microseconds. Keep .1 + .2 from admitting a frame at .3.
    return round(seconds * 1_000_000)


def _scores(matrix, rows, items, vectors, excluded):
    import numpy as np

    if "source" in items[0]:
        by_source = defaultdict(list)
        for j, row in enumerate(rows):
            if row["path"] not in excluded:
                times = row.get("sample_times") or [row["time_seconds"]]
                by_source[row["path"]].append((j, _tick(times[0]), _tick(times[-1])))
        for i, item in enumerate(items):
            start = _tick(item["start"])
            end = start + _tick(item["duration"])
            # Never credit a video window containing samples outside the proposed cut.
            idx = [
                j
                for j, first, last in by_source.get(item["source"], ())
                if start <= first and last < end
            ]
            if idx:
                yield i, idx, matrix[idx] @ vectors[item["query"]]
    else:
        idx = [j for j, row in enumerate(rows) if row["path"] not in excluded]
        if idx:
            allowed = matrix if len(idx) == len(rows) else matrix[idx]
            for start in range(0, len(items), 128):
                group = items[start : start + 128]
                batch = np.stack([vectors[q["query"]] for q in group])
                for i, scores in enumerate(batch @ allowed.T, start):
                    yield i, idx, scores


def _distinct(previous, rows, values, order, idx, offset):
    # Each block can contribute at most two different sources to the final pair.
    # This also works for --top 1 and for repeated hits from the same recording.
    pair = []
    for j in order:
        pos = offset + idx[j]
        if not pair or rows[pos]["path"] != rows[pair[0][1]]["path"]:
            pair.append((float(values[j]), pos))
        if len(pair) == 2:
            break
    candidates = sorted(previous + pair, key=lambda p: (-p[0], p[1]))
    first = rows[candidates[0][1]]["path"]
    return candidates[:1] + [x for x in candidates if rows[x[1]]["path"] != first][:1]


def rank(db, rows, items, vectors, dimension, top, threshold, excluded, margin=None):
    """Stream the SQLite vectors once. Keep only the best K per query."""
    import numpy as np

    best = [[] for _ in items]
    distinct = [[] for _ in items]
    cursor = db.execute("SELECT pos,vector FROM frames ORDER BY pos")
    while block := cursor.fetchmany(2048):
        offset = block[0][0]
        matrix = np.frombuffer(b"".join(blob for _, blob in block), dtype="<f4")
        matrix = matrix.reshape(len(block), dimension)
        if not np.allclose(np.linalg.norm(matrix, axis=1), 1, atol=0.01):
            raise ValueError("Invalid checkpoint vectors. Rebuild the index.")
        subset = rows[offset : offset + len(block)]
        for i, idx, values in _scores(matrix, subset, items, vectors, excluded):
            np.clip(values, -1, 1, out=values)
            order = np.argsort(-values, kind="stable")
            if margin is not None:
                distinct[i] = _distinct(distinct[i], rows, values, order, idx, offset)
            best[i].extend((float(values[j]), offset + idx[j]) for j in order[:top])
            best[i].sort(key=lambda pair: (-pair[0], pair[1]))
            del best[i][top:]

    results = []
    for item, matches, pair in zip(items, best, distinct):
        hits = [
            dict(rows[pos], rank=r, score=score, source_status="unchanged")
            for r, (score, pos) in enumerate(matches, 1)
            if threshold is None or score >= threshold
        ]
        if item.get("source") in excluded:
            status = "excluded_source"
        elif not matches:
            status = "no_coverage"
        else:
            status = "candidates" if hits else "below_threshold"
        comparison = {}
        if margin is not None:
            gap = pair[0][0] - pair[1][0] if len(pair) == 2 else None
            comparison["source_margin"] = gap
            if hits and gap is not None and gap < margin:
                status = "ambiguous"
                comparison["review_candidates"] = [
                    dict(rows[pos], score=score) for score, pos in pair
                ]
                hits = []
        results.append(
            dict(
                item,
                **comparison,
                status=status,
                best_score=matches[0][0] if matches else None,
                hits=hits,
            )
        )
    return results

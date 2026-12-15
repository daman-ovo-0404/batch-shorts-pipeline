import json
import sqlite3
from types import SimpleNamespace

import pytest

from batch_shorts_pipeline import semantic
from batch_shorts_pipeline.common import digest, save
from batch_shorts_pipeline.media import snapshot, sources


def fixture(tmp_path):
    raw, prep, model = (tmp_path / name for name in ("raw", "prep", "model"))
    for path in (raw, prep, model):
        path.mkdir()
    (model / "weights").write_bytes(b"abc")
    rows = []
    for i in range(2):
        path = raw / f"{i}.mp4"
        path.write_bytes(bytes([i]))
        frame = prep / f"{i}.jpg"
        frame.write_bytes(bytes([i]))
        rows.append({"path": str(path), "image": frame.name, "id": str(i), "sha256": digest(frame)})
    save(prep / "frames.json", rows)
    save(prep / "collection.json", {"source": str(raw), "sources": snapshot(raw, sources(raw))})
    out = tmp_path / "index"
    return SimpleNamespace(
        prepared=prep, model=model, output=out, index_dir=out, resume=False, query="lights", top=2
    ), raw


class Encoder:
    def __init__(self):
        self.calls = 0

    def encode(self, values, **kwargs):
        self.calls += 1
        if self.calls == 2:
            raise RuntimeError("interrupted")
        if isinstance(values[0], str) or values[0]["image"].endswith("0.jpg"):
            return [[1.0, 0.0]]
        return [[0.0, 1.0]]


def test_interrupted_index_resume_and_readonly_search(tmp_path, monkeypatch, capsys):
    args, _ = fixture(tmp_path)
    encoder = Encoder()
    monkeypatch.setattr(semantic, "encoder", lambda _: encoder)
    with pytest.raises(RuntimeError, match="interrupted"):
        semantic.index(args)
    with pytest.raises(ValueError, match="Incomplete"):
        semantic.search(args)
    with pytest.raises(FileExistsError):
        semantic.index(args)
    args.resume = True
    semantic.index(args)
    assert encoder.calls == 3
    semantic.index(args)
    assert encoder.calls == 3
    capsys.readouterr()
    semantic.search(args)
    hits = json.loads(capsys.readouterr().out)["hits"]
    assert [h["id"] for h in hits] == ["0", "1"]


@pytest.mark.parametrize("change", ["model", "source", "collection", "frame", "order", "rows"])
def test_index_rejects_changed_inputs(tmp_path, monkeypatch, change):
    args, raw = fixture(tmp_path)
    encoder = Encoder()
    encoder.calls = 2
    monkeypatch.setattr(semantic, "encoder", lambda _: encoder)
    semantic.index(args)
    args.resume = True
    if change == "model":
        (args.model / "weights").write_bytes(b"xyz")
    elif change == "source":
        (raw / "0.mp4").write_bytes(b"changed")
    elif change == "collection":
        (raw / "new.mov").write_bytes(b"new")
    elif change == "frame":
        (args.prepared / "0.jpg").write_bytes(b"changed")
    elif change == "order":
        file = args.prepared / "frames.json"
        save(file, json.loads(file.read_text())[::-1])
    else:
        with sqlite3.connect(args.output / "index.sqlite3") as db:
            db.execute("DELETE FROM frames WHERE pos=0")
    for operation in (semantic.index, semantic.search):
        with pytest.raises(ValueError):
            operation(args)


class BatchEncoder:
    device = "cpu"

    def __init__(self):
        self.batches = []

    def encode(self, values, **kwargs):
        assert kwargs["batch_size"] == len(values)
        self.batches.append(values)
        result = []
        for v in values:
            if isinstance(v, str):
                assert v.startswith("task: search result | query: ")
                first = v.endswith("蓝色")
            else:
                first = "video" in v or v["image"].endswith("0.jpg")
            result.append([1.0, 0.0] if first else [0.0, 1.0])
        return result


def setup_batch(tmp_path, monkeypatch):
    args, raw = fixture(tmp_path)
    args.batch_size = 4
    rows = json.loads((args.prepared / "frames.json").read_text())
    for row in rows:
        row["time_seconds"] = 0.3
    save(args.prepared / "frames.json", rows)
    model = BatchEncoder()
    loads = []

    def load(path, device="auto"):
        loads.append(device)
        return model

    monkeypatch.setattr(semantic, "encoder", load)
    return args, raw, rows, model, loads


def test_batch_search_once_and_abstain(tmp_path, monkeypatch, capsys):
    args, raw, _, model, loads = setup_batch(tmp_path, monkeypatch)
    semantic.index(args)
    assert len(model.batches) == 1 and len(model.batches[0]) == 2
    capsys.readouterr()
    args.queries = tmp_path / "queries.json"
    args.query = None
    save(
        args.queries,
        {
            "items": [
                {"id": "a", "query": "蓝色"},
                {"id": "b", "query": "红色"},
                {"id": "c", "query": "蓝色"},
            ]
        },
    )
    args.device = "cpu"
    args.min_score = 0.5
    args.require_match = True
    args.exclude_source = [raw / "1.mp4"]
    assert semantic.search(args) == 2
    data = json.loads(capsys.readouterr().out)
    assert loads == ["auto", "cpu"]
    assert len(model.batches) == 2 and len(model.batches[-1]) == 2
    assert data["editorial_review"] == "pending"
    a, b, c = data["results"]
    assert [x["id"] for x in data["results"]] == ["a", "b", "c"]
    assert a["hits"] == c["hits"] and a["hits"][0]["id"] == "0"
    assert b["hits"] == [] and b["best_score"] == 0 and b["status"] == "below_threshold"


def test_cli_manifest_scopes_and_exit_status(tmp_path, monkeypatch, capsys):
    from batch_shorts_pipeline.cli import main

    args, raw, _, _, _ = setup_batch(tmp_path, monkeypatch)
    semantic.index(args)
    capsys.readouterr()
    plan = tmp_path / "test.json"
    blue = {"source": "raw/0.mp4", "query": "蓝色", "start": 0.3, "duration": 0.2}
    red = dict(blue, source="raw/1.mp4")
    save(plan, {"shots": [blue, red, dict(blue, start=0.1)]})
    command = [
        "search",
        "--prepared",
        str(args.prepared),
        "--index-dir",
        str(args.output),
        "--model",
        str(args.model),
        "--manifest",
        str(plan),
        "--min-score",
        "0.8",
    ]
    assert main(command + ["--require-match"]) == 2
    results = json.loads(capsys.readouterr().out)["results"]
    assert [r["status"] for r in results] == ["candidates", "below_threshold", "no_coverage"]
    assert [r["best_score"] for r in results] == [1.0, 0.0, None]
    assert [r["id"] for r in results] == ["test.1", "test.2", "test.3"]
    assert main(command + ["--exclude-source", str(raw / "0.mp4")]) == 0
    assert json.loads(capsys.readouterr().out)["results"][0]["status"] == "excluded_source"
    save(plan, {"shots": [dict(blue, query="")]})
    assert main(command) == 1
    assert "Missing visual query" in capsys.readouterr().err


def test_clip_boundaries_and_automatic_search(tmp_path, monkeypatch, capsys):
    args, raw, rows, model, _ = setup_batch(tmp_path, monkeypatch)
    rows[0].update(shot_start_seconds=0, shot_end_seconds=1)
    first = dict(rows[0], id="early", time_seconds=0.1)
    late = dict(rows[0], id="late", time_seconds=1.1, shot_start_seconds=1, shot_end_seconds=2)
    save(args.prepared / "frames.json", [first, rows[0], late, rows[1]])
    args.clip_frames = 3
    semantic.index(args)
    assert [len(batch) for batch in model.batches] == [1, 2]
    assert len(model.batches[0][0]["video"]) == 2
    assert "image" in model.batches[1][0]
    args.resume = True
    args.clip_frames = 1
    with pytest.raises(ValueError, match="clip settings"):
        semantic.index(args)
    capsys.readouterr()
    args.query = None
    plan = tmp_path / "shots.json"
    args.manifest = [plan]
    shot = {"source": str(raw / "0.mp4"), "query": "蓝色", "duration": 1}
    save(plan, {"shots": [shot, dict(shot, start=0.2, duration=0.5)]})
    semantic.search(args)
    data = json.loads(capsys.readouterr().out)
    assert data["clip_frames"] == 3 and data["indexed_vectors"] == 3
    a, b = data["results"]
    assert a["hits"][0]["frame_ids"] == ["early", "0"]
    assert a["hits"][0]["sample_times"] == [0.1, 0.3]
    assert b["status"] == "no_coverage"


def test_batch_atomicity_resume_and_exact_still_reuse(tmp_path, monkeypatch):
    args, _, rows, model, _ = setup_batch(tmp_path, monkeypatch)
    args.batch_size = 2
    save(args.prepared / "frames.json", rows + [dict(rows[1], id="x")])
    original = model.encode
    model.encode = lambda values, **kw: original(values, **kw)[:1]
    with pytest.raises(ValueError, match="invalid batch"):
        semantic.index(args)
    with sqlite3.connect(args.output / "index.sqlite3") as db:
        assert db.execute("SELECT count(*) FROM frames").fetchone()[0] == 0
    args.resume = True
    model.encode = original
    semantic.index(args)
    assert [len(batch) for batch in model.batches] == [2, 2]
    with sqlite3.connect(args.output / "index.sqlite3") as db:
        vectors = db.execute("SELECT vector FROM frames ORDER BY pos").fetchall()
    assert len(vectors) == 3 and vectors[1] == vectors[2]


@pytest.mark.parametrize(
    "setting,value",
    [
        ("min_score", float("nan")),
        ("min_score", 1.1),
        ("min_margin", 2.1),
        ("min_margin", float("nan")),
        ("batch_size", 0),
        ("batch_size", 129),
        ("require_match", True),
        ("top", 0),
    ],
)
def test_invalid_search_parameters(tmp_path, setting, value):
    args, _ = fixture(tmp_path)
    setattr(args, setting, value)
    with pytest.raises(ValueError):
        semantic.search(args)


@pytest.mark.parametrize(
    "items",
    [
        [],
        [{"id": "a", "query": "   "}],
        [{"query": "foo"}],
        [{"id": "a", "query": "q"}, {"id": "A", "query": "b"}],
        [{"id": "x", "query": "q", "source": "oops"}],
    ],
)
def test_invalid_batch_query_file(tmp_path, items):
    args, _ = fixture(tmp_path)
    args.query = None
    args.queries = tmp_path / "q.json"
    save(args.queries, {"items": items})
    with pytest.raises(ValueError):
        semantic.search(args)


def test_streamed_ranks_ties_boundaries_and_invalid_vectors():
    import struct

    from batch_shorts_pipeline.retrieval import rank

    rows = [{"path": "file", "id": str(i)} for i in range(2052)]
    items = [{"query": str(i)} for i in range(130)]
    vectors = {item["query"]: [1.0, 0.0] for item in items}
    with sqlite3.connect(":memory:") as db:
        db.execute("CREATE TABLE frames(pos INTEGER PRIMARY KEY, vector BLOB NOT NULL)")
        db.executemany(
            "INSERT INTO frames VALUES (?,?)",
            (
                (i, struct.pack("<ff", 0, 1) if i < 2047 else struct.pack("<ff", 1, 0))
                for i in range(len(rows))
            ),
        )
        results = rank(db, rows, items, vectors, 2, 3, 0.9, set())
        assert len(results) == len(items)
        for r in results:
            assert [x["id"] for x in r["hits"]] == ["2047", "2048", "2049"]
        db.execute("UPDATE frames SET vector=zeroblob(8) WHERE pos=1")
        with pytest.raises(ValueError, match="checkpoint vectors"):
            rank(db, rows, items, vectors, 2, 3, 0.9, set())


def test_near_tie_compares_sources_even_if_top_one(tmp_path, monkeypatch, capsys):
    from batch_shorts_pipeline.cli import main

    args, raw, rows, model, _ = setup_batch(tmp_path, monkeypatch)
    # 2,048 possible hits from the same file, then one very similar other file.
    repeated = [dict(rows[0], id=str(i)) for i in range(2048)]
    save(args.prepared / "frames.json", repeated + [dict(rows[1], id="last")])
    model.encode = lambda values, **kw: [
        [1.0, 0.01] if isinstance(v, dict) and v["image"].endswith("1.jpg") else [1.0, 0.0]
        for v in values
    ]
    args.batch_size = 128
    semantic.index(args)
    capsys.readouterr()
    command = [
        "search",
        "--prepared",
        str(args.prepared),
        "--index-dir",
        str(args.output),
        "--model",
        str(args.model),
        "--query",
        "blue",
        "--top",
        "1",
        "--min-score",
        "0.8",
        "--min-margin",
        "0.001",
        "--require-match",
    ]
    assert main(command) == 2
    data = json.loads(capsys.readouterr().out)
    assert data["status"] == "ambiguous" and not data["hits"]
    assert 0 < data["source_margin"] < 0.001
    assert [hit["id"] for hit in data["review_candidates"]] == ["0", "last"]
    assert main(command + ["--exclude-source", str(raw / "1.mp4")]) == 0
    one = json.loads(capsys.readouterr().out)
    assert one["source_margin"] is None and one["hits"][0]["id"] == "0"

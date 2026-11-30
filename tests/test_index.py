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

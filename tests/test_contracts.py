import errno
import json
import platform
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from batch_shorts_pipeline.common import (
    complete,
    guard_directory,
    new_run,
    script_items,
)
from batch_shorts_pipeline.render import publish
from batch_shorts_pipeline.voice import load_backend


@pytest.mark.parametrize("bad", ["01", "../01", "", "a/b", "A"])
def test_invalid_or_duplicate_ids(tmp_path, bad):
    path = tmp_path / "scripts.json"
    path.write_text(
        json.dumps(
            {
                "items": [
                    {"id": "01", "text": "One"},
                    {"id": "a", "text": "Two"},
                    {"id": bad, "text": "Three"},
                ]
            }
        )
    )
    with pytest.raises(ValueError, match="ID"):
        script_items(path)


def test_symlink_guards(tmp_path):
    raw = tmp_path / "raw"
    raw.mkdir()
    link = tmp_path / "alias"
    try:
        link.symlink_to(raw, target_is_directory=True)
    except OSError as exc:
        if getattr(exc, "winerror", None) == 1314:
            pytest.skip("Creating directory symlinks requires Windows Developer Mode or privilege")
        raise
    with pytest.raises(ValueError, match="separate"):
        guard_directory(link / "new", [raw])


def test_fresh_output_failure(tmp_path):
    raw = tmp_path / "raw"
    raw.mkdir()
    out = tmp_path / "run"
    with pytest.raises(RuntimeError), new_run(out, [raw]):
        raise RuntimeError("cut power")
    with pytest.raises(ValueError, match="Incomplete"):
        complete(out)
    with pytest.raises(FileExistsError), new_run(out, [raw]):
        pass


def mock_apple_silicon(monkeypatch, metal=True):
    monkeypatch.setattr(platform, "system", lambda: "Darwin")
    monkeypatch.setattr(platform, "machine", lambda: "arm64")
    core = SimpleNamespace(metal=SimpleNamespace(is_available=lambda: metal))
    monkeypatch.setitem(sys.modules, "mlx", SimpleNamespace(core=core))
    monkeypatch.setitem(sys.modules, "mlx.core", core)


@pytest.mark.parametrize(
    ("system", "arch"), [("Windows", "AMD64"), ("Linux", "aarch64"), ("Darwin", "x86_64")]
)
def test_mlx_platform_guard(monkeypatch, system, arch):
    monkeypatch.setattr(platform, "system", lambda: system)
    monkeypatch.setattr(platform, "machine", lambda: arch)
    with pytest.raises(ValueError, match="--backend faster-whisper"):
        load_backend("mlx-whisper", Path("."), None)


def test_mlx_without_metal(monkeypatch):
    mock_apple_silicon(monkeypatch, metal=False)
    with pytest.raises(ValueError, match="Metal is unavailable"):
        load_backend("mlx-whisper", Path("."), None)


@pytest.mark.parametrize(
    ("backend", "module", "extra"),
    [("mlx-whisper", "mlx_whisper", "mlx"), ("faster-whisper", "faster_whisper", "faster")],
)
def test_missing_optional_asr_dependency(monkeypatch, backend, module, extra):
    if backend == "mlx-whisper":
        mock_apple_silicon(monkeypatch)
    monkeypatch.setitem(sys.modules, module, None)
    with pytest.raises(ValueError, match=rf"\[{extra}\]"):
        load_backend(backend, Path("."), None)


@pytest.mark.parametrize("backend", ["mlx-whisper", "faster-whisper"])
def test_whisper_adapters_request_word_timestamps(monkeypatch, backend):
    word = {"word": " light", "start": 0.1, "end": 0.6}

    def recognize(path, **opts):
        assert opts["word_timestamps"] is True and opts["language"] == "en"
        if backend == "mlx-whisper":
            assert opts["path_or_hf_repo"] == str(Path("."))
            return {"text": " light", "segments": [{"words": [word]}]}
        return iter([SimpleNamespace(text=" light", words=[SimpleNamespace(**word)])]), None

    if backend == "mlx-whisper":
        mock_apple_silicon(monkeypatch)
        monkeypatch.setitem(sys.modules, "mlx_whisper", SimpleNamespace(transcribe=recognize))
    else:
        monkeypatch.setitem(
            sys.modules,
            "faster_whisper",
            SimpleNamespace(WhisperModel=lambda *a, **kw: SimpleNamespace(transcribe=recognize)),
        )
    assert load_backend(backend, Path("."), "en")(Path("file.wav")) == ("light", [word])


def test_audio_interchange_rejects_crossed_recordings_and_copy(tmp_path):
    from batch_shorts_pipeline.common import digest
    from batch_shorts_pipeline.voice import recordings

    scripts = tmp_path / "script.json"
    wav = tmp_path / "01.wav"
    wav.write_bytes(b"recording one")
    row = {"id": "01", "text": "Doors open."}
    scripts.write_text(json.dumps({"items": [row]}))
    (tmp_path / "voice-record.json").write_text(
        json.dumps({"items": [dict(row, audio_sha256=digest(wav))]})
    )
    args = SimpleNamespace(audio_dir=tmp_path, input=scripts, id=None, text=None)
    records, _ = recordings(args)
    assert records[0][2] == row["text"]
    scripts.write_text(json.dumps({"items": [dict(row, text="Revised copy.")]}))
    with pytest.raises(ValueError, match="revision mismatch"):
        recordings(args)
    scripts.write_text(json.dumps({"items": [row]}))
    wav.write_bytes(b"recording two")
    with pytest.raises(ValueError, match="revision mismatch"):
        recordings(args)


def test_publish_on_volume_without_hard_links(tmp_path, monkeypatch):
    def unsupported(self, other):
        raise OSError(errno.ENOTSUP, "hard links unavailable")

    monkeypatch.setattr(Path, "hardlink_to", unsupported)
    verified = tmp_path / "encoded.mp4"
    destination = tmp_path / "final.mp4"
    verified.write_bytes(b"verified output")
    publish(verified, destination)
    assert destination.read_bytes() == b"verified output"
    destination.write_bytes(b"already exists")
    with pytest.raises(FileExistsError):
        publish(verified, destination)
    assert destination.read_bytes() == b"already exists"

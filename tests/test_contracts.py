import json
import sys
import wave
from pathlib import Path
from types import SimpleNamespace

import pytest
from batch_shorts_pipeline.common import (
    complete,
    guard_directory,
    new_run,
    script_items,
)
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


def test_fresh_output_failure_and_symlink_guards(tmp_path):
    raw = tmp_path / "raw"
    raw.mkdir()
    link = tmp_path / "alias"
    link.symlink_to(raw, target_is_directory=True)
    with pytest.raises(ValueError, match="separate"):
        guard_directory(link / "new", [raw])
    out = tmp_path / "run"
    with pytest.raises(RuntimeError), new_run(out, [raw]):
        raise RuntimeError("cut power")
    with pytest.raises(ValueError, match="Incomplete"):
        complete(out)
    with pytest.raises(FileExistsError), new_run(out, [raw]):
        pass


@pytest.mark.parametrize(
    ("backend", "module", "extra"),
    [("mlx-whisper", "mlx_whisper", "mlx"), ("faster-whisper", "faster_whisper", "faster")],
)
def test_missing_optional_asr_dependency(monkeypatch, backend, module, extra):
    monkeypatch.setitem(sys.modules, module, None)
    with pytest.raises(ValueError, match=rf"\[{extra}\]"):
        load_backend(backend, Path("."), None)


@pytest.mark.parametrize("backend", ["mlx-whisper", "faster-whisper"])
def test_whisper_adapters_request_word_timestamps(monkeypatch, backend):
    word = {"word": " light", "start": 0.1, "end": 0.6}

    def recognize(path, **opts):
        assert opts["word_timestamps"] is True and opts["language"] == "en"
        if backend == "mlx-whisper":
            return {"text": " light", "segments": [{"words": [word]}]}
        return iter([SimpleNamespace(text=" light", words=[SimpleNamespace(**word)])]), None

    if backend == "mlx-whisper":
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


def test_faster_whisper_decodes_wav_without_weights(tmp_path):
    audio = pytest.importorskip("faster_whisper.audio")
    path = tmp_path / "speech.wav"
    with wave.open(str(path), "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(16000)
        wav.writeframes(b"\x00\x00" * 1600)
    assert len(audio.decode_audio(str(path), sampling_rate=16000)) == 1600

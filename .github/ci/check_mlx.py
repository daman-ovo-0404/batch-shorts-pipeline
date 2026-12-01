"""Smoke-test the installed arm64 package without loading or downloading weights."""

import inspect
import platform
from importlib.metadata import version
from pathlib import Path

import mlx.core as mx
from batch_shorts_pipeline.voice import load_backend

assert platform.system() == "Darwin" and platform.machine() == "arm64"
print("mlx-whisper", version("mlx-whisper"), "mlx", version("mlx"))
if mx.metal.is_available():
    import mlx_whisper

    # Bind the arguments our adapter uses to the actual installed API.
    inspect.signature(mlx_whisper.transcribe).bind(
        "local.wav",
        path_or_hf_repo="local-model",
        language="en",
        verbose=False,
        condition_on_previous_text=False,
        word_timestamps=True,
    )
    assert callable(load_backend("mlx-whisper", Path("."), "en"))
    with mx.stream(mx.gpu):
        assert (mx.array([1, 2]) + 1).tolist() == [2, 3]
    print("MLX import, adapter signature and Metal computation passed")
else:
    try:
        load_backend("mlx-whisper", Path("."), "en")
    except ValueError as exc:
        assert "Metal is unavailable" in str(exc), str(exc)
    else:
        raise AssertionError("MLX adapter accepted a runner without Metal")
    print("Metal unavailable on runner; checked installation and no-Metal handling only")

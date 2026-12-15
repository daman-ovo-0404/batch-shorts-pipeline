"""Batched local inference. Import the heavy dependencies only on first use."""

import math
import warnings

from PIL import Image


def _device(torch, requested):
    if requested == "cpu":
        return "cpu"
    for name, backend in (("cuda", torch.cuda), ("mps", getattr(torch.backends, "mps", None))):
        if requested not in ("auto", name) or backend is None:
            continue
        try:
            if backend.is_available():
                return name
        except (RuntimeError, OSError) as exc:
            if requested != "auto":
                raise ValueError(f"Cannot check device {name}: {exc}") from exc
            warnings.warn(f"Skipping {name}: {exc}", RuntimeWarning, stacklevel=3)
    if requested != "auto":
        raise ValueError(f"Requested device {requested!r} is unavailable. Try --device cpu.")
    return "cpu"


def _dtype(torch, device):
    if device == "cuda":
        try:
            native = torch.cuda.is_bf16_supported(including_emulation=False)
        except TypeError:  # Earlier PyTorch releases only checked native support.
            native = torch.cuda.is_bf16_supported()
        if native:
            return torch.bfloat16
    return torch.float32


def _frames(paths):
    if not isinstance(paths, (list, tuple)) or not paths:
        raise ValueError("Each video needs an ordered, nonempty list of frame paths.")
    frames = []
    for path in paths:
        with Image.open(path) as image:
            frames.append(image.convert("RGB"))
    return frames


class _Encoder:
    def __init__(self, load, device, auto):
        self.device = device
        self._load = load
        self._auto = auto
        self._model = None
        self._run()

    def _run(self, values=None, **kwargs):
        while True:
            try:
                if self._model is None:
                    self._model = self._load(self.device)
                if values is None:
                    return
                rows = self._model.encode(values, **kwargs)
                if len(rows) != len(values) or any(
                    not len(row) or not all(map(math.isfinite, row)) or not any(row) for row in rows
                ):
                    raise ValueError("Encoder returned invalid vectors.")
                return rows
            except Exception as exc:
                if not self._auto or self.device == "cpu":
                    raise RuntimeError(f"Local encoder failed on {self.device}: {exc}") from exc
                warnings.warn(
                    f"Local encoder failed on {self.device}: {exc}. Retrying on CPU.",
                    RuntimeWarning,
                    stacklevel=3,
                )
                # Release the failed accelerator model and retry the entire batch once.
                self._model = None
                self.device = "cpu"

    def encode(self, values, **kwargs):
        if not values:
            raise ValueError("Empty encoder batch.")
        if any(isinstance(v, dict) and "video" in v for v in values):
            if not self._model.supports("video"):
                raise ValueError("This local model lacks video support. Use --clip-frames 1.")
            values = [
                {"video": _frames(v["video"])} if isinstance(v, dict) and "video" in v else v
                for v in values
            ]
            # Frames are already sampled. The processor's 1 fps default would need
            # the original video's metadata and could discard the relevant action.
            processing = kwargs.get("processing_kwargs", {})
            kwargs["processing_kwargs"] = {
                **processing,
                "video": {
                    **processing.get("video", {}),
                    "do_sample_frames": False,
                    "add_timestamps": False,
                },
            }
        return self._run(values, **kwargs)


def open_encoder(model_path, device="auto"):
    """Return a local SentenceTransformer. Only auto may switch devices."""
    try:
        import torch
        from sentence_transformers import SentenceTransformer
    except ImportError as exc:
        raise ValueError("Install the semantic extra: pip install '.[semantic]'") from exc

    def load(target):
        return SentenceTransformer(
            str(model_path),
            device=target,
            local_files_only=True,
            model_kwargs={"dtype": _dtype(torch, target)},
        )

    return _Encoder(load, _device(torch, device), device == "auto")

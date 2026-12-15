import sys
from types import SimpleNamespace
from unittest.mock import Mock, call

import pytest
from PIL import Image

from batch_shorts_pipeline.encoder_backend import open_encoder


@pytest.fixture
def local(monkeypatch):
    # The base test suite needs neither a GPU nor a model download.
    torch = SimpleNamespace(
        cuda=SimpleNamespace(is_available=Mock(return_value=False), is_bf16_supported=Mock()),
        backends=SimpleNamespace(mps=SimpleNamespace(is_available=Mock(return_value=False))),
        float32="fp32",
        bfloat16="bf16",
    )
    load = Mock()
    monkeypatch.setitem(sys.modules, "torch", torch)
    monkeypatch.setitem(
        sys.modules, "sentence_transformers", SimpleNamespace(SentenceTransformer=load)
    )
    return torch, load


@pytest.mark.parametrize(
    "cuda,mps,bf16,device,dtype",
    [
        (False, False, False, "cpu", "fp32"),
        (False, True, False, "mps", "fp32"),
        (True, True, False, "cuda", "fp32"),
        (True, False, True, "cuda", "bf16"),
    ],
)
def test_auto_local_only(local, tmp_path, cuda, mps, bf16, device, dtype):
    torch, load = local
    torch.cuda.is_available.return_value = cuda
    torch.backends.mps.is_available.return_value = mps
    torch.cuda.is_bf16_supported.return_value = bf16
    assert open_encoder(tmp_path).device == device
    load.assert_called_once_with(
        str(tmp_path), device=device, local_files_only=True, model_kwargs={"dtype": dtype}
    )


def test_cpu_batched_inputs_keep_prefix_and_order(local):
    torch, load = local
    torch.cuda.is_available.return_value = True
    model = open_encoder("local", "cpu")
    torch.cuda.is_available.assert_not_called()
    vectors = [[1.0, 0.0], [0.0, 1.0]]
    load.return_value.encode.return_value = vectors
    for batch in (
        ["task: search result | query: test", "task: search result | query: 测试"],
        [{"image": "b.jpg"}, {"image": "a.jpg"}],
    ):
        assert model.encode(batch, normalize_embeddings=True, batch_size=2) == vectors
        load.return_value.encode.assert_called_with(batch, normalize_embeddings=True, batch_size=2)


def test_video_keeps_order_and_segment_boundaries(local, tmp_path):
    _, load = local
    for index in range(3):
        Image.new("L", (8, 8), index).save(tmp_path / f"{index}.png")
    values = [{"video": [tmp_path / f"{i}.png" for i in order]} for order in ((2, 1), (0, 2, 1))]
    load.return_value.encode.return_value = [[1.0], [-1.0]]
    model = open_encoder("local")
    assert model.encode(values, truncate_dim=768) == [[1.0], [-1.0]]
    (batch,), options = load.return_value.encode.call_args
    frames = [[frame.getpixel((0, 0))[0] for frame in v["video"]] for v in batch]
    assert frames == [[2, 1], [0, 2, 1]]
    assert options == {
        "truncate_dim": 768,
        "processing_kwargs": {"video": {"do_sample_frames": False, "add_timestamps": False}},
    }
    load.return_value.supports.return_value = False
    with pytest.raises(ValueError, match="lacks video support"):
        model.encode(values)


@pytest.mark.parametrize("failure", ["load", "inference", "nan"])
def test_auto_retries_once_and_stays_on_cpu(local, failure):
    torch, load = local
    torch.backends.mps.is_available.return_value = True
    mps, cpu = Mock(), Mock()
    error = RuntimeError("unsupported kernel")
    load.side_effect = [error if failure == "load" else mps, cpu]
    mps.encode.side_effect = error if failure == "inference" else [[[float("nan")]]]
    cpu.encode.return_value = [[1.0]]

    def run_first_batch():
        model = open_encoder("local")
        assert model.encode(["one"]) == [[1.0]]
        return model

    with pytest.warns(RuntimeWarning, match="mps.*Retrying on CPU"):
        model = run_first_batch()
    assert model.device == "cpu"
    model.encode(["two"])
    assert cpu.encode.call_args_list == [call(["one"]), call(["two"])]
    assert [c.kwargs["device"] for c in load.call_args_list] == ["mps", "cpu"]


def test_explicit_device_never_falls_back(local):
    torch, load = local
    with pytest.raises(ValueError, match="cuda.*unavailable"):
        open_encoder("local", "cuda")
    load.assert_not_called()
    torch.cuda.is_available.return_value = True
    model = open_encoder("local", "cuda")
    load.return_value.encode.side_effect = RuntimeError("out of memory")
    with pytest.raises(RuntimeError, match="cuda.*out of memory"):
        model.encode(["text"])
    assert load.call_count == 1


def test_unusable_driver_in_auto_and_explicit_modes(local):
    torch, _ = local
    torch.cuda.is_available.side_effect = OSError("missing driver")
    with pytest.warns(RuntimeWarning, match="Skipping cuda.*missing driver"):
        assert open_encoder("local").device == "cpu"
    with pytest.raises(ValueError, match="cuda.*missing driver"):
        open_encoder("local", "cuda")

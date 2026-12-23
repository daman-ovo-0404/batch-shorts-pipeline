# CLI and interchange

Run `bsp COMMAND --help` for all flags. Paths in a shot manifest are relative to that manifest. Shell arguments are relative to the working directory. Outputs are separate run directories. `--protect` adds a read-only collection root to any writing command, including when the collection has multiple nested camera folders. Use it for all collections not otherwise supplied as directories. In a render manifest, `source_root` protects the whole tree and requires every shot to come from it. A failed run marked `.incomplete` is ineligible for downstream use. Retry in a new directory. Only an index checkpoint accepts an explicit resume.

## Model preflight

The operator must supply local model files for automatic transcription and semantic search. The synthetic demo tests neither feature. Copying the Skill alone does not install the CLI or models.

### Install the runtime

From the cloned repository root (the folder containing `pyproject.toml`), activate the virtual environment used for `bsp`. Run only the install lines you need. Pick one Whisper backend.

```sh
python -m pip install '.[faster]'    # CPU, CTranslate2 Whisper
python -m pip install '.[mlx]'       # Apple Silicon with Metal, MLX Whisper
python -m pip install '.[semantic]'  # CPU, visual search
```

For `open() got an unexpected keyword argument 'metadata_errors'`, reinstall `python -m pip install '.[faster]'` from the updated repository root. The CPU extra pins PyAV 16.1.0 because faster-whisper 1.2.1 failed to decode WAV with PyAV 19.1.0. Use a new run directory when retrying.

### Supply the weights

Switch to your production directory with the same virtual environment active. For transcription choose **one** of the two Whisper downloads. Download the third model only for visual search. Append `--dry-run` to a download command to preview files and transfer size.

```sh
python -m pip install "huggingface_hub>=1.0"

# CPU transcription, about 0.5 GB
hf download Systran/faster-whisper-small --revision 536b0662742c02347bc0e980a01041f333bce120 --local-dir models/whisper-ct2

# Apple Silicon transcription with Metal, about 1.6 GB
hf download mlx-community/whisper-large-v3-turbo --revision a4aaeec0636e6fef84abdcbe3544cb2bf7e9f6fb --local-dir models/whisper-mlx

# Visual search, about 1.5 GB
hf download google/embeddinggemma-2 --revision 914f7f89142e33e77833254d9c9b90c3cef7303b --local-dir models/image-text
```

These [Hugging Face CLI](https://huggingface.co/docs/huggingface_hub/en/guides/cli) commands download specific revisions. See the files for [Systran/faster-whisper-small](https://huggingface.co/Systran/faster-whisper-small/tree/536b0662742c02347bc0e980a01041f333bce120) · [mlx-community/whisper-large-v3-turbo](https://huggingface.co/mlx-community/whisper-large-v3-turbo/tree/a4aaeec0636e6fef84abdcbe3544cb2bf7e9f6fb) · [google/embeddinggemma-2](https://huggingface.co/google/embeddinggemma-2/tree/914f7f89142e33e77833254d9c9b90c3cef7303b).

To reuse an existing export, point `--model` at the actual directory using an absolute path. For offline use install dependencies first and transfer the complete model directory, including configuration, tokenizers and linked files. Record the model ID and revision when using a different export. Timing uses `script.json` and `narration/`. Search uses `footage/`.

| Feature | Local path | Required format |
| --- | --- | --- |
| CPU word timing | `models/whisper-ct2/` | CTranslate2 Whisper with configuration, weights and tokenizer. Use a multilingual model for Chinese. |
| Apple Silicon word timing | `models/whisper-mlx/` | MLX Whisper with its configuration and weights. Use `--backend mlx-whisper --model models/whisper-mlx`. |
| Visual search | `models/image-text/` | CPU-compatible Sentence Transformers image/text export with modules, processor, tokenizer, config and weights. |

### Verify each feature independently

- **Timing.** Follow [audio interchange](#audio-interchange-and-transcription) on a small batch of real speech. Set `--language zh` for Mandarin. Inspect each transcript for nonempty `word_timestamps`, compare `differences` with the script and listen against the generated captions. With [external timings](#captions) from the same final WAV, skip Whisper and pass that WAV to `subtitle --audio`.
- **Search.** Run [prepare](#picture-inventory), then [index and search](#optional-local-visual-search) using a scene you know is present. Check `hits` and watch the matching clips around the returned times. Without this model, review the sheets and original clips manually.
- **Troubleshooting.** For a missing path, check the working directory and `--model`. For an import error, check the active environment and installed extra. For load failures, check that the export is complete and matches the selected backend. Use fresh output directories for retries.

### Reproduce the model checks

The pinned models above were exercised on Apple Silicon with Python 3.12 in separate environments for speech and search. The download commands were checked with `--dry-run` and inference used local copies. These are small functional checks, not accuracy benchmarks.

- **Speech.** Both faster-whisper 1.2.1 with PyAV 16.1.0 and mlx-whisper 0.4.3 returned word times for a short Mandarin TTS recording at 1.25×. Each produced four caption cues. In the CPU run, the transcript contained `黄环` but the generated ASS kept the approved wording `缓缓`. Always check `differences` even when no cue is flagged.
- **Search.** The CPU run used sentence-transformers 6.1.0, transformers 5.19.0, torch 2.14.1 and torchvision 0.29.1. To repeat it, use the README demo's `runs/inventory` as `--prepared` for both index and search. Query `电视彩条测试图，整齐排列的竖直彩色条纹`. Among the two demo clips, `colors.mp4` ranked first. Resolve the model path from the demo directory.

## Picture inventory

```sh
bsp prepare --source footage --sampling uniform --samples 3 --output runs/media-v1
```

`inventory.csv` and `inventory.json` record paths, size, modification time, stream properties, duration and probe failures. `frames.json` maps each sampled JPEG to a source/time and hash. Sheet paths and frame IDs are in `contact_sheets.json`. Resolve frame and sheet image paths under the prepare run. `errors.json` lists probe and extraction failures, including partial coverage in a successful run. `collection.json` identifies the source tree and sampling settings. The default samples the earlier of the midpoint and six seconds. Uniform sampling places 1–30 frames inside each clip. Set `--font` to an installed font file for source labels in another script.

## Optional local visual search

Use the same model path for indexing and search. The encoder must accept an image path as `{"image": "frame.jpg"}` and text as a string via `SentenceTransformer.encode`. The CLI requests normalized vectors with `truncate_dim=768` and prefixes queries with `task: search result | query: `. Test any replacement model against these requirements before a large run. A text-only encoder cannot index frames.

```sh
bsp index --prepared runs/media-v1 --model models/image-text --output runs/index-v1
bsp search --prepared runs/media-v1 --model models/image-text --index-dir runs/index-v1 --query 'colored lights above the stage' --top 8
```

If indexing stopped early, rerun the same index command with `--resume`. Each frame commits a normalized vector to SQLite. Resume verifies the model path and content digest, full frame manifest, frame bytes, source membership, paths, sizes and modification times, vector dimensions and checkpoint positions. Search requires a complete matching index. Re-prepare after a source or sampling change; start a fresh index for a new model. File metadata checks for large camera originals are distinct from the content hashes for model files and sampled images. Search prints JSON containing rank, score, source and requested sample time. Verify selected actions by playing the source.

## Audio interchange and transcription

Save approved copy in `script.json`. Only `id` and `text` are required for each item. Keep the title and revision for traceability. A revision label alone does not trigger a text mismatch.

```json
{"revision":"v1","items":[{"id":"01","title":"Doors open","text":"Lights on."}]}
```

IDs are unique across case variants, 1–80 ASCII characters, start alphanumeric, and may contain dots, hyphens and underscores. Match each item to `narration/ID.wav`. An imported WAV can be a recording or the decoded output of any TTS. Preserve original-speed audio and the voice, script revision, generation settings and pronunciation notes.

For automated imports a producer can write `voice-record.json` beside the WAVs. Its `items` array contains an `id`, exact approved `text` and lowercase hexadecimal `audio_sha256` for each file. The CLI checks all three when the ledger is present. On a first import of unlabeled WAVs it reports that the pairings need listening verification. A hash can identify a recording; it cannot establish what a speaker said.

```sh
bsp tempo --input script.json --audio-dir narration --speed 1.25 --output runs/audio-v1
bsp transcribe --input script.json --audio-dir runs/audio-v1 --backend faster-whisper --model models/whisper-ct2 --language en --output runs/words-v1
bsp subtitle --input runs/words-v1/01.json --output runs/captions-01-v1
```

`tempo` supports 0.5–2.0 and writes mono PCM WAV plus `tempo-record.json` with input/output hashes, exact text, speed and sample rate. Use 1 for a speed-preserving ingest. For a single recording use `--file narration/take.wav --id 01 --text 'Lights on.'` instead of the batch flags. When processing a managed tempo run, single-file mode can inherit the matching approved text from its ledger.

Select a CTranslate2 Whisper model directory for `faster-whisper` or an MLX-format Whisper directory with `--backend mlx-whisper`. MLX requires Apple silicon and Metal access. Supply `--language` or allow automatic detection. Each per-ID JSON includes the approved text, recognized text, differences when copy was supplied, word/start/end entries in seconds, backend, model and final audio fingerprint.

## Captions

`subtitle` requires a single JSON with `id`, nonempty `expected` and `word_timestamps` entries such as `{"word":"Lights","start":0.1,"end":0.6}`. Use the transcript's audio path or explicitly pass `--audio final.wav` for externally supplied timings. Timestamps must describe that exact final recording. With no bound audio, a standalone caption draft can be inspected; rendering it with voice requires a matching fingerprint.

Set width and height to the render canvas. Choose `--font`, `--font-size`, `--margin-x` and `--margin-bottom` for the actual font and occupied picture area. The default removes sentence punctuation, preserves decimals and embedded model separators and estimates line widths. `--punctuation keep` keeps sentence punctuation. Character matches anchor timings; missing anchors interpolate. Each report gives the approved text, cue text, start/end and match ratio. `low_match` means below 0.60; `short_duration` means under 0.45 seconds. Zero matching characters stops alignment.

## Shot manifest and rendering

Use the bundled `examples/sample-event/shots.json` from the repository as a complete example. Required: a nonempty `shots` array. Each shot needs `source` and positive `duration` in seconds. Optional: `start` (default 0), `display` (`crop` or `fit`), horizontal `center` (0–1, default 0.5), and `lut` (path to a .cube file). Fractional cut positions snap cumulatively to the next output frame. Source audio is discarded. The default output is 720×1280 at 25 fps; width and height must be even. Integer, decimal and rational-string frame rates are supported.

Use top-level `id` and `script` to bind the manifest to an item in the approved script. Voice and music accept paths or objects with `source` and optional `gain_db`. Only music may specify `"loop": true`. The shot timeline must cover all narration. Set `subtitles` to the generated ASS path; its sibling quality JSON validates ID, text, canvas and hashes. To import an externally authored ASS, use an object with `source` and the matching final voice's `audio_sha256`. Check external subtitle content and canvas yourself.

```sh
bsp render shots.json --output runs/review-01-v1
```

Output is `ID.mp4` plus `render-record.json`. The encoder uses H.264/yuv420p, AAC stereo at 48 kHz when audio is present, and fast-start MP4. The receipt includes frame count, rate, input fingerprints and full-decode status. The manifest and referenced assets, model versions, FFmpeg build and fonts belong with the project archive. Reuse a pinned runtime for reproducibility across machines.

For a batch of verified manifests named by ID, allocate one directory per output and fail visibly on any error:

```sh
for plan in plans/*.json; do
  id=$(basename "$plan" .json)
  bsp render "$plan" --output "runs/review-v2/$id" || exit 1
done
```

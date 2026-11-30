# CLI and interchange

Run `bsp COMMAND --help` for all flags. Paths in a shot manifest are relative to that manifest. Shell arguments are relative to the working directory. Outputs are separate run directories. `--protect` adds a read-only collection root to any writing command, including when the collection has multiple nested camera folders. Use it for all collections not otherwise supplied as directories. In a render manifest, `source_root` protects the whole tree and requires every shot to come from it. A failed run marked `.incomplete` is ineligible for downstream use. Retry in a new directory. Only an index checkpoint accepts an explicit resume.

## Picture inventory

```sh
bsp prepare --source footage --sampling uniform --samples 3 --output runs/media-v1
```

`inventory.csv` and `inventory.json` record paths, size, modification time, stream properties, duration and probe failures. `frames.json` maps each sampled JPEG to a source/time and hash. Sheet paths and frame IDs are in `contact_sheets.json`. Resolve frame and sheet image paths under the prepare run. `errors.json` lists probe and extraction failures, including partial coverage in a successful run. `collection.json` identifies the source tree and sampling settings. The default samples the earlier of the midpoint and six seconds. Uniform sampling places 1–30 frames inside each clip. Set `--font` to an installed font file for source labels in another script.

## Optional local visual search

Install the semantic extra and supply an image/text-capable local EmbeddingGemma 2 checkpoint with its processor, tokenizer, weights and Sentence Transformers modules. A text-only encoder cannot index frames.

```sh
bsp index --prepared runs/media-v1 --model models/image-text --output runs/index-v1
bsp index --prepared runs/media-v1 --model models/image-text --output runs/index-v1 --resume
bsp search --prepared runs/media-v1 --model models/image-text --index-dir runs/index-v1 --query 'colored lights above the stage' --top 8
```

Each frame commits a normalized vector to SQLite. Resume verifies the model path and content digest, full frame manifest, frame bytes, source membership, paths, sizes and modification times, vector dimensions and checkpoint positions. Search requires a complete matching index. Re-prepare after a source or sampling change; start a fresh index for a new model. File metadata checks for large camera originals are distinct from the content hashes for model files and sampled images. Search prints JSON containing rank, score, source and requested sample time. Verify selected actions by playing the source.

## Audio interchange and transcription

Batch script format is `{"items":[{"id":"01","title":"Doors open","text":"Lights on."}]}`. IDs are unique across case variants, 1–80 ASCII characters, start alphanumeric, and may contain dots, hyphens and underscores. Match each item to `narration/ID.wav`. An imported WAV can be a recording or the decoded output of any TTS. Preserve original-speed audio and the voice, script revision, generation settings and pronunciation notes.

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

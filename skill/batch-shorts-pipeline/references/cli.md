# CLI and interchange

Run `bsp COMMAND --help` for all flags. Paths in a shot manifest are relative to that manifest. Shell arguments are relative to the working directory. Outputs are separate run directories. `--protect` adds a read-only collection root to any writing command, including when the collection has multiple nested camera folders. Use it for all collections not otherwise supplied as directories. In a render manifest, `source_root` protects the whole tree and requires every shot to come from it. A failed run marked `.incomplete` is ineligible for downstream use. Retry in a new directory. Only an index checkpoint accepts an explicit resume.

## Picture inventory

```sh
bsp prepare --source footage --sampling uniform --samples 3 --output runs/media-v1
```

`inventory.csv` and `inventory.json` record paths, size, modification time, stream properties, duration and probe failures. `frames.json` maps each sampled JPEG to a source/time and hash. Sheet paths and frame IDs are in `contact_sheets.json`. Resolve frame and sheet image paths under the prepare run. `errors.json` lists probe and extraction failures, including partial coverage in a successful run. `collection.json` identifies the source tree and sampling settings. The default samples the earlier of the midpoint and six seconds. Uniform sampling places 1–30 frames inside each clip. For montages, try `--sampling adaptive --samples 6`. This spends one low-resolution decode pass per video to locate candidate cuts, samples inside those shots and spreads any remaining budget over time. There may be fewer samples than the 1–30 frame budget. If the scan fails, see `stage=scene_scan` and the uniform fallback in `errors.json`. Inspect transitions manually for flashes, fades and missed cuts.

New runs store the decoded presentation time in `time_seconds` and the requested seek in `requested_time_seconds` if it differs. Re-prepare old runs before checking close cut boundaries. Set `--font` to an installed font file for source labels in another script.

## Optional local visual search

Install the semantic extra and supply an image/text-capable local EmbeddingGemma 2 checkpoint with its processor, tokenizer, weights and Sentence Transformers modules. A text-only encoder cannot index frames.

```sh
bsp index --prepared runs/media-v1 --model models/image-text --output runs/index-v1
bsp index --prepared runs/media-v1 --model models/image-text --output runs/index-v1 --resume
bsp search --prepared runs/media-v1 --model models/image-text --index-dir runs/index-v1 --query 'colored lights above the stage' --top 8
```

Index and search accept `--device auto|cuda|mps|cpu` and `--batch-size 1..128` (default 4). Auto prefers CUDA, then MPS, and retries on CPU if an accelerator fails. An explicitly selected device fails visibly. Reduce the batch size if memory is tight.

Index writes one atomic SQLite transaction per batch. Resume checks model path and bytes, preparation settings, frame manifest, JPEG bytes, source membership and metadata, vector dimensions and checkpoint positions. Re-prepare if the source collection or sampling changes. Start a new index for a new model or grouping. Repeat the original `--clip-frames` setting on resume. Changing batch size is safe.

The default `--clip-frames 1` keeps frame-only indexes compatible. For video-capable models try `--clip-frames 3` (2–16) in a fresh index. Non-overlapping groups stay within a single file and any detected shot boundaries. An isolated frame is indexed as an image. Search reads the grouping from the index. A hit includes a representative frame, the ordered `frame_ids` and `sample_times` when grouped. These are sampled frames without audio. Check the original for motion and context.

### Batch retrieval and shot checks

Use one input mode per invocation. A single `--query` keeps the top-level `hits` array. For `--queries queries.json`, give each item a unique ID and a concrete visual description. The model loads once and repeated descriptions are encoded once.

```json
{"items":[{"id":"01-1","query":"close-up of blue ripples"},{"id":"02-1","query":"orange rings rotating"}]}
```

For `--manifest`, give every shot its own visual description. Paths in each plan resolve relative to the plan. Use distinct plan IDs when checking several in one invocation.

```json
{"id":"01","shots":[{"source":"footage/A.mp4","start":1.2,"duration":2.8,"query":"close-up of blue ripples"}]}
```

```sh
bsp search --prepared runs/media-v1 --model models/image-text --index-dir runs/index-v1 \
  --queries queries.json --top 5
bsp search --prepared runs/media-v1 --model models/image-text --index-dir runs/index-v1 \
  --manifest shots.json --top 3
```

Each result in `results` has an ID, query, status, best unfiltered score and ranked hits. For manifest checks the ID is the plan ID followed by a dot and the one-based shot number. All sample times of a candidate must lie inside that shot's source interval, including the start and excluding the end. One hit provides evidence at the sampled time only.

| Status | Agent action |
| --- | --- |
| `candidates` | Inspect the source around the hit before selecting it. |
| `no_coverage` | No eligible indexed sample. Check the collection, increase sampling or use shorter windows. |
| `excluded_source` | This shot uses a prohibited source. Replace it. |
| `ambiguous` | Compare the two files in `review_candidates`. Check the action in motion. |
| `below_threshold` | Check the query and try another source. The best score is preserved and hits are empty. |

Use `--exclude-source PATH` for each forbidden file or directory in both retrieval and shot checks. CLI paths resolve from the current working directory. The option requires at least one indexed file under each supplied path. Exclusions are per invocation.

When a near tie could reverse the meaning, pass `--min-margin` with `--query` or `--queries`. This compares the best scores from two distinct source files even with `--top 1`. If their difference is smaller than the requested margin, `hits` is empty and both options appear in `review_candidates`. With just one eligible file, `source_margin` is null and this filter has no effect. Skip it for interchangeable shots. A fixed `--manifest` shot has only one source and does not accept this option.

Cosine scores depend on the model, language, grouping and collection. Use the [retrieval check](../../../examples/retrieval-check/README.md) on labeled cases with similar distractors and absent shots. Set `CUTOFF` from a separate calibration set. Omit the threshold during exploration.

```sh
bsp search --prepared runs/media-v1 --model models/image-text --index-dir runs/index-v1 \
  --manifest shots.json --min-score "$CUTOFF" --require-match && \
  bsp render shots.json --output runs/review --protect footage
```

With `--require-match` the CLI requires `--min-score`, prints the full report, then exits 2 if any result has no hits. Normal searches may return empty hits with exit 0. Invalid input or an incomplete index fails the command. Recheck plans after editing. Direct rendering has no model dependency and performs no visual similarity checks.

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

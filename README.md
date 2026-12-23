# batch-shorts-pipeline

[![License: MITNC-1.0](https://img.shields.io/badge/License-MITNC--1.0-red.svg)](LICENSE)

Turn a drive full of raw event, launch, or field footage and a batch of approved scripts into short videos you can actually audit and re-render.

`batch-shorts-pipeline` (CLI alias: `bsp`) is a local FFmpeg production CLI and an [AI Agent Skill](skill/batch-shorts-pipeline/SKILL.md) for Codex, Claude Code, Cursor, and Cindy.

[简体中文](README.zh-CN.md) · [Copy the guided prompt](#copy-this-prompt-into-your-agent) · [Workflow Guide](skill/batch-shorts-pipeline/references/workflow.md) · [CLI & Data Contracts](skill/batch-shorts-pipeline/references/cli.md)

---

## Why this exists

Most open-source short-video scripts either chop one podcast into clips or stitch stock footage onto an LLM-generated script. That breaks down fast on real brand, conference, or product-launch shoots:

- You have dozens or hundreds of raw camera files sitting on an external drive that **must stay read-only**.
- Copy gets revised mid-production, and if the old WAV or caption file sneaks into a render under the same video ID, you ship a mismatched cut.
- Whisper gets timing right, **but mangles product names, model numbers, and proper nouns**—you cannot burn raw ASR text onto an official video.
- Speeding up narration shouldn't speed up the footage or the background music.

`batch-shorts-pipeline` separates the deterministic engineering from editorial judgment so you (or your coding agent) can batch-produce short videos without losing track of what came from where:

- **Source footage stays untouched.** Every sampled frame and contact-sheet thumbnail carries its original clip path and timestamp. Optional local visual search gives you ranked candidates in SQLite—you still check the real clip before locking a cut.
- **Captions always use your approved script.** Whisper only provides word timestamps. `bsp subtitle` aligns your exact copy onto those timestamps, keeps decimals and model tokens intact when stripping punctuation, and flags low-match or too-short cues in a quality report.
- **Stale revisions fail before render.** Every stage writes to a brand-new run directory (never silently overwriting an earlier take). Audio, transcript, and subtitle SHA-256 fingerprints are checked before FFmpeg runs.
- **One JSON shot list reproduces the edit.** Each cut declares its source file, in-point, duration, `crop` center or blurred-background `fit`, and optional `.cube` LUT. Only narration gets pitch-preserving `atempo`; video and BGM stay at 1× speed. After encoding, `bsp render` decodes the full MP4 end-to-end before writing `render-record.json`.

```mermaid
flowchart LR
  Footage[Read-only Footage] --> Prepare[bsp prepare<br/>inventory + contact sheets]
  Prepare --> Search[Optional: bsp index / search<br/>local image/text encoder]
  Prepare --> Shots[JSON Shot Manifest]
  Search --> Shots

  Script[Approved Script + WAVs] --> Tempo[bsp tempo<br/>pitch-safe narration speed]
  Tempo --> ASR[bsp transcribe<br/>Whisper word times]
  Script --> Sub[bsp subtitle<br/>approved copy -> ASS + QA]
  ASR --> Sub

  Shots --> Render[bsp render<br/>FFmpeg + full decode check]
  Tempo --> Render
  Sub --> Render
```

---

## Copy this prompt into your agent

Use an agent that can read local files and run terminal commands. The first run needs only the repository link. You can start without installing the Skill, supplying footage or downloading models.

```text
Walk me through https://github.com/daman-ovo-0404/batch-shorts-pipeline from scratch.
Run the commands locally. After each step, briefly explain what you did and how
you checked it. Complete steps 1 and 2 now. Wait for my footage before steps 3–5.

1. Use the existing checkout or clone main. Read README.md and
   skill/batch-shorts-pipeline/SKILL.md. Check Python 3.10+, FFmpeg and FFprobe.
   Install the core package in a virtual environment and run bsp --help.
   Skip model downloads for now.

2. Generate the demo media and run prepare, tempo, subtitle and render as
   documented. If demo already exists, choose a new demo directory.
   Give me the local paths to 01.mp4 and render-record.json. Check duration,
   dimensions and full_decode. Explain what remains untested and wait for my files.

3. Create a production folder outside my read-only footage. Make contact sheets
   and summarize the available shots. Preserve any approved script verbatim.
   If I have only a brief, draft one 20-second vertical voiceover using my sources.
   Separate unsupported claims and shot notes. Wait for approval before saving
   the new copy to script.json as item 01.

4. Use my recording or my chosen TTS to prepare narration/01.wav. If neither
   is available, explain what I need to supply. Check for existing models and
   follow the README to set up one Whisper backend if needed. Transcribe the
   final-speed WAV and align captions to the approved text. Flag differences
   and give me the timestamps to listen to again.

5. Select shots from the contact sheets. For a large collection, set up the
   image/text model and use index and search to find candidates. Watch the
   source clips, match shots to sentences and write shots.json. Render one
   9:16 review cut. Give me 01.mp4, the shot list, caption report and decode
   record. Wait for my review before producing a batch.

If blocked, identify the failed step, exact error and what is needed next.
Never substitute demo audio or invented timings for real speech. Do not publish.
```

**A successful first run** gives you a 2.4-second, 360×640 vertical clip. The test pattern cuts to color bars, the captions read “Lights on” and “Doors open”, and the record says `"full_decode": "passed"`. Expect test tones. Speech recognition and visual search need separate checks.

Here’s how to continue with your own footage and brief.

> My clips are in `footage/` and my notes are in `brief.md` in the current folder. Continue with step 3. Write 20 seconds for a first-time visitor about one detail worth seeing at the entrance. Show me the draft and matching frames first. I’ll record the narration after approval.

## Choose your starting point

- **Demo** uses tones and supplied timings. It exercises neither speech recognition nor visual search. Install dependencies before going offline.
- **Your footage** requires [scripts and narration](#scripts-and-narration). Deploy local Whisper for automatic word timing and a local image/text encoder for semantic search. See [model setup and verification](#model-setup-and-verification).

## 60-Second Offline Demo

Requires **Python 3.10+** and **FFmpeg / FFprobe** on `PATH` (with `libx264`, AAC, `libass`, and `lut3d`). The core install only pulls in `Pillow`.

```sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install .

# Generate two synthetic clips, mock narration WAVs, a music bed, and sample timing JSON
python examples/sample-event/make_demo.py demo
cd demo

# 1. Inventory footage and build time-coded contact sheets
bsp prepare --source footage --output runs/inventory

# 2. Pitch-preserving 1.25x narration (source WAVs stay untouched)
bsp tempo --input script.json --audio-dir narration --speed 1.25 --output runs/tempo

# 3. Align approved copy to word timestamps -> ASS + per-cue QA report
bsp subtitle --input timing.json --audio runs/tempo/01.wav \
  --width 360 --height 640 --font-size 25 --margin-bottom 65 \
  --output runs/captions

# 4. Render 01.mp4 and verify full decode
bsp render shots.json --output runs/review
```

Play `demo/runs/review/01.mp4` and open `demo/runs/review/render-record.json` to see the exact stream checks and input fingerprints.

### What a shot manifest looks like

`examples/sample-event/shots.json` is all `bsp render` needs to rebuild a cut deterministically:

```json
{
  "id": "01",
  "script": "script.json",
  "source_root": "footage",
  "width": 360,
  "height": 640,
  "fps": 25,
  "shots": [
    {"source": "footage/lights.mp4", "start": 0.2, "duration": 1.2, "display": "crop", "center": 0.35},
    {"source": "footage/colors.mp4", "start": 0.4, "duration": 1.2, "display": "fit"}
  ],
  "voice": "runs/tempo/01.wav",
  "music": {"source": "music/bed.wav", "gain_db": -22, "loop": true},
  "subtitles": "runs/captions/01.ass"
}
```

Add `"lut": "color/rec709.cube"` to any individual shot that came off a Log camera.

---

## Commands

Run `bsp <command> --help` for full flags, or see [CLI & Data Contracts](skill/batch-shorts-pipeline/references/cli.md).

| Command | What it does | Key outputs |
| :--- | :--- | :--- |
| `bsp prepare` | Probes all clips, samples representative or `--sampling uniform` frames, and builds contact sheets | `inventory.csv/json`, `frames.json`, `contact_sheets/`, `errors.json` |
| `bsp index` | Encodes prepared frames into a local SQLite vector index (supports `--resume` with strict consistency checks) | Resumable SQLite index |
| `bsp search` | Searches the local index with a text query and prints ranked candidate clips + timestamps as JSON | Ranked candidate list on `stdout` |
| `bsp tempo` | Adjusts narration speed (`0.5`–`2.0`, pitch-preserved) for one file or an `ID.wav` batch | Final WAVs + `tempo-record.json` |
| `bsp transcribe` | Extracts word-level timestamps from final-speed WAVs using local Whisper (`faster-whisper` or `mlx-whisper`) | Per-ID transcript JSON + diff vs approved copy |
| `bsp subtitle` | Force-aligns approved copy onto word timestamps and checks caption quality | `ID.ass` + per-cue QA report (`low_match`, `short_duration`) |
| `bsp render` | Cuts, crops/fits, applies optional LUTs, burns ASS, mixes audio, encodes H.264/AAC, and decodes the full output | `ID.mp4` + `render-record.json` |

## Scripts and narration

**Already approved?** Preserve the exact copy, order, IDs and revision. **Starting from a brief?** Use the current agent to [draft and review](skill/batch-shorts-pipeline/references/workflow.md#draft-and-approve). No additional writing model is needed. For example, ask the agent to do the following.

> Use the event notes to draft two 20-second voiceovers for first-time viewers. Cover one highlight per clip. List sources, suggested shots and unsupported claims separately. Show me the drafts before preparing script.json.

Keep drafts in a separate file such as `draft-v1.md`. Once the editor confirms a revision and IDs, export only approved items to `script.json`. Keep sources and shot notes out of the spoken text. The CLI does not write, approve or voice scripts.

Use [script.json](examples/sample-event/script.json) as a template. Each item requires a unique string `id` and nonempty spoken `text`. Title and revision are metadata. Changing the revision label alone does not trigger a text mismatch.

Record or export original-speed `narration/01.wav`, `narration/02.wav`, etc. Verify unbound recordings by ear. After a rewrite, preserve the previous version, confirm the changed items and update narration, timing, captions and shot lengths. Whisper supplies timing while approved text supplies the captions.

## Model setup and verification

**Operators must supply local weights for each model-backed feature.** The following commands install libraries only. The repository does not ship checkpoints and the CLI does not fetch them. Run from the repository root in the active virtual environment:

```sh
# Optional visual search
python -m pip install '.[semantic]'

# Local Whisper word timestamps — pick your platform:
python -m pip install '.[faster]'   # CPU / cross-platform (CTranslate2 models)
python -m pip install '.[mlx]'      # Apple Silicon with Metal (MLX models)
```

The CPU extra pins PyAV 16.1.0. If an older installation reports an unexpected `metadata_errors` argument, reinstall `python -m pip install '.[faster]'` from the updated repository root and retry in a fresh output directory.

### Download the models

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

To reuse an existing export, point `--model` at the actual directory using an absolute path. For offline use install dependencies first and transfer the complete model directory, including configuration, tokenizers and linked files. See [required files and troubleshooting](skill/batch-shorts-pipeline/references/cli.md#supply-the-weights).

- **Timing** requires one backend. Use multilingual CTranslate2 Whisper in `models/whisper-ct2/` with the faster extra, or MLX Whisper in `models/whisper-mlx/` with the mlx extra on Apple Silicon. For MLX change both `--backend` to `mlx-whisper` and `--model` accordingly. Skip transcription only with [word timings](skill/batch-shorts-pipeline/references/cli.md#captions) matching the final WAV.
- **Search** requires the semantic extra and a CPU-compatible Sentence Transformers image/text model in `models/image-text/`, including weights, config, processor, tokenizer and modules. For EmbeddingGemma 2, check that the specific export supports [image and text inputs](skill/batch-shorts-pipeline/references/cli.md#optional-local-visual-search). Text-only models cannot index images. For manual selection use contact sheets and source footage instead.

Run each check independently from the production directory.

See [tested versions and reproduction steps](skill/batch-shorts-pipeline/references/cli.md#reproduce-the-model-checks). The demo clips work for search. Use recorded speech or TTS for transcription.

### Verify transcription

Use `script.json` and real, matching recordings under `narration/`. This example uses Mandarin and 1.25× narration. Change the language to match the audio and use `--speed 1` to keep the original pace.

```sh
bsp tempo --input script.json --audio-dir narration --speed 1.25 --output runs/audio-v1
bsp transcribe --input script.json --audio-dir runs/audio-v1 --backend faster-whisper --model models/whisper-ct2 --language zh --output runs/words-v1
bsp subtitle --input runs/words-v1/01.json --output runs/captions-01-v1
```

Check nonempty `word_timestamps` in every `runs/words-v1/ID.json`. Review `differences` and compare captions with the audio. Repeat the subtitle step per ID with fresh outputs. For external timings, skip transcription, use the timing file as the subtitle input and add `--audio runs/audio-v1/01.wav` for item 01.

### Verify visual search

Put a few real clips under `footage/`. Replace the stage lighting query with a scene you know is present. Use the same model path for indexing and search.

```sh
bsp prepare --source footage --output runs/media-v1
bsp index --prepared runs/media-v1 --model models/image-text --output runs/index-v1
bsp search --prepared runs/media-v1 --model models/image-text --index-dir runs/index-v1 --query '舞台灯光' --top 3
```

Check nonempty search `hits` against source clips at their timestamps. For a missing model directory check the working directory and `--model` path. An empty folder cannot load a model. Retry with fresh output directories.

---

## Use with an AI Agent

This repo ships a ready-to-use Agent Skill in `skill/batch-shorts-pipeline/` (`SKILL.md` plus full workflow and CLI references). Make sure `bsp` is on the agent's `PATH`, then copy the skill folder into your agent's project skills directory:

```sh
# Codex / Cindy
mkdir -p .agents/skills && cp -R skill/batch-shorts-pipeline .agents/skills/

# Claude Code
mkdir -p .claude/skills && cp -R skill/batch-shorts-pipeline .claude/skills/

# Cursor
mkdir -p .cursor/skills && cp -R skill/batch-shorts-pipeline .cursor/skills/
```

Once installed, open a new session and use the [guided prompt](#copy-this-prompt-into-your-agent).

---

## Honest boundaries

- **No blind auto-editing.** Semantic search nominates frames; you (or the agent inspecting source clips) still verify identity, action, and framing before writing `shots.json`.
- **No cloud lock-in.** Everything runs locally with FFmpeg and your own WAVs/models.
- **Technical checks are not editorial sign-off.** `render-record.json` proves the file decodes cleanly and matches the intended script/audio fingerprints—you still watch and listen at 1× speed before publishing.

---

## Development

```sh
python -m pip install -e '.[test]'
python -m pytest -q
```

The test suite synthesizes temporary media with FFmpeg, exercises both Whisper adapters with fixtures, tests index interruption/staleness detection, and runs a real encode + full-decode smoke test (crop, fit, LUT, burned ASS, narration, and looping music) without downloading any model weights.

---

## License

This version uses [MITNC-1.0](LICENSE). Previously released MIT versions remain under their original license. Third-party materials retain their own licenses.

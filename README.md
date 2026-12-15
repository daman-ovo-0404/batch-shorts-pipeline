# batch-shorts-pipeline

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)

Turn a drive full of raw event, launch, or field footage and a batch of approved scripts into short videos you can actually audit and re-render.

`batch-shorts-pipeline` (CLI alias: `bsp`) is a local FFmpeg production CLI and an [AI Agent Skill](skill/batch-shorts-pipeline/SKILL.md) for Codex, Claude Code, Cursor, and Cindy.

[简体中文](README.zh-CN.md) · [Workflow Guide](skill/batch-shorts-pipeline/references/workflow.md) · [CLI & Data Contracts](skill/batch-shorts-pipeline/references/cli.md)

---

## Why this exists

Most open-source short-video scripts either chop one podcast into clips or stitch stock footage onto an LLM-generated script. That breaks down fast on real brand, conference, or product-launch shoots:

- You have dozens or hundreds of raw camera files sitting on an external drive that **must stay read-only**.
- Copy gets revised mid-production, and if the old WAV or caption file sneaks into a render under the same video ID, you ship a mismatched cut.
- Whisper gets timing right, **but mangles product names, model numbers, and proper nouns**—you cannot burn raw ASR text onto an official video.
- Speeding up narration shouldn't speed up the footage or the background music.

`batch-shorts-pipeline` separates the deterministic engineering from editorial judgment so you (or your coding agent) can batch-produce short videos without losing track of what came from where:

- **Source footage stays untouched.** Every sampled frame and contact-sheet thumbnail carries its original clip path and timestamp. Optional local visual search (EmbeddingGemma 2) gives you ranked candidates in SQLite—you still check the real clip before locking a cut.
- **Captions always use your approved script.** Whisper only provides word timestamps. `bsp subtitle` aligns your exact copy onto those timestamps, keeps decimals and model tokens intact when stripping punctuation, and flags low-match or too-short cues in a quality report.
- **Stale revisions fail before render.** Every stage writes to a brand-new run directory (never silently overwriting an earlier take). Audio, transcript, and subtitle SHA-256 fingerprints are checked before FFmpeg runs.
- **One JSON shot list reproduces the edit.** Each cut declares its source file, in-point, duration, `crop` center or blurred-background `fit`, and optional `.cube` LUT. Only narration gets pitch-preserving `atempo`; video and BGM stay at 1× speed. After encoding, `bsp render` decodes the full MP4 end-to-end before writing `render-record.json`.

```mermaid
flowchart LR
  Footage[Read-only Footage] --> Prepare[bsp prepare<br/>inventory + contact sheets]
  Prepare --> Search[Optional: bsp index / search<br/>local EmbeddingGemma 2]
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

## 60-Second Offline Demo

Requires **Python 3.10+** and **FFmpeg / FFprobe 5.1+** on `PATH` (with `libx264`, AAC, `libass`, and `lut3d`). The core install only pulls in `Pillow`.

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
| `bsp prepare` | Probes all clips, samples representative, uniform or adaptive frames, and builds contact sheets | `inventory.csv/json`, `frames.json`, `contact_sheets/`, `errors.json` |
| `bsp index` | Batch-encodes stills or ordered frame sequences into a local SQLite index (supports `--resume` with strict consistency checks) | Resumable SQLite index |
| `bsp search` | Searches by text in batches or checks a proposed cut within each shot’s source and timestamps | Ranked candidate list on `stdout` |
| `bsp tempo` | Adjusts narration speed (`0.5`–`2.0`, pitch-preserved) for one file or an `ID.wav` batch | Final WAVs + `tempo-record.json` |
| `bsp transcribe` | Extracts word-level timestamps from final-speed WAVs using local Whisper (`faster-whisper` or `mlx-whisper`) | Per-ID transcript JSON + diff vs approved copy |
| `bsp subtitle` | Force-aligns approved copy onto word timestamps and checks caption quality | `ID.ass` + per-cue QA report (`low_match`, `short_duration`) |
| `bsp render` | Cuts, crops/fits, applies optional LUTs, burns ASS, mixes audio, encodes H.264/AAC, and decodes the full output | `ID.mp4` + `render-record.json` |

### Optional local backends (semantic search & Whisper)

The CLI stays lightweight by default and never downloads model weights behind your back. Install extras only when you need them:

```sh
# Local multimodal visual search (EmbeddingGemma 2)
python -m pip install '.[semantic]'

# Local Whisper word timestamps — pick your platform:
python -m pip install '.[faster]'   # CPU / cross-platform (CTranslate2 models)
python -m pip install '.[mlx]'      # Apple Silicon with Metal (MLX models)
```

For voiceovers, bring your own recorded WAVs or export `ID.wav` files from any TTS you prefer (local Qwen3-TTS, OpenAI TTS, Edge-TTS, ElevenLabs, etc.).

### Find footage and check proposed cuts

Describe what the camera can see. Save the following as `queries.json` to run both searches with one model load.

```json
{"items":[{"id":"01-1","query":"people taking photos at the stand"},{"id":"01-2","query":"close-up of a white bike's instrument panel"}]}
```

```sh
bsp prepare --source footage --sampling adaptive --samples 6 --output runs/media
bsp index --prepared runs/media --model models/image-text --output runs/index
bsp search --prepared runs/media --model models/image-text --index-dir runs/index \
  --queries queries.json --top 5
```

- Adaptive sampling spends an extra decode pass on scene changes. The default remains one representative frame. Index and search default to batches of four on CUDA, Apple MPS or CPU. Try `--batch-size 1` on memory-constrained devices. Test `--clip-frames 3` in a separate index with a video-capable model.
- After selecting clips, put a visual `query` in each shot. Replace `--queries queries.json` with `--manifest shots.json` to check only samples inside each proposed source interval. Pass multiple manifests together. Exclude known off-brief footage with `--exclude-source`.
- When two near-identical clips could show opposite actions, try `--min-margin` with `--query` or `--queries`. Close calls move into `review_candidates` for source playback. Avoid this filter for interchangeable B-roll.
- [Calibrate on labeled examples](examples/retrieval-check/README.md). With `--min-score` and `--require-match`, search returns exit code 2 for low scores, excluded sources or missing coverage. Chain render with `&&` to stop on these cases. A standalone render still performs technical checks only. Confirm event, model and action against the originals.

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

Open a new session and ask:

> "Use `batch-shorts-pipeline` to inventory `./raw_footage`, build contact sheets, and put together one review cut for item `01` in `script.json`."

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

[MIT](LICENSE)

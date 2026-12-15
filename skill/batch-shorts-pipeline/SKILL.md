---
name: batch-shorts-pipeline
description: Produce traceable batches of short videos from field footage, approved scripts and narration. Use for event recap editing, footage inventories, time-coded shot selection, word-aligned captions, reproducible FFmpeg renders and review handoff.
---

# Batch Shorts Pipeline

Use the installed `batch-shorts-pipeline` CLI (alias `bsp`). Keep camera originals and original-speed narration read-only. Allocate a new directory outside source collections for each production step and revision. Pass collection roots to `--protect` when a step only knows individual input files.

Start from the requested script revision. Record item IDs, exact copy, fact sources, delivery format, music scope and unresolved claims. Inventory footage and create time-coded sheets before choosing shots. If a compatible local model is available, batch concrete visual descriptions with `search --queries`. Mark each selected shot with its visual `query` and check the proposed intervals together using `search --manifest`. Reuse explicit exclusions for known off-brief footage in both steps. Inspect original clips on both sides of each proposed cut to verify identity, action, date and framing. Resolve gaps by trying alternate shots or resampling before asking for missing material. Never invent a cutoff or treat similarity as editorial approval.

Build one review cut that exercises the hardest shots or pronunciations. Retain original WAVs. Bind final narration to script and speed, transcribe the final WAV, then align captions from approved text. Rebuild dependent narration, timing, subtitles and shot decisions after a change. Use matching old and new sentence times when recutting an existing edit.

Follow [workflow.md](references/workflow.md) for shot selection, recuts and batch review. Follow [cli.md](references/cli.md) for command contracts, WAV interchange and failure recovery. Deliver the MP4 with its manifest, revision and completed checks. Record full-speed listening/viewing, editorial acceptance, delivery and publication as separate events.

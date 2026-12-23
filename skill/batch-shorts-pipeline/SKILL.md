---
name: batch-shorts-pipeline
description: Draft short-video scripts from a brief or use approved copy to produce review cuts from field footage. Use for local Whisper setup, visual search, time-coded shot selection, caption alignment, batch rendering and handoff.
---

# Batch Shorts Pipeline

Use the installed `batch-shorts-pipeline` CLI (alias `bsp`). Keep camera originals and original-speed narration read-only. Allocate a new directory outside source collections for each production step and revision. Pass collection roots to `--protect` when a step only knows individual input files.

## From brief to approved copy

- **Approved script supplied.** Preserve its wording, order, IDs and revision. Use the existing approval for that revision.
- **Brief only.** Draft with the current agent using the supplied facts, audience, item count and target duration. Follow the [draft and review steps](references/workflow.md#draft-and-approve). Keep claims needing evidence and shot notes outside the spoken text. Present the draft for approval before recording. While waiting, inventory footage and check model availability.
- **After approval.** Write [script.json](references/cli.md#audio-interchange-and-transcription) with one unique string `id` and nonempty spoken `text` per item. Pair each with the original-speed `narration/ID.wav` from a recording or external TTS. Listen for names, numbers and omissions. The CLI does not write scripts or synthesize speech.

## Check local models

The operator supplies the weights. Check for existing model directories first. Use the [runtime setup](references/cli.md#install-the-runtime) and [pinned download commands](references/cli.md#supply-the-weights) for missing models in the same environment as `bsp`. Test only the features needed for this job.

- **Word timing.** Use `Systran/faster-whisper-small` with `faster-whisper` on CPU or `mlx-community/whisper-large-v3-turbo` with `mlx-whisper` on Apple Silicon. Verify word times on real speech at final speed. Matching external timings can replace transcription.
- **Visual search.** Use `google/embeddinggemma-2` with the semantic extra. Build an index, query a known scene and check the returned clips. Without a compatible model, use contact sheets and manual selection.
- If blocked, name the feature, required format and missing path. Never use demo tones or invented timestamps for real narration.

## Produce and review

Inventory footage and create time-coded sheets before choosing shots. Watch each source around the proposed cut to verify identity, action, date and framing. Record missing evidence.

Build one review cut with the hardest shots or pronunciations. Bind narration to the approved text and speed, then align captions to the final WAV using the approved wording. After a rewrite, regenerate the affected audio, timings and captions and revisit cut points.

Follow [workflow.md](references/workflow.md) for shot selection, recuts and batch review. Follow [cli.md](references/cli.md) for command contracts, WAV interchange and failure recovery. Deliver the MP4 with its manifest, revision and completed checks. Record full-speed listening/viewing, editorial acceptance, delivery and publication as separate events.

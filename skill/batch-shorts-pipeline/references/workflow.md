# From field footage to a review batch

## Draft and approve

Skip drafting for approved copy. Otherwise use the current agent to write the script. No separate writing model is needed.

1. Read the brief and fact sources. Identify the audience, goal, number of videos and seconds per video. Flag missing evidence for names, dates, figures and product claims. Omit unverified details from narration.
2. Give each item a stable ID and one angle. Write a short opening, a concrete supporting detail and a closing line. Read it aloud against the target duration. List supporting sources, possible shots and open questions separately.
3. Save drafts separately, for example in `draft-v1.md`. Ask the responsible editor to confirm the exact revision and IDs. Keep unapproved items out of the recording batch. Record the decision alongside the draft.
4. Export approved items to UTF-8 `script.json` using the [batch format](cli.md#audio-interchange-and-transcription). Only spoken words belong in `text`. Preserve leading zeros in IDs. Keep the previous revision when changing copy. Reconfirm affected lines and rebuild their narration, timing, captions and cut points.

## Establish the inputs

Assign one run to the approved script revision. Preserve the reference document or export, revision, item order, IDs, titles and exact text. Collect original camera files, facts, target dimensions and duration, pronunciation notes, permitted music, camera/color information and reference cuts. When copy is still in draft, label that state. Record unresolved claims with the source needed to verify each one. Read the reference cut's technical specs, sample several points and listen before describing its voice or music.

## Select a shot for each claim

1. Run `prepare` against each original collection. Read both the inventory and errors. Inspect the sheets and use uniform samples for long clips, moving subjects or action transitions.
2. If visual search will help, build a local index and query for the requested action or object. Compare several candidates. Watch the original at and around each match; a frame score cannot establish the identity of a product, person, time or event.
3. Record the script revision, item and sentence, source path, in-point, usable duration, subject position and framing. Include why the shot supports the sentence. Mark coverage gaps; preserve the distinction between plans, prior events and current footage.
4. Set the crop center by inspecting the actual subject throughout the shot. Use fit for a wide scene whose edges matter. Apply a per-shot LUT only with a known camera profile or other color reference. Check faces, highlights and neutral objects on the exported picture.

## Bind the voice, words and cut

Use the supplied original-speed WAV or a TTS export generated from the specified text. Keep pronunciation-only edits and provider/voice settings separate from approved copy. Listen for names, numbers, units, tone and pauses. Save the original. Apply the requested tempo to voice alone and generate word times for that result. Review each flagged subtitle against the final recording. Check line width using the actual installed font and exported frame, including safe margins and overlays.

For an initial cut, plan the picture duration around the narration and intended tail. Record exactly one manifest per item and use separate output directories. Source video plays at native speed; choose different in-points and lengths when pacing changes. Music gain and looping are explicit. Listen for clipping and masked words.

For a revoice, gather the latest corrected shot list and subtitles plus both versions of the audio and timing. Match corresponding sentence starts and ends, verify the anchors are strictly increasing, then map existing cut points between neighboring anchors. Recheck source handles and adjust individual selections. If sentences have moved or anchors are missing, lay out those cuts again from the script. The CLI accepts the revised timeline; the editor owns the mapping.

## Review and handoff

Start with a sample that includes the most difficult evidence, pronunciation or crop. After editorial feedback, render the remaining items with a new run per step. A failed item keeps its ID, failure and revision; completed items stay separately identifiable.

Check the decode receipt, streams, end frame and caption report. Watch and listen to the entire export at normal speed. Record factual and visual matches, timing, crop, grade, pronunciation, masking and repeated shots. For each item deliver its title, revision, source-timed shot list, approved copy, final audio, ASS/report, MP4, technical results and unresolved questions. Record who actually reviewed or accepted it. Keep delivery and publication evidence separate. For a requested native editing project, import/rebuild the timeline in the target editor and verify that project there.

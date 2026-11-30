"""Align approved text to word timing, preserving script spelling."""

import difflib
import math
import re
import unicodedata

from .common import (
    check_id,
    complete,
    digest,
    extra_roots,
    narration_ledger,
    narration_text,
    new_run,
    read_json,
    save,
)

# Keep numeric decimals, English words and model tokens together when wrapping.
ATOM = re.compile(r"[A-Za-z0-9]+(?:[._/-][A-Za-z0-9]+)*")
ENDS = set("，。！？；：、,!?;:\n")


def norm(text: str) -> str:
    return "".join(c.casefold() for c in text if c.isalnum())


def embedded_separator(text: str, i: int) -> bool:
    if text[i] not in ".-/_" or i + 1 >= len(text):
        return False
    right = text[i + 1]
    if not right.isascii() or not right.isalnum():
        return False
    left = text[i - 1] if i else ""
    if text[i] == "." and right.isdigit() and (not left or left.isspace()):
        return True
    return left.isascii() and left.isalnum()


def normalized_space(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def clean(text: str, keep: bool) -> str:
    if keep:
        return normalized_space(text)
    out = []
    for i, ch in enumerate(text):
        if unicodedata.category(ch).startswith("P"):
            # Preserve decimals and embedded separators of model names.
            if embedded_separator(text, i):
                out.append(ch)
            else:
                out.append(" ")
        else:
            out.append(ch)
    return normalized_space("".join(out))


def width(text: str) -> float:
    # Estimate width in ems; review rendered text because font metrics vary.
    return sum(1.0 if unicodedata.east_asian_width(c) in "FW" else 0.56 for c in text)


def split_text(text: str, keep: bool, max_width: float) -> list[str]:
    clauses = []
    start = 0
    i = 0
    while i < len(text):
        ch = text[i]
        if ch not in ENDS and (ch != "." or embedded_separator(text, i)):
            i += 1
            continue
        end = i + 1
        if keep:
            while end < len(text) and (text[end] in "。，！？?!…”’）)]" or text[end] == '"'):
                end += 1
        clause = clean(text[start : end if keep else i], keep)
        # Carry leading punctuation into the first spoken phrase.
        if norm(clause):
            clauses.append(clause)
            start = end
        elif not keep:
            start = end
        elif clauses and clause:
            clauses[-1] += clause
            start = end
        i = end
    tail = clean(text[start:], keep)
    if norm(tail):
        clauses.append(tail)
    elif tail and clauses and keep:
        clauses[-1] += tail
    parts = []
    for clause in clauses:
        remaining = clause
        while width(remaining) > max_width:
            protected = set()
            for match in ATOM.finditer(remaining):
                protected.update(range(match.start() + 1, match.end()))
            choices = [
                i
                for i in range(1, len(remaining))
                if i not in protected and width(remaining[:i].strip()) <= max_width
            ]
            if not choices:
                raise ValueError(
                    "Token exceeds caption width; reduce font size or increase width: " + remaining
                )
            # Prefer a semantic boundary near the right edge; never split a model token.
            limit = choices[-1]
            preferred = [
                i
                for i in choices
                if i >= limit * 0.65
                and (remaining[i - 1].isspace() or remaining[i - 1] in "的了和与及中上于为")
            ]
            cut = preferred[-1] if preferred else limit
            piece = remaining[:cut].strip()
            if not piece:
                raise ValueError("Unable to split caption")
            parts.append(piece)
            remaining = remaining[cut:].strip()
        if remaining:
            parts.append(remaining)
    if not parts or norm("".join(parts)) != norm(text):
        raise ValueError("Caption splitting changed the script")
    return parts


def align(expected: str, parts: list[str], words: list[dict]) -> tuple[list[dict], dict]:
    observed, spans = [], []
    last_start = -1.0
    for word in words:
        try:
            chars = norm(word["word"]) if isinstance(word["word"], str) else ""
            start, end = float(word["start"]), float(word["end"])
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError(f"Invalid word timestamp: {word}") from exc
        if (
            not (math.isfinite(start) and math.isfinite(end))
            or start < 0
            or end < start
            or start < last_start
        ):
            raise ValueError(f"Invalid or unordered word timing: {word}")
        last_start = start
        for i, char in enumerate(chars):
            observed.append(char)
            spans.append(
                (
                    start + (end - start) * i / len(chars),
                    start + (end - start) * (i + 1) / len(chars),
                )
            )
    ref = norm(expected)
    if not ref or not spans:
        raise ValueError("Missing script or usable word timestamps")
    matcher = difflib.SequenceMatcher(None, ref, "".join(observed), autojunk=False)
    matches = {}
    for block in matcher.get_matching_blocks():
        for i in range(block.size):
            matches[block.a + i] = block.b + i
    if not matches:
        raise ValueError("No matching characters; verify narration and script")
    keys = sorted(matches)

    def locate(index: int, side: int) -> float:
        if index in matches:
            return spans[matches[index]][side]
        left = max((k for k in keys if k < index), default=None)
        right = min((k for k in keys if k > index), default=None)
        if left is None:
            return spans[matches[right]][0]
        if right is None:
            return spans[matches[left]][1]
        t = (index - left) / (right - left)
        return spans[matches[left]][1] * (1 - t) + spans[matches[right]][0] * t

    cues, cursor = [], 0
    for text in parts:
        count = len(norm(text))
        end = cursor + count
        matched = sum(i in matches for i in range(cursor, end))
        if not count:
            raise ValueError("Caption contains no alignable characters")
        cues.append(
            {
                "text": text,
                "start": max(0.0, locate(cursor, 0) - 0.04),
                "end": locate(end - 1, 1) + 0.06,
                "match_ratio": round(matched / count, 3),
            }
        )
        cursor = end
    cues[0]["start"] = max(0.0, spans[0][0] - 0.04)
    for i in range(len(cues) - 1):
        if cues[i]["end"] > cues[i + 1]["start"]:
            mid = (cues[i]["end"] + cues[i + 1]["start"]) / 2
            cues[i]["end"] = cues[i + 1]["start"] = mid
    # ASS centisecond precision: enforce monotonic, nonzero cues after rounding.
    last_end = 0
    for cue in cues:
        a = max(last_end, round(cue["start"] * 100))
        b = max(a + 1, round(cue["end"] * 100))
        cue["start"], cue["end"] = a / 100, b / 100
        last_end = b
        cue["flags"] = []
        if cue["match_ratio"] < 0.6:
            cue["flags"].append("low_match")
        if b - a < 45:
            cue["flags"].append("short_duration")
    overall = round(len(matches) / len(ref), 3)
    return cues, {
        "match_ratio": overall,
        "recognized_chars": len(observed),
        "reference_chars": len(ref),
        "flags": ["low_match"] if overall < 0.6 else [],
        "review": "Check phrasing, timing and readability against the final narration.",
    }


def timestamp(seconds: float) -> str:
    n = round(seconds * 100)
    return f"{n // 360000}:{n // 6000 % 60:02}:{n // 100 % 60:02}.{n % 100:02}"


def ass_text(text: str) -> str:
    return text.replace("\\", "\\\\").replace("{", "\\{").replace("}", "\\}")


def subtitle(args):
    src = args.input.expanduser().resolve(strict=True)
    complete(src.parent)
    if (
        args.width < 100
        or args.height < 100
        or args.font_size < 1
        or args.margin_x < 0
        or not 0 <= args.margin_bottom < args.height
        or args.width <= 2 * args.margin_x
    ):
        raise ValueError("Invalid caption canvas, font size or margins.")
    if not args.font.strip() or any(c in args.font for c in "\r\n,"):
        raise ValueError("Invalid ASS font family.")
    data = read_json(src)
    if not isinstance(data, dict):
        raise TypeError("A transcript must be a JSON object.")
    expected, words = data.get("expected"), data.get("word_timestamps")
    if (
        not isinstance(expected, str)
        or not expected.strip()
        or not isinstance(words, list)
        or not words
    ):
        raise ValueError("Supply approved expected text and a nonempty word_timestamps list.")
    ident = check_id(data.get("id", src.stem))
    audio = args.audio
    if data.get("audio") and not audio:
        audio = src.parent / data["audio"]
    roots = [src, *extra_roots(args)]
    sha = None
    if audio:
        audio = audio.expanduser().resolve(strict=True)
        complete(audio.parent)
        sha = digest(audio)
        if data.get("audio_sha256") and sha != data["audio_sha256"]:
            raise ValueError("Transcript audio fingerprint mismatch.")
        narration_text(narration_ledger(audio.parent), ident, sha, expected)
        roots.append(audio.parent)
    elif data.get("audio_sha256"):
        raise ValueError("Supply the matching final WAV via --audio.")
    max_width = (args.width - 2 * args.margin_x) * 0.95 / args.font_size
    parts = split_text(expected, args.punctuation == "keep", max_width)
    cues, quality = align(expected, parts, words)
    header = f"""[Script Info]\nScriptType: v4.00+\nPlayResX: {args.width}\nPlayResY: {args.height}\nWrapStyle: 2\n\n[V4+ Styles]\nFormat: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding\nStyle: Default,{args.font},{args.font_size},&H00FFFFFF,&H000000FF,&H00111111,&HAA000000,-1,0,0,0,100,100,0,0,1,3,1,2,{args.margin_x},{args.margin_x},{args.margin_bottom},1\n\n[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"""
    ass = header + "".join(
        f"Dialogue: 0,{timestamp(c['start'])},{timestamp(c['end'])},Default,,0,0,0,,{ass_text(c['text'])}\n"
        for c in cues
    )

    with new_run(args.output, roots) as output:
        target = output / (ident + ".ass")
        target.write_text(ass, encoding="utf-8")
        save(
            output / (ident + ".json"),
            {
                "id": ident,
                "source_json": str(src),
                "expected": expected,
                "audio": str(audio) if audio else None,
                "audio_sha256": sha,
                "ass_sha256": digest(target),
                "width": args.width,
                "height": args.height,
                "quality": quality,
                "cues": cues,
                "config": {
                    "font": args.font,
                    "font_size": args.font_size,
                    "margin_x": args.margin_x,
                    "margin_bottom": args.margin_bottom,
                    "punctuation": args.punctuation,
                },
            },
        )
    flagged = sum(bool(cue["flags"]) for cue in cues)
    print(f"{target} ({flagged}/{len(cues)} cues flagged)")

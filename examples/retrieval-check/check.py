"""Make a tiny video fixture or score a real bsp batch search at the asset level."""

import argparse
import json
import subprocess
from pathlib import Path


def fixture(root):
    media = root / "media"
    root.mkdir(parents=True)
    media.mkdir()
    for name, color, x in [
        ("01.mp4", "red", "32+80*t"),
        ("02.mp4", "red", "352-80*t"),
        ("03.mp4", "blue", "192"),
        ("04.mp4", "yellow", "192"),
    ]:
        video = (
            "color=black:s=480x270:d=4[bg];"
            f"color={color}:s=96x96:d=4[box];[bg][box]overlay=x={x}:y=86"
        )
        subprocess.run(
            [
                "ffmpeg",
                "-v",
                "error",
                "-n",
                "-f",
                "lavfi",
                "-i",
                video,
                "-c:v",
                "libx264",
                "-pix_fmt",
                "yuv420p",
                str(media / name),
            ],
            check=True,
        )
    labels = {
        "items": [
            {"id": "a", "query": "红色方块从左向右移动", "expected": ["01.mp4"]},
            {"id": "b", "query": "红色方块从右向左移动", "expected": ["02.mp4"]},
            {"id": "c", "query": "黑色背景正中央有一个静止的蓝色方块", "expected": ["03.mp4"]},
            {"id": "d", "query": "黑底上有一个移动的红色方块", "expected": ["01.mp4", "02.mp4"]},
            {"id": "e", "query": "一个绿色的圆球上下跳动", "expected": []},
        ]
    }
    (root / "gold.json").write_text(
        json.dumps(labels, ensure_ascii=False, indent=2), encoding="utf8"
    )


def by_id(rows):
    data = {item["id"]: item for item in rows}
    if (
        not data
        or len(data) != len(rows)
        or not all(isinstance(i, str) and i.strip() for i in data)
    ):
        raise ValueError("Expected nonempty, unique string IDs.")
    return data


def score(source, gold, results, top):
    """Keep the returned order and count each relevant asset once in recall."""
    if top < 1 or gold.keys() != results.keys():
        raise ValueError("Use positive --top and one result per gold ID.")
    source = source.resolve(strict=True)

    def asset(path):
        resolved = (source / path).resolve(strict=True)
        if not resolved.is_file():
            raise ValueError(f"Expected a file: {path}")
        return resolved.relative_to(source).as_posix()

    ranks, recalls, rejections, details = [], [], [], []
    for key, item in gold.items():
        result = results[key]
        if item["query"] != result["query"] or not isinstance(item["expected"], list):
            raise ValueError(f"Check query text and expected array for {key}.")
        expected = {asset(path) for path in item["expected"]}
        hits = result["hits"][:top]
        seen = [asset(hit["path"]) for hit in hits]
        rank = next((i for i, path in enumerate(seen, 1) if path in expected), None)
        if expected:
            ranks.append(rank)
            recalls.append(len(expected.intersection(seen)) / len(expected))
        else:
            rejections.append(not seen)
        details.append(
            {
                "id": key,
                "query": item["query"],
                "expected": sorted(expected),
                "first_correct_rank": rank,
                "first_asset": seen[0] if seen else None,
                "first_score": hits[0]["score"] if hits else None,
            }
        )

    return {
        "top": top,
        "present": len(ranks),
        "absent": len(rejections),
        "hit_at_1": ranks.count(1) / len(ranks) if ranks else None,
        "hit_at_k": sum(bool(r) for r in ranks) / len(ranks) if ranks else None,
        "recall_at_k": sum(recalls) / len(recalls) if recalls else None,
        "missing_rejection": sum(rejections) / len(rejections) if rejections else None,
        "details": details,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("fixture").add_argument("directory", type=Path)
    queries = commands.add_parser("queries")
    queries.add_argument("gold", type=Path)
    evaluate = commands.add_parser("score")
    evaluate.add_argument("source", type=Path)
    evaluate.add_argument("gold", type=Path)
    evaluate.add_argument("results", type=Path)
    evaluate.add_argument("--top", type=int, required=True)
    args = parser.parse_args()
    if args.command == "fixture":
        return fixture(args.directory)
    gold = by_id(json.loads(args.gold.read_text(encoding="utf8"))["items"])
    if args.command == "queries":
        output = {"items": [{"id": i, "query": row["query"]} for i, row in gold.items()]}
    else:
        results = by_id(json.loads(args.results.read_text(encoding="utf8"))["results"])
        output = score(args.source, gold, results, args.top)
    print(json.dumps(output, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()

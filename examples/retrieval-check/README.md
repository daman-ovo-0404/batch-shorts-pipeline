# 检索对照实验 · Retrieval check

从仓库根目录运行。先用 FFmpeg 生成四段素材，包含两个方向相反的红色方块、一个蓝色方块和一个黄色干扰项。五句中文查询里有一句找不到对应画面。这个小样可以检查检索流程，真实错配率要在你自己的素材上测。

Run from the repo root. The fixture includes opposite directions of motion, a color distractor and an absent query. The scorer and its tests use only Python's standard library. Model evaluation is opt-in and needs your installed semantic extra and a compatible local model.

```sh
python examples/retrieval-check/test_check.py
check=examples/retrieval-check/check.py
work=$(mktemp -d)
python "$check" fixture "$work/example"
source_dir="$work/example/media"
gold="$work/example/gold.json"
```

## 换成自己的素材 · Use your footage

直接替换 `source_dir` 和 `gold`。每条文案独立标注全部可用视频，`expected` 填相对素材根目录的路径。确实没有合适素材时写空数组。把同场景的错误型号、相反动作等也放入素材库。

Set `source_dir` and `gold` to your media directory and a UTF-8 JSON file. List all acceptable source-relative paths per query. An empty list means no acceptable asset. Use unique string IDs. Include similar-looking distractors in your collection.

```json
{
  "items": [
    {"id": "01", "query": "展台上白色样车的仪表特写", "expected": ["A/001.mp4", "B/007.mp4"]},
    {"id": "02", "query": "展馆外的雨中骑行", "expected": []}
  ]
}
```

## 实测 · Evaluate a local model

指定模型目录，下面这段可以重复跑。每次新建独立目录，查询文件只包含 ID 和文案。

Set the model path. Each run uses a fresh directory. Only IDs and query text go to search.

```sh
model=/path/to/local/model
run=$(mktemp -d)
k=3
python "$check" queries "$gold" > "$run/queries.json"
bsp prepare --source "$source_dir" --sampling adaptive --samples 6 --output "$run/prepared"
bsp index --prepared "$run/prepared" --model "$model" --device auto --batch-size 4 \
  --output "$run/index"
bsp search --prepared "$run/prepared" --model "$model" --device auto \
  --index-dir "$run/index" --queries "$run/queries.json" --top "$k" > "$run/results.json"
python "$check" score "$source_dir" "$gold" "$run/results.json" --top "$k"
```

- 支持原生视频输入的模型可在 `bsp index` 加 `--clip-frames 4`，用同一套标注对比单帧和片段。For native video models, add `--clip-frames 4` to the index command in a fresh run and compare with the same labels.
- 不设门槛时，即使素材缺失也可能返回候选。另用一批素材确定分数门槛，给 `bsp search` 加 `--min-score S`，将 S 换成实测值，再评分。Calibrate the score cutoff on a separate set per model and mode. Rerun search and scoring with the same K. Reuse the index when only the cutoff changes.

## 怎么读 · Metrics

| 字段 | 含义 · Meaning |
| --- | --- |
| `first_correct_rank` | 首个匹配素材的名次，未命中为空。First correct rank in the returned top K, starting at 1. |
| `hit_at_1`, `hit_at_k` | 有素材的查询中，首条或前 K 条命中的比例。Share of positive queries with any match at 1 or K. |
| `recall_at_k` | 每句找回的正确文件占比，再按句平均。Mean share of labeled assets recovered per positive query. |
| `missing_rejection` | 无素材的查询中，返回空列表的比例。Share of absent queries with zero hits. |

同一文件的多个命中各占一个排名，召回只算一次。分母为零时输出 `null`。命中文件后仍需检查时间点和具体动作。

Repeated hits occupy separate ranks and contribute once per asset to recall. Empty groups score `null`. Verify the exact timestamp and action separately.

## 一次本地运行记录 · Local smoke run

这组数据只用于复现实验，不能用来估计展会实拍素材的命中率。测试用 EmbeddingGemma 2，同一批 4 段合成视频，每段自适应抽 6 帧。两次均使用 CPU、批大小 4，未设分数或分差门槛。

The two indexes used identical prepared images with EmbeddingGemma 2, CPU float32, batch size 4, Sentence Transformers 6.3.0 and Transformers 5.27.1. Retrieval used five results, scored at K = 3. This is a small diagnostic fixture. Timing depends on the host and cache state.

| 模式 · Mode | 向量数 · Vectors | 首选命中 · Hit@1 | 前三命中 · Hit@3 | 缺失时返回空 · Absent rejected |
| --- | ---: | ---: | ---: | ---: |
| `--clip-frames 1` | 24 | 3/4 | 4/4 | 0/1 |
| `--clip-frames 6` | 4 | 3/4 | 4/4 | 0/1 |

两个方向的查询，单帧模式都首选了 02，多帧模式都首选了 01。查询中不存在的绿色圆球，两种模式都给出了黄色方块。需要判断动作方向时，请播放候选片段。可对 `--queries` 加 `--min-margin` 观察近似结果，检查 `review_candidates`。当同一镜头有多个合理选项时，这项筛选也可能把它们全部留给人或 Agent 复核。

Both directions selected the same source within each mode, and both modes offered a yellow square for the absent green ball. Review the action in motion. An optional minimum score gap between distinct source files can flag ambiguous pairs. Inspect `review_candidates` separately because the scorer counts withheld candidates as empty hits.

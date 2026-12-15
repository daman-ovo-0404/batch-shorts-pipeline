# batch-shorts-pipeline

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)

把活动、展会、发布会拍回来的一整盘原始素材，加上一批已经定好的准稿，批量做成**可追溯、可复现、不容易串稿**的短视频。

`batch-shorts-pipeline`（短命令：`bsp`）既是一套基于 FFmpeg 的本地命令行工具，也自带一套可直接装进 Codex、Claude Code、Cursor、Cindy 的 [AI Agent Skill](skill/batch-shorts-pipeline/SKILL.md)。

[English](README.md) · [制作与审看流程](skill/batch-shorts-pipeline/references/workflow.md) · [命令与数据格式](skill/batch-shorts-pipeline/references/cli.md)

---

## 为什么做这个工具

GitHub 上做短视频的工具不少，但大多分两类：要么是把一条长播客切高光，要么是拿 AI 文案配免费素材库。真到了展会、新品发布或者线下活动现场，手里压着几十上百 GB 实拍原片、要连夜出十几条正式短视频时，踩的坑完全不一样：

- **素材盘不能动**：相机原片在移动硬盘里，绝对不能写脏，也不能全靠人工一条条双击翻找。
- **改稿最容易串版**：文案改到第 3 版，编号还是 `01`，结果配音用了旧版、字幕对错音频，成片导出才发现对不上嘴。
- **Whisper 听写不能直接当字幕**：模型给词级时间很准，但遇到品牌名、型号、英文缩写、带小数点的参数必出错字——正式片子不能让 ASR 替你改稿。
- **只要旁白快一点，不要画面跟着鬼畜**：很多场景只需要把口播保调提到 1.25×，画面和背景音乐必须维持原速。

`batch-shorts-pipeline` 把这套流程里**该确定下来的工程步骤**固化成了本地 CLI，同时把选镜判断和终审留给人（或配合你干活的 Agent）：

- **每个画面都能追回源片**：先批量 `ffprobe` 盘点并生成带源路径与时间码的联系表；素材量太大时，可选本地 EmbeddingGemma 2 建图文索引搜候选，但检索只负责缩范围，选镜前仍回源片看前后动作。
- **字幕永远以你的准稿原文为准**：Whisper 只用来拿词级时间戳，`bsp subtitle` 把准稿强制对齐上去，去标点时自动保留小数点和型号内部符号（如 `Pro-2.5`），并把低匹配度、显示时间过短的句子标进质检报告。
- **每一步强制新建目录 + 指纹校验**：绝不静默覆盖旧目录；配音、转写和 ASS 字幕都带 SHA-256 指纹，同编号换稿串用会在渲染前直接拦下。
- **一份 JSON 镜头清单决定成片**：每条镜头写清源片、入点、时长、竖裁中心（`crop`）或模糊底完整展示（`fit`）、以及单镜 `.cube` LUT。渲染完会自动做一遍整片解码校验，通过才写 `render-record.json`。

```mermaid
flowchart LR
  Footage[只读原片目录] --> Prepare[bsp prepare<br/>盘点 + 抽帧联系表]
  Prepare --> Search[可选：bsp index / search<br/>本地 EmbeddingGemma 2]
  Prepare --> Shots[JSON 镜头清单]
  Search --> Shots

  Script[准稿 + 原速 WAV] --> Tempo[bsp tempo<br/>旁白保调变速]
  Tempo --> ASR[bsp transcribe<br/>Whisper 词级时间]
  Script --> Sub[bsp subtitle<br/>准稿对齐 ASS + 质检]
  ASR --> Sub

  Shots --> Render[bsp render<br/>FFmpeg 渲染 + 整片解码]
  Tempo --> Render
  Sub --> Render
```

---

## 一分钟离线跑通示例

本地装好 **Python 3.10+** 和 **FFmpeg / FFprobe 5.1+**（需带 `libx264`、AAC、`libass`、`lut3d`）。基础安装除标准库外只依赖 `Pillow`，不下载任何模型权重。

```sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install .

# 用 FFmpeg 临时合成 2 条测试视频、2 条模拟旁白、1 段配乐和示例时间文件
python examples/sample-event/make_demo.py demo
cd demo

# 1. 盘点原片并生成带时间码的联系表
bsp prepare --source footage --output runs/inventory

# 2. 对旁白做 1.25 倍保调变速（原速 WAV 保持不动）
bsp tempo --input script.json --audio-dir narration --speed 1.25 --output runs/tempo

# 3. 用准稿原文对齐词级时间，输出 ASS 字幕与逐句质量报告
bsp subtitle --input timing.json --audio runs/tempo/01.wav \
  --width 360 --height 640 --font-size 25 --margin-bottom 65 \
  --output runs/captions

# 4. 按镜头清单渲染 01.mp4 并完成整片解码验证
bsp render shots.json --output runs/review
```

跑完直接播放 `demo/runs/review/01.mp4`，再看看 `demo/runs/review/render-record.json` 里的规格与指纹记录。想再试一次换个新的输出目录即可。

### 镜头清单长什么样

`examples/sample-event/shots.json` 就是一份完整的渲染清单，改入点、换镜头或调构图只需要改 JSON 再跑一次 `bsp render`：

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

如果是索尼等相机拍的 Log 素材，在对应镜头里单独加上 `"lut": "color/rec709.cube"` 即可，不影响其他镜头。

---

## 七个核心命令

所有参数可通过 `bsp <命令> --help` 查看，完整数据约定见 [命令与数据格式](skill/batch-shorts-pipeline/references/cli.md)。

| 命令 | 做什么 | 主要产物 |
| :--- | :--- | :--- |
| `bsp prepare` | 批量探测原片参数，按代表帧、均匀采样或场景变化抽帧并拼联系表 | `inventory.csv/json`、`frames.json`、`contact_sheets/`、`errors.json` |
| `bsp index` | 本地批量编码单帧或连续多帧，支持 `--resume` 和源片校验 | 可校验的 SQLite 索引 |
| `bsp search` | 按中文描述批量找画面，或逐镜检查剪辑单中选定的素材和时间段 | 标准输出 JSON 候选清单 |
| `bsp tempo` | 对单条或整批 `ID.wav` 旁白做 `0.5`–`2.0` 倍保调变速 | 最终语速 WAV + `tempo-record.json` |
| `bsp transcribe` | 调用本地 Whisper（`faster-whisper` 或 `mlx-whisper`）提取词级时间 | 逐条转写 JSON + 与准稿的差异记录 |
| `bsp subtitle` | 用准稿原文对齐词级时间并生成字幕质量报告 | `ID.ass` + 逐句报告（标记 `low_match`、`short_duration`） |
| `bsp render` | 裁切/模糊底适配、可选 LUT、烧录 ASS、混音输出 H.264/AAC 并整片解码 | `ID.mp4` + `render-record.json` |

### 可选本地模型依赖（按需安装）

```sh
# 本地多模态以文搜图（EmbeddingGemma 2）
python -m pip install '.[semantic]'

# 本地 Whisper 逐词对齐（按你的机器二选一）
python -m pip install '.[faster]'   # 通用 CPU / CTranslate2 格式模型
python -m pip install '.[mlx]'      # Apple Silicon（Metal）MLX 格式模型
```

配音不绑定任何特定厂商：直接放真人录音 WAV，或用本地 Qwen3-TTS、OpenAI TTS、Edge-TTS 等工具按 `ID.wav` 导出就能接进流水线。

### 从一批文案找画面，再检查选中的镜头

用本地 EmbeddingGemma 2 时，把每句要找的**可见内容**写成一条查询。例如把“这次亮相引发关注”写成“观众围在展台前拍照”。把多条查询放在同一个文件里，模型只需加载一次。

```json
{"items":[{"id":"01-1","query":"观众围在展台前拍照"},{"id":"01-2","query":"白色样车的仪表特写"}]}
```

将上面的内容保存为 `queries.json`，把下面的素材和模型路径换成本机目录。

```sh
bsp prepare --source footage --sampling adaptive --samples 6 --output runs/media
bsp index --prepared runs/media --model models/image-text --output runs/index
bsp search --prepared runs/media --model models/image-text --index-dir runs/index \
  --queries queries.json --top 5
```

- `adaptive` 多解码一遍视频，优先覆盖不同镜头。默认仍取代表帧。建索引和查询默认每批 4 条，自动选择 CUDA、Apple MPS 或 CPU，内存紧张可设 `--batch-size 1`。给支持视频输入的模型试用 `--clip-frames 3` 时请另建索引。
- 选完镜头，把对应的 `query` 写进剪辑单的每个 `shot`。把 `--queries queries.json` 换成 `--manifest shots.json`，只检查每个入点到出点之间的采样。多份剪辑单可一次传入。明确不能用的旧素材可用 `--exclude-source` 排除。
- 两段画面很像，动作方向却相反时，全库检索可以加 `--min-margin`。两个不同文件分数太接近就一起交给 Agent 回看。普通空镜有多条都能用时，建议关闭这项检查。
- 先用[对照实验](examples/retrieval-check/README.md)在有标注的素材上校准门槛。启用 `--min-score` 和 `--require-match` 后，低分、禁用和没有采样覆盖的镜头会让搜索返回退出码 2。用 `&&` 串接渲染即可在此处停下。直接运行 `render` 仍只做技术校验。相似度无法确认活动年份、型号或完整动作。

---

## 配合 AI Agent 使用（安装 Skill）

仓库内置了完整的 Agent Skill（`skill/batch-shorts-pipeline/`），包含操作纪律、选镜规范和 CLI 契约。先确认 Agent 终端里能跑 `bsp`，再把整个目录拷进对应客户端的 Skill 目录即可：

```sh
# Codex / Cindy
mkdir -p .agents/skills && cp -R skill/batch-shorts-pipeline .agents/skills/

# Claude Code
mkdir -p .claude/skills && cp -R skill/batch-shorts-pipeline .claude/skills/

# Cursor
mkdir -p .cursor/skills && cp -R skill/batch-shorts-pipeline .cursor/skills/
```

新开一个会话后直接说：

> “用 `batch-shorts-pipeline` 盘点一下 `./raw_footage`，先按 `script.json` 里的 `01` 号稿出一条审看片。”

---

## 明确不做什么

- **不替你盲剪**：语义检索只给候选画面，人物、产品细节和动作语境仍要回源片核实，不拿相似度充当事实。
- **不绑定云端或特定 TTS**：全链路本地运行，音频、模型权重和素材都由你自己掌控。
- **技术校验不替代人工听看**：`render-record.json` 只能证明视频编码完好、没串版本；正式发布前仍要原速完整看听一遍。

---

## 开发与测试

```sh
python -m pip install -e '.[test]'
python -m pytest -q
```

测试会在临时目录里用 FFmpeg 合成素材，覆盖两条 Whisper 适配器、索引中断续跑与源片变更拦截，以及包含裁切、模糊底、LUT、ASS 字幕、旁白和循环配乐的真实编码与整片解码测试，全程无需下载模型权重。

---

## 许可证

[MIT](LICENSE)

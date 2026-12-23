# batch-shorts-pipeline

[![License: MITNC-1.0](https://img.shields.io/badge/License-MITNC--1.0-red.svg)](LICENSE)

把活动、展会、发布会拍回来的一整盘原始素材，加上一批已经定好的准稿，批量做成**可追溯、可复现、不容易串稿**的短视频。

`batch-shorts-pipeline`（短命令：`bsp`）既是一套基于 FFmpeg 的本地命令行工具，也自带一套可直接装进 Codex、Claude Code、Cursor、Cindy 的 [AI Agent Skill](skill/batch-shorts-pipeline/SKILL.md)。

[复制上手提示词](#复制给-agent-的上手提示词) · [English](README.md) · [制作与审看流程](skill/batch-shorts-pipeline/references/workflow.md) · [命令与数据格式](skill/batch-shorts-pipeline/references/cli.md)

---

## 为什么做这个工具

GitHub 上做短视频的工具不少，但大多分两类：要么是把一条长播客切高光，要么是拿 AI 文案配免费素材库。真到了展会、新品发布或者线下活动现场，手里压着几十上百 GB 实拍原片、要连夜出十几条正式短视频时，踩的坑完全不一样：

- **素材盘不能动**：相机原片在移动硬盘里，绝对不能写脏，也不能全靠人工一条条双击翻找。
- **改稿最容易串版**：文案改到第 3 版，编号还是 `01`，结果配音用了旧版、字幕对错音频，成片导出才发现对不上嘴。
- **Whisper 听写不能直接当字幕**：模型给词级时间很准，但遇到品牌名、型号、英文缩写、带小数点的参数必出错字——正式片子不能让 ASR 替你改稿。
- **只要旁白快一点，不要画面跟着鬼畜**：很多场景只需要把口播保调提到 1.25×，画面和背景音乐必须维持原速。

`batch-shorts-pipeline` 把这套流程里**该确定下来的工程步骤**固化成了本地 CLI，同时把选镜判断和终审留给人（或配合你干活的 Agent）：

- **每个画面都能追回源片**：先批量 `ffprobe` 盘点并生成带源路径与时间码的联系表；素材量太大时，可以用本地图文模型建索引、搜候选镜头，但检索只负责缩范围，选镜前仍回源片看前后动作。
- **字幕永远以你的准稿原文为准**：Whisper 只用来拿词级时间戳，`bsp subtitle` 把准稿强制对齐上去，去标点时自动保留小数点和型号内部符号（如 `Pro-2.5`），并把低匹配度、显示时间过短的句子标进质检报告。
- **每一步强制新建目录 + 指纹校验**：绝不静默覆盖旧目录；配音、转写和 ASS 字幕都带 SHA-256 指纹，同编号换稿串用会在渲染前直接拦下。
- **一份 JSON 镜头清单决定成片**：每条镜头写清源片、入点、时长、竖裁中心（`crop`）或模糊底完整展示（`fit`）、以及单镜 `.cube` LUT。渲染完会自动做一遍整片解码校验，通过才写 `render-record.json`。

```mermaid
flowchart LR
  Footage[只读原片目录] --> Prepare[bsp prepare<br/>盘点 + 抽帧联系表]
  Prepare --> Search[可选：bsp index / search<br/>本地图文模型]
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

## 复制给 Agent 的上手提示词

把下面整段发给能读写本地文件、运行终端命令的 Agent。第一次只需要仓库链接，不用先装 Skill、准备素材或下载模型。

```text
请带我从零跑通 https://github.com/daman-ovo-0404/batch-shorts-pipeline

请直接在本机执行，每步用一句话告诉我做了什么、怎么判断成功。
先完成第 1、2 步。等我提供自己的素材后，再继续第 3 到 5 步。

1. 装好工具。已有仓库就直接使用，否则克隆 main 分支。
   阅读 README.zh-CN.md 和 skill/batch-shorts-pipeline/SKILL.md。
   检查 Python 3.10+、FFmpeg 和 FFprobe，在独立虚拟环境安装基础依赖。
   运行 bsp --help 确认能用。先不下载模型。

2. 跑自带示例。按 README 生成测试素材，依次运行 prepare、tempo、
   subtitle、render。若 demo 已存在，换一个新的示例目录，不覆盖已有结果。
   给我 01.mp4 和 render-record.json 的本地路径，核对时长、分辨率
   和 full_decode。告诉我还没测到哪些功能，然后等我提供素材。

3. 换成我的素材。在原片目录之外新建制作目录，保持原片只读。
   先做联系表，告诉我拍到了哪些画面。已有定稿就保留原文。
   只有选题时，根据我提供的资料写一条约 20 秒的竖屏口播，
   把待核实的说法和镜头建议单列。等我确认后再写入 script.json，编号用 01。

4. 做配音和字幕。用我的录音或我指定的 TTS 生成 narration/01.wav。
   如果缺配音，告诉我该补什么。按 README 先检查本机已有模型，
   再按需部署一种 Whisper 后端。用最终语速的旁白转写，按定稿生成字幕，
   把识别差异和需要复听的位置列给我。

5. 出第一条审看片。先看联系表，素材多时按 README 部署图文检索模型，
   用 index 和 search 找候选。回看原片，逐句选镜并写 shots.json。
   渲染一条 9:16 的 01.mp4，交付视频、镜头清单、字幕质检和解码记录。
   等我看完样片，再决定是否批量制作。

遇到卡点，告诉我哪一步失败、具体报错和下一步需要什么。
不要拿示例音频或虚构的时间戳代替真实配音，不要自动发布。
```

**第一次跑通的标志**是看到一条 2.4 秒、360×640 的竖屏测试片，画面从测试图切到彩条，字幕依次显示“Lights on”和“Doors open”，记录里有 `"full_decode": "passed"`。听到的是测试音。真实转写和语义检索要另行验证。

看完测试片后，把下面的路径换成自己的文件位置，再发给 Agent。

> 原片在当前目录的 `footage/`，活动资料是 `brief.md`。继续第 3 步。给第一次来的人写一条 20 秒口播，只讲进场后最值得看的一个细节。先给我看稿子和对应画面，确认后我来录音。

## 先选要跑的流程

- **只跑示例**：装好基础依赖即可。示例用测试音和预写时间戳，不能验证语音识别或语义检索。
- **用自己的素材做片**：先准备[稿件与配音](#稿件与配音)。要从旁白自动提取词级时间，使用方必须部署本地 Whisper。要用文字搜画面，还必须部署本地图文模型。请先看[模型部署与验收](#模型部署与验收)。

## 一分钟离线跑通示例

本地装好 **Python 3.10+** 和 **FFmpeg / FFprobe**（需带 `libx264`、AAC、`libass`、`lut3d`）。基础安装除标准库外只依赖 `Pillow`，不下载任何模型权重。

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
| `bsp prepare` | 批量探测原片参数，按代表帧或 `--sampling uniform` 均匀抽帧并拼联系表 | `inventory.csv/json`、`frames.json`、`contact_sheets/`、`errors.json` |
| `bsp index` | 用本地图文模型把帧编码进 SQLite 索引（支持 `--resume` 断点续跑并校验源片一致性） | 可校验的 SQLite 索引 |
| `bsp search` | 用自然语言检索候选画面，输出原片路径、时间戳与排名 JSON | 标准输出 JSON 候选清单 |
| `bsp tempo` | 对单条或整批 `ID.wav` 旁白做 `0.5`–`2.0` 倍保调变速 | 最终语速 WAV + `tempo-record.json` |
| `bsp transcribe` | 调用本地 Whisper（`faster-whisper` 或 `mlx-whisper`）提取词级时间 | 逐条转写 JSON + 与准稿的差异记录 |
| `bsp subtitle` | 用准稿原文对齐词级时间并生成字幕质量报告 | `ID.ass` + 逐句报告（标记 `low_match`、`short_duration`） |
| `bsp render` | 裁切/模糊底适配、可选 LUT、烧录 ASS、混音输出 H.264/AAC 并整片解码 | `ID.mp4` + `render-record.json` |

## 稿件与配音

**已有定稿**就直接保留原文、顺序、编号和版本。**只有选题**时，由当前 Agent 根据事实材料、受众、条数和时长起草，无需部署写稿模型。可以直接这样交代：

> 根据我提供的活动资料，给第一次看这场活动的人写两条各 20 秒的口播。每条只讲一个看点，附上事实出处和对应镜头。缺证据的内容单列，先给我看草稿，确认后再整理成 script.json。

按[写稿与确认流程](skill/batch-shorts-pipeline/references/workflow.md#draft-and-approve)把草稿单独存为 `draft-v1.md`。负责人确认版本和编号后，只把已确认的条目放进 `script.json`。出处、镜头备注和待核实事项留在稿件记录里，`text` 只放要念的正文。CLI 不会自动写稿、审稿或合成语音。

```json
{
  "revision": "v1",
  "items": [
    {"id": "01", "title": "开场", "text": "灯光亮起，大门缓缓打开。"},
    {"id": "02", "title": "调色台", "text": "推起滑杆，舞台从蓝色变成了暖橙色。"}
  ]
}
```

每条必填唯一字符串 `id` 和非空 `text`。保留编号前导零，例如 `"01"` 对应 `narration/01.wav`。标题和版本便于追溯，单改版本号不会触发正文变更检查。

按正文录音或用外部 TTS 导出原速 WAV。首次导入没有配音记录时，逐条听核。改稿后保留旧版，重新确认变动的条目，再更新配音、词级时间、字幕与镜头时长。Whisper 提供时间，字幕以定稿为准。

## 模型部署与验收

**由使用方提供模型权重。** 以下命令只安装运行库。仓库不附权重，CLI 不会代为下载。先回到仓库根目录，在同一个虚拟环境中按需安装。

```sh
# 以文搜图（可选）
python -m pip install '.[semantic]'

# 本地 Whisper 逐词对齐（按你的机器二选一）
python -m pip install '.[faster]'   # 通用 CPU / CTranslate2 格式模型
python -m pip install '.[mlx]'      # Apple Silicon（Metal）MLX 格式模型
```

CPU 转写依赖已固定使用 PyAV 16.1.0。旧环境如果报 `metadata_errors` 参数错误，在更新后的仓库根目录重新执行 `python -m pip install '.[faster]'`，再换一个新输出目录重跑。

### 下载模型

进入制作目录，在同一个虚拟环境里运行下方命令。转写选 CPU 或 Apple Silicon 其中一条，只有需要以文搜画面时才下载第三个模型。首次下载前，可在相应命令末尾加 `--dry-run` 查看文件和下载量。

```sh
python -m pip install "huggingface_hub>=1.0"

# CPU 转写，约 0.5 GB
hf download Systran/faster-whisper-small --revision 536b0662742c02347bc0e980a01041f333bce120 --local-dir models/whisper-ct2

# Apple Silicon 转写，需要 Metal，约 1.6 GB
hf download mlx-community/whisper-large-v3-turbo --revision a4aaeec0636e6fef84abdcbe3544cb2bf7e9f6fb --local-dir models/whisper-mlx

# 图文检索，约 1.5 GB
hf download google/embeddinggemma-2 --revision 914f7f89142e33e77833254d9c9b90c3cef7303b --local-dir models/image-text
```

这些命令通过 [Hugging Face CLI](https://huggingface.co/docs/huggingface_hub/en/guides/cli) 下载固定版本。发布页见 [Systran/faster-whisper-small](https://huggingface.co/Systran/faster-whisper-small/tree/536b0662742c02347bc0e980a01041f333bce120) · [mlx-community/whisper-large-v3-turbo](https://huggingface.co/mlx-community/whisper-large-v3-turbo/tree/a4aaeec0636e6fef84abdcbe3544cb2bf7e9f6fb) · [google/embeddinggemma-2](https://huggingface.co/google/embeddinggemma-2/tree/914f7f89142e33e77833254d9c9b90c3cef7303b)。

已有同格式模型时，直接把 `--model` 指向实际模型目录的绝对路径。离线使用时，提前安装依赖并拷贝完整目录，包括配置、分词器和权重。只建空目录或只拷贝一个权重文件无法完成部署。详见[模型文件与加载排查](skill/batch-shorts-pipeline/references/cli.md#supply-the-weights)。

| 要用的功能 | 使用方必须准备 | 可以跳过的条件 |
| --- | --- | --- |
| 自动转写 | 选一种即可。CPU 用 `[faster]` 和 CTranslate2 格式的多语言 Whisper，放在 `models/whisper-ct2/`。Apple Silicon 可用 `[mlx]` 和 MLX 格式 Whisper，放在 `models/whisper-mlx/` | 已有与最终语速 WAV 一致的[逐词时间文件](skill/batch-shorts-pipeline/references/cli.md#captions) |
| 以文搜画面 | `[semantic]` 和能在 CPU 上用 Sentence Transformers 同时编码图片与文字的模型，放在 `models/image-text/`。带齐权重、配置、处理器、分词器和模块文件。使用 EmbeddingGemma 2 时，需核对具体版本的[图文输入格式](skill/batch-shorts-pipeline/references/cli.md#optional-local-visual-search)。纯文本模型不适用 | 直接看 `prepare` 生成的联系表并回看原片选镜 |

在制作目录中按需执行下面两组命令。路径都相对于这个目录。只跑一组时，只需准备这一组的输入。

[查看实测版本和复现方法](skill/batch-shorts-pipeline/references/cli.md#reproduce-the-model-checks)。本仓库的示例视频可以直接测检索。转写请另备有实际说话声的录音或 TTS 配音。

### 验收转写

准备 `script.json` 和 `narration/` 下同编号的真实中文录音。示例把旁白提速至 1.25 倍，再用 CPU 转写，保留原速可用 `--speed 1`。MLX 用户将转写参数换为 `--backend mlx-whisper --model models/whisper-mlx`。

```sh
bsp tempo --input script.json --audio-dir narration --speed 1.25 --output runs/audio-v1
bsp transcribe --input script.json --audio-dir runs/audio-v1 --backend faster-whisper --model models/whisper-ct2 --language zh --output runs/words-v1
bsp subtitle --input runs/words-v1/01.json --output runs/captions-01-v1
```

这次 CPU 测试把“缓缓”听成了“黄环”，生成的 ASS 仍按定稿显示“缓缓”。即使字幕质检没有报警，也要检查每个 `runs/words-v1/ID.json` 的 `word_timestamps` 是否非空，对照 `differences` 听核专名和数字。字幕命令只处理 01，其他编号各用新目录。已有外部逐词时间时，跳过转写，把字幕命令的 `--input` 改为对应时间文件，并加上 `--audio runs/audio-v1/01.wav`。

### 验收检索

在 `footage/` 放几段实拍素材，把查询词换成已知存在的画面。索引和搜索要用同一份模型、同一个路径。

```sh
bsp prepare --source footage --output runs/media-v1
bsp index --prepared runs/media-v1 --model models/image-text --output runs/index-v1
bsp search --prepared runs/media-v1 --model models/image-text --index-dir runs/index-v1 --query '舞台灯光' --top 3
```

检查搜索结果的 `hits` 是否非空，再按时间码回看原片，确认确实找到了目标画面。找不到 `models` 时，先检查当前目录和 `--model` 路径。只建空目录无效。重跑请换新的输出目录。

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

安装后，新开会话，复制上面的[上手提示词](#复制给-agent-的上手提示词)即可。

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

本版本采用 [MITNC-1.0](LICENSE)。此前按 MIT 发布的版本仍按原许可证使用；第三方材料沿用各自的许可。

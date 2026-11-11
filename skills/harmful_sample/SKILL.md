---
name: 有害样本.skill
description: 舆情评论区导出表 → 预筛 → 抓取队列表 → ego lite 定位截图（红框标出目标评论）→ 50 条一批的有害样本 Word（N.标题 / 链接 / 截图，一条一页）。用于用户提交舆情监测 .xlsx、要做有害样本批次、维护抓取进度表、续抓、出 Word 时。不编造任何未抓取到的内容。
---

# 有害样本 Skill

两条链路，**本地交付走 A**；B 是队友维护的云服务器任务台在用的旧链路，不要改它的行为。

| | A. 评论样本交付链路（本地，主力） | B. 服务器任务台链路（队友维护） |
|---|---|---|
| 调用方 | 人 / agent 在本机命令行 | `app/task_runner.py` |
| 抓取 | `capture_multi_platform_ego.sh`（ego lite，带登录态） | `capture_links.py` → `capture_playwright.py`（无头） |
| Word | `build_docx.py`（简洁版） | `excel_to_word.py`（带原文 + 违规评估框） |

Python 一律用 `youhaiyangben/.venv/bin/python`（系统 python3 没有 openpyxl / python-docx / PIL）。以下命令都在本目录 `scripts/` 下执行，`PY=../../../.venv/bin/python`。

---

## A. 评论样本交付链路

```text
评论区导出表.xlsx（几十万行）
  │ ① prefilter_excel.py        倾向性 + 可处置对象 + 攻击词，排除涉政词，按正文去重
  ▼
<事件>_预筛.xlsx（搜索结果=建议保留 / 待复核）
  │ ② queue_table.py init       一次性：生成唯一抓取总表
  ▼
<事件>_抓取队列_N条.xlsx ◄──────────────────────────────┐
  │ ③ queue_table.py todo       导出下一批未抓 → links_manifest.json │
  ▼                                                       │
  │ ④ capture_multi_platform_ego.sh  ego lite 定位评论、红框、截图   │
  │    crop_screenshots.py           非抖音平台按 crop 裁剪          │
  ▼                                                       │
抓取批次/<日期>_<说明>/screenshots_manifest.json            │
  │ ⑤ build_docx.py             有效截图 → 50 条一批 Word         │
  │ ⑥ queue_table.py sync       回写已抓 / 失效 ──────────────────┘
```

目录约定见 `样本制作器/output/README.md`：每个事件一个目录，下设 `抓取批次/`、`交付Word/`、`_backup/`、`_archive/`。

### ① 预筛（每个事件一次）

```bash
$PY prefilter_excel.py <评论区导出.xlsx> <事件>_预筛.xlsx --case ../assets/cases/<事件>.json [--no-dedupe]
```

- 规则全在 case JSON：`sentiment`（倾向性）、`targets`（可处置对象 + 别名正则）、`attack`（攻击词）、`exclude`（命中即整条剔除，如巡视组/中纪委等涉政表述）。换事件只复制改 JSON，脚本不动。
- 只看评论文字本身；对象或攻击词只出现在配图 OCR 里的，一律进「待复核」。
- 跑完人工复核「待复核」，要保留的剪切到「搜索结果」。

### ② 建抓取队列表（每个事件一次）

```bash
$PY queue_table.py init <事件>_预筛.xlsx <事件>_抓取队列_N条.xlsx
```

团队**只认这一张表**。列：新序号 / 是否建议保留 / …… / 是否抓取（未抓 / 已抓 / 失效）/ 抓取时间。已有别人交付的 Word 时，先 `sync` 一遍把它们标成已抓（见 ⑥）。

### ③ 导出下一批

```bash
$PY queue_table.py todo <队列.xlsx> ../../../../output/<事件>/抓取批次/<日期>_<说明>/links_manifest.json \
    [--limit 300] [--source 抖音] [--keep-only] [--from-seq N]
```

`item_id` = 新序号；抖音链接自动转成 `www.douyin.com/video/<id>`（share 链接会跳验证码页），原链接保存在 `orig_link`，Word 里写原链接。

### ④ 抓取

先在 ego lite 的任务空间 `douyin comment capture` 里登录要抓的平台（抖音必登；头条 / 微博 / 快手 / B站按需）。

```bash
bash capture_multi_platform_ego.sh <批次目录>/links_manifest.json <批次目录> [--limit N] [--start N] [--chunk 20] [--max-scrolls 20]
$PY crop_screenshots.py <批次目录>/screenshots_manifest.json     # 非抖音平台全视口截图 → 裁出目标评论；可重复运行
```

- **中断后重跑同一命令即续跑**，终态（ok / video_deleted / not_found / deleted / login_required …）不再重抓。
- 退出码 3 = `STOP`：掉登录或连续验证码，在 ego lite 里处理后重跑；连续 15 条无有效结果也会熔断停止。
- 单线程、别并发；工具选型和 ego 的坑见项目级 skill `capture-tool-selection`。

状态含义：`ok` 截到并红框；`deleted` 页面明说已删（也是有效证据，附图）；`video_deleted / not_found / no_comment_panel / not_douyin_video / no_text / unsupported` 确认抓不到（可标「失效」）；`captcha / login_wall / login_required / error` 下次重试。

### ⑤ 出交付 Word

```bash
$PY build_docx.py --manifest <批次目录>/screenshots_manifest.json [更多批次清单 ...] \
    --skip-missing --exclude-docx ../../../../output/<事件>/交付Word/*/*.docx \
    --outdir ../../../../output/<事件>/交付Word/我方 --name "11月12日-抖音-第{cn}批" [--dry-run]
```

- 版式（硬约束）：A4，`N.标题` 10.5pt / 链接 9pt 蓝 / 截图居中，横图宽 14.6cm、竖图高 21cm，一条一页，50 条一批，编号跨批连续。
- `--skip-missing` 只收有可用截图的；`--exclude-docx` 排除已交付过的链接；`--dedupe url`（默认）同一视频只收一条，`url+title` 同视频不同评论都收；`--start-num` 续接编号。
- 生成前先 `--dry-run` 看收录条数。详细说明见项目级 skill `word-build`。

### ⑥ 回写队列表

```bash
$PY queue_table.py sync <队列.xlsx> <批次目录>/screenshots_manifest.json [--mark-invalid] [--date 2026-11-12] [--dry-run]
$PY queue_table.py sync <队列.xlsx> <交付Word/队友/*.docx>      # 别人交付的 Word：按链接标已抓
$PY queue_table.py stats <队列.xlsx>
```

- todo 导出的清单按新序号精确回写；其他清单和 Word 按链接回写（同一视频下所有行一起标，团队惯例）。
- 写前自动备份到 `<事件>/_backup/`。
- 「排除队友」「涉政过滤」这类事件特有逻辑不写进脚本：涉政在 ① 的 case JSON 里排除，队友进度通过 ⑥ sync 他们的 Word 体现。

---

## B. 服务器任务台链路（`app/task_runner.py` 调用，队友维护）

```bash
$PY excel_to_word.py input.xlsx --output-dir output --dry-run
$PY capture_links.py output/links_manifest.json --output-dir output/screenshots --engine playwright --profile desktop --full-page true
$PY quality_check_screenshots.py output/screenshots/screenshots_manifest.json
$PY excel_to_word.py input.xlsx --output-dir output --screenshots-manifest output/screenshots/screenshot_quality_manifest.json
```

- 读 `搜索结果` sheet，按链接去重（「文章类型」=评论时按链接+正文），50 条一批，Word 带 `原文：`、作者、`截图待补：<原因>` 和橙色【违规要素】评估框。
- 字段映射见 `references/field_mapping.md`，违规要素规则见 `references/violation_rules.md`；`CLASSIFY_MODE=llm` 时调大模型判定，否则关键词兜底。
- `capture_drission.py` / `captcha_detector.py` / `export_cookies.py` 是这条链路的配套，不要删。

---

## 通用原则

- 只用抓到的内容，不编造视频或页面内容；缺图就留白或不收录。
- 不破解验证码，撞验证码冷却后重试或留白。
- 交付前抽查首批、中间批、末批：条数 ≤ 50、编号连续、图片不溢出（`wp:extent` 宽 ≤ 14.6cm、高 ≤ 21cm）、分页符 = 条数 − 1。
- 已归档、不要再调用：`../legacy/`（douyin-harmful-sample 新链、抖音专用抓取脚本）。

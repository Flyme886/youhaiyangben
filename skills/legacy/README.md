# legacy（已归档，不要使用）

此目录存放**已归档、不再使用**的抓取体系，仅作历史参考，不要在新任务中调用。

## 归档内容

### `douyin-harmful-sample/`（2026-11-11 归档）

这是曾并行存在的一套「一条命令端到端」抓取体系（`run.sh`），与主体系 `harmful_sample/` 功能重叠。

**归档原因**：2026-11-11 决定「以旧链 `harmful_sample/` 为主」合并统一。新链的以下优点已被**吸收进主体系** `harmful_sample/scripts/capture_multi_platform_ego.js`：

1. **watchdog 超时保护**（`withTimeout`，卡死抛 `WATCHDOG:` 而非整体挂起）
2. **连续失败熔断**（连续 15 条无有效结果自动停止）
3. **通用登录/扫码遮罩清理**（`hideMask`）
4. **状态判定认错误页特征**（captcha/deleted/login_wall/blocked_or_blank）

新链独有的「探测步骤」（每平台先抓 1 条验证可达性）的思路已记录在 `harmful_sample/SKILL.md`，可按需手动执行。

### `douyin-only-capture/`（2026-11-11 归档）

抖音专用抓取脚本 `capture_douyin_comments_ego.js/.sh` 和早期无登录态原型 `capture_douyin_comments.js`。
抖音定位逻辑已逐行并入 `harmful_sample/scripts/capture_multi_platform_ego.js` 的 `captureDouyin`（并多了 watchdog 和遮罩清理）。
旧脚本默认翻 40 屏，新脚本默认 20，需要深挖时用 `capture_multi_platform_ego.sh --max-scrolls 40`。

### Word 生成器已提取（2026-11-11）

新链的 `scripts/mp/build_docx.py` 已提取并改造为**主体系的统一 Word build 能力**：
`harmful_sample/scripts/build_docx.py`

改造点：版式统一为「A4 + 一条一页 + 图片限宽限高」（横图 14.6cm / 竖图 21cm，标题 10.5pt 不加粗），替代旧版（Letter + 连续排版 + 标题 12pt 加粗 + 横图 16cm）。旧版仍保留在本目录作历史参考，不要调用。使用方式见项目级 skill `word-build`。

## 主体系

统一后的唯一抓取体系：`skills/harmful_sample/`，入口 `SKILL.md`。
统一 Word 生成：`harmful_sample/scripts/build_docx.py`，入口项目级 skill `word-build`。
抓取队列表维护：`harmful_sample/scripts/queue_table.py`。

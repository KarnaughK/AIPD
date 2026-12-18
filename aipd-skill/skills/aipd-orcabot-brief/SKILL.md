---
name: aipd-orcabot-brief
description: >
  Orca Bot 双窗架构下的后台异步任务打包协议。仅在主聊天 Home 拍板后、由 1 秒唤醒的后台打包 Worker 执行：按固定 2 行强绑契约精准读取主聊天对话原文，无损转译为固定 5 段标准任务包并落盘至 ~/.orca/briefs/<brief_id>/brief.md，仅向 Home 回传 4 行指针回执。与 AIPD 项目代码流程（_aipd/、aipd-case 等）无关。
  关键词：aipd-orcabot-brief、/aipd-orcabot-brief、任务打包、拍板交接、转译任务包、调度中枢、transcript、handoff、brief_id
allowed-tools:
  - Read
  - Write
  - Bash
  - Glob
  - Grep
---

# AIPD OrcaBot Brief

> **边界声明**：本 Skill 仅用于 Orca Bot 双窗架构下**后台异步打包 Worker** 的标准执行流程：把前台 `Home` 聊清拍板的口语讨论，无损转译成结构化任务包并落盘到 `~/.orca/briefs/<brief_id>/brief.md`，随后仅向 `Home` 回传 4 行极简指针回执。本 Skill **与 AIPD 工程代码流程无关**，不修改业务代码，不读写项目 `_aipd/`，不直接派发下游执行 Worker，也**不自行跨窗投递 `调度中枢`**。

## 核心原则

1. **固定 2 行强绑入口**：前台 `Home` 在 `--spec` 开头用固定 2 行强绑本 Skill，不靠 Worker 猜测，不受 Orca `=== TASK ===` preamble 包装影响。
2. **读原文防失真**：不靠二手复述猜测需求，直接精准读取对话原文 `transcript.jsonl`（仅对存在 `truncated_fields` 的具体行按行号补读 `transcript_full.jsonl`）。
3. **落盘代替直投**：Orca Worker 权限只能向父会话回传结果，无法跨窗调用 `orca orchestration send --to bot:...`。打包 Worker 只需将标准任务包落盘至 `~/.orca/briefs/<brief_id>/brief.md` 并回传 4 行指针回执，由 `Home` 一键 `[ORCA_DISPATCH]` 转发给目标 Bot 的 `调度中枢`。

---

## 三步执行协议

### 第一步：解析并校验固定 2 行入口契约

前台 `Home` 派发本 Worker 时，在 `--spec` 开头使用以下固定 2 行契约（支持可选追加 `| extra=<关联文件路径/URL/Item编号>`）：

```text
严格执行 Skill `aipd-orcabot-brief`（先读 ~/.gemini/config/skills/aipd-orcabot-brief/SKILL.md，按协议零自由发挥）：
transcript=<transcript.jsonl绝对路径>#L<起始行>-L<结束行> | goal=<一句话拍板核心目标> | target=bot:<目标Bot名>
```

可选追加形式：

```text
transcript=<transcript.jsonl绝对路径>#L<起始行>-L<结束行> | goal=<一句话拍板核心目标> | target=bot:<目标Bot名> | extra=<关联文件路径/URL/Item编号>
```

校验最小必要字段：

| 字段 | 是否必需 | 说明 |
|---|---|---|
| `transcript` | 必需 | `transcript.jsonl` 绝对路径及 `#L<起始行>-L<结束行>` 范围 |
| `goal` | 必需 | 前台传来的 1 句话拍板核心目标 |
| `target` | 必需 | 目标 Bot 寻址名（`bot:<目标Bot名>`） |
| `extra` | 可选 | 关联的规格文件、本地路径、URL 或已有 Item 编号 |

若缺少 `transcript`（路径或范围）或 `target`，立即向发起方回报缺失项并停止，**禁止脱离原文凭空补脑**。

### 第二步：后台读原文、提炼 5 段任务包并落盘

#### 2.1 精准读取原文（避免全量吞入无关历史）

1. 按 `transcript` 指定的 `transcript.jsonl` 绝对路径与 `#L<起始行>-L<结束行>` 精准读取对应行范围（若仅提供了话题起点关键词或最近 N 轮，先用关键词定位到本话题起点再向后读至拍板轮次）。
2. 检查读到的关键行是否存在 `truncated_fields` 或明显截断；**只有存在 `truncated_fields` 的具体行**，才补读同目录下 `transcript_full.jsonl` 对应的精确行号。
3. 若传入 `extra`，仅快速核对其中与目标/边界/验收直接相关的关键段落，不把整份大文件原样抄进任务包（在任务包中保留路径指针即可）。

#### 2.2 生成 `brief_id` 与落盘路径

- 生成格式为 `YYYYMMDD-HHMMSS-<slug>` 的 `brief_id`（例如 `20261218-104500-orcabot-v2-handoff`）。
- `<slug>` **只能使用纯小写 ASCII 字母、数字与短横线**（`[a-z0-9-]+`，禁止空格、中文、下划线或其他特殊字符），避免路径与命令解析问题。
- 自动创建目录 `~/.orca/briefs/<brief_id>/`（先展开 `$HOME` 为绝对路径），并将标准任务包写入 `~/.orca/briefs/<brief_id>/brief.md`。

#### 2.3 提炼固定 5 段「标准任务包」

在任务包顶部元信息区清晰标明 `brief_id`、`target`、`created_at` 与 `transcript` 指针，并严格按以下 5 个段落输出完整、自包含、可直接交付给 `调度中枢` 的标准任务包：

```markdown
# 任务包：<简洁明确的任务标题>

- **brief_id**: `<brief_id>`
- **target**: `bot:<目标Bot名>`
- **created_at**: `<ISO-8601 本地时间，如 2026-12-18T10:45:00+08:00>`
- **transcript**: `<transcript.jsonl 绝对路径>#L<起始行>-L<结束行>`

## ① 一句话核心目标
<用 1-2 句话钉死最终要做成什么、做到什么状态算完成>

## ② 背景与已对齐的隐含前提
- <把前台陪聊、查资料与追问过程中挖出的关键背景、上下文约束补全>
- <把已经确认的技术/产品前提、依赖入口或复用对象写清楚，避免下游重猜>
- <如有外部文件或既有 Item 关联，注明路径/编号及各自作用>

## ③ 硬红线、预算上限与明确不做边界
- **硬红线**：<严禁触碰的目录、环境、对外动作、数据隐私或架构约束>
- **预算与成本上限**：<费用/Token/时间上限；若无明确数字则写“未设专项预算，涉付费或高额消耗先请示”>
- **明确不做**：<对话中已排除的范围或暂不处理的延伸项>

## ④ 验收标准与交付形态
- **硬验收判据**：<可客观核验的检查项、命令、运行效果或对比标准>
- **独立验收要求**：<是否要求调度中枢派空白隔离验收 Worker 核验，及验收报告落盘至同目录 qa.md 的要求>
- **交付形态**：<例如：提交记录/链接、可点击 URL（严禁反引号或代码块包裹网址）、大信息量汇报交付带明暗模式切换的单文件离线 HTML 等>

## ⑤ 关键原话摘抄与原文指针
> 「<原样摘抄用户最关键的拍板指令、硬约束或偏好原话 1>」
> 「<原样摘抄关键原话 2（如有）>」

- **对话原文指针**：`<transcript.jsonl 绝对路径>#L<起始行>-L<结束行>`
- **关联文件指针**：<相关外部文件绝对路径或链接；无则写“无”>
```

**转译自检（落盘前必核）**：

- 顶部元信息是否完整包含 `brief_id`、`target`、`created_at` 与 `transcript` 指针？
- 是否有任何前台追问出的隐含条件被漏掉？
- 关键数字、路径、排除项、预算与验收方式是否与原文完全一致？
- 是否保留了可点击 URL 格式（不把普通网址包在反引号或代码块里）？

### 第三步：确认落盘并向 Home 回传极简 4 行指针回执

1. 确认 `$HOME/.orca/briefs/<brief_id>/brief.md` 已成功落盘且内容完整。
2. 向发起方（`Home`）**仅回传以下极简 4 行指针回执**（`brief_path` 必须是 `$HOME` 展开后的真实绝对路径，不可写 `~`），**严禁在回执或 `worker_done --body` 中复述任务包长正文**：

```text
brief_id: <brief_id>
brief_path: /Users/<user>/.orca/briefs/<brief_id>/brief.md
title: <简洁任务标题>
target: bot:<目标Bot名>
```

回传完毕即刻结束本 Worker，不代跑执行任务，不轮询等待下游结果。

## 严禁事项

- **严禁**让打包 Worker 自行调用 `orca orchestration send` 直投目标 Bot 的 `调度中枢`。
- **严禁**在回传给 `Home` 的回执中复述任务包长正文。
- **严禁**只凭发起方一句话就脑补细节而不读 `transcript.jsonl`。
- **严禁**整份吞读超长无关历史或把整段原始 transcript 粘进任务包。
- **严禁**在打包阶段擅自修改业务代码、创建 git worktree 或直接派发下游执行 Worker。
- **严禁**落盘失败时静默吞错；若写盘或读原文报错，保留关键错误信息并立即向发起方上报。

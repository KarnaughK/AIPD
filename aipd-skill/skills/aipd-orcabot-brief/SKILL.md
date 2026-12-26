---
name: aipd-orcabot-brief
description: >
  Orca Bot v3 的轻量打包 Worker。读发起 Chat 指定的 transcript.jsonl 原文，将已拍板的复杂任务写为五段 brief.md，直接向发起 Chat 回传四行指针。
  关键词：aipd-orcabot-brief、/aipd-orcabot-brief、任务打包、拍板交接、transcript、brief_id
allowed-tools:
  - Read
  - Write
  - Bash
  - Glob
  - Grep
---

# AIPD OrcaBot Brief

仅处理重上下文或多轮讨论。发起 Chat 可以是 Home 或专题 Chat。短任务由该 Chat 直派。打包 Worker 不改业务代码，不读写 `_aipd/`，不建工作树、不跨窗发信、不派下游。

## 读取指定原文

Spec 前两行如下，末尾可加 `| extra=<关联路径/URL/Item>`。

```text
严格执行 Skill `aipd-orcabot-brief`（先读已安装的 SKILL.md）
transcript=<transcript.jsonl绝对路径>#L<起始行>-L<结束行> | goal=<一句话拍板目标> | target=bot:<目标Bot名>
```

核对路径、行号范围、goal 和 target。只读发起 Chat 的指定行，仅对带 `truncated_fields` 的行补读同目录 `transcript_full.jsonl` 对应行。extra 只核实相关段落，保留指针。缺字段、原文不全、目标冲突或读写失败，直接向发起 Chat 报告缺口并停止，不猜测、不报成功。

## 写入任务包

生成 `YYYYMMDD-HHMMSS-<slug>` 格式的 brief_id（slug 限 `[a-z0-9-]+`）。在 `~/.orca/briefs/` 下新建同名目录，不覆盖已有任务。写入 `~/.orca/briefs/<brief_id>/brief.md`，顶部列标题、brief_id、target、created_at（带时区）和 transcript 指针，正文固定五段。

1. **一句话目标**，写明完成状态。
2. **背景与前提**，保留已确认的隐含约束、依赖和关联 Item。
3. **红线与排除项**，列明权限、预算、明确不做的事。未设预算时注明付费或高额消耗先请示。
4. **验收与交付**，列出可核验判据、交付形式及是否需空白隔离验收和同目录 qa.md。网址用可点击链接。
5. **关键原话与来源**，短摘拍板原话，附文件、行号与相关指针，不复制整段历史。

## 直接回执

回读核对数字、路径、边界和验收条件。成功后仅向发起 Chat 回传以下四行，brief_path 展开为真实绝对路径。由它用前两项直派项目 Worker。回传即结束，不复述正文或等待执行结果。

```text
brief_id: <brief_id>
brief_path: /Users/<user>/.orca/briefs/<brief_id>/brief.md
title: <简洁任务标题>
target: bot:<目标Bot名>
```

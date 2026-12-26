"""All scans and writes here use a temporary HOME and a fake local Orca registry."""
import contextlib
import hashlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/aipd-orcabot-init/scripts"))
import protocol as p

HEADER = f"# 样本\n\n负责调研。\n\n{p.CONSTITUTION}\n\n## 1. 业务定位与专属边界\n\n绑定甲库，禁止外发，保留 HTML 交付。\n\n"
TAIL = "\n\n## 附录\n专属例外（保留末尾空格）  "


def marked(body, start=p.LEGACY_START):
    return HEADER + start + "\n" + body + p.END + TAIL


class Sandbox(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.root = self.home / ".orca/bots"
        self.root.mkdir(parents=True)
        self.bots = []
        self.target = p.template()
        self.old = self.target.replace("## 2. 每个 Chat 负责一条任务线", "## 2. 旧版样本")
        digest = hashlib.sha256(self.old.encode()).hexdigest()
        for mock in (patch.dict(os.environ, HOME=tmp.name),
                     patch.dict(p.RELEASES, {digest: "v2.2"}),
                     patch.object(p.subprocess, "run", side_effect=self.cli)):
            mock.start()
            self.addCleanup(mock.stop)

    def cli(self, args, **kwargs):
        self.assertEqual(args[1:], ["bot", "list", "--environment", "local", "--json"])
        result = {"ok": True, "result": {"bots": self.bots}}
        return subprocess.CompletedProcess(args, 0, json.dumps(result).encode())

    def bot(self, name, soul, where="local"):
        d = self.root / name
        d.mkdir()
        if where != "orphan":
            item = {"id": name, "name": "显示名" + name}
            if where == "remote":
                item["server"] = "paired"
            self.bots.append(item)
        (d / "bot.json").write_text(json.dumps({"id": name}))
        for file in ("MEMORY.md", "AGENTS.md", "CLAUDE.md"):
            (d / file).write_bytes(b"\xff\nreserved\r\n")
        path = d / "SOUL.md"
        path.write_bytes(soul.encode())
        return path

    def snapshot(self):
        return {f: (f.read_bytes(), f.stat().st_mtime_ns) for f in self.root.glob("*/*") if f.is_file()}

    def run_cmd(self, *args, answers=None, reject=False):
        log = io.StringIO()
        with patch.object(sys, "argv", ["protocol.py", *args]), \
                patch.object(sys.stdin, "isatty", return_value=answers is not None), \
                patch("builtins.input", side_effect=answers), \
                contextlib.redirect_stdout(log), contextlib.redirect_stderr(log):
            if reject:
                with self.assertRaises(SystemExit) as exc:
                    p.main()
                self.assertNotEqual(exc.exception.code, 0)
            else:
                p.main()
        return log.getvalue()

    def test_v3_template_and_foreground_result_rule(self):
        self.assertEqual(p.VERSION, "v3.1")
        self.assertEqual(p.START, "<!-- orcabot-protocol:start v3.1 -->")
        self.assertEqual(p.CONSTITUTION, "<!-- orcabot-constitution: v3.1 -->")
        self.assertEqual(p.RELEASES[hashlib.sha256(self.target.encode()).hexdigest()], "v3.1")
        skills = Path(__file__).resolve().parents[1] / "skills"
        init = (skills / "aipd-orcabot-init/SKILL.md").read_text(encoding="utf-8")
        brief = (skills / "aipd-orcabot-brief/SKILL.md").read_text(encoding="utf-8")
        tpl = init.split("````markdown\n", 1)[1].split("\n````", 1)[0]
        head = tpl.splitlines()
        self.assertEqual(head[0], "# <Bot 显示名称> SOUL")
        self.assertFalse(head[2].startswith("<!--"))
        self.assertEqual(head[4], p.CONSTITUTION)
        self.assertEqual(p.classify(self.root, "test", tpl.encode(), self.target).status, p.STATUS_LATEST)
        for doc in (self.target, brief):
            self.assertNotIn("调度中枢", doc)
            self.assertNotIn("ORCA_DISPATCH", doc)
            self.assertIn("发起 Chat", doc)
            self.assertIn("~/.orca/briefs/<brief_id>/brief.md", doc)
        spec = self.target.split("```text\n")[1].split("\n```")[0]
        self.assertEqual(len(spec.splitlines()), 2)
        self.assertIn(spec, brief)
        receipt = brief.split("```text\n")[-1].split("\n```")[0]
        self.assertEqual([x.split(":")[0] for x in receipt.splitlines()],
                         ["brief_id", "brief_path", "title", "target"])
        for phrase in ("--chat new", "--chat new --type handoff|question --subject '<简短专题>'",
                       "--chat <id>` 或 `--item <n>",
                       "orca bot chats close <chat-id> --bot '<目标Bot名>'",
                       "Chat 不能自关", "历史保留可重开",
                       "orca bot work list", "--worktree new-child --repo id:<repoId>",
                       "严格串行", "空白隔离", "两轮止损", "~/.orca/model-routing.md", "只读 `question`"):
            self.assertIn(phrase, self.target)
        delivery = self.target.split("## 7. ")[1]
        for phrase in ("前台正文直出关键结果", "贴出精炼核心内容与明确选项", "状态表",
                       "严禁因宿主“勿重复卡片”提示而只留一句尾巴", "仅纯过程回执", "`NO_REPLY`",
                       "专职调研 Bot", "可点击链接", "预估成本", "MEMORY.md"):
            self.assertIn(phrase, delivery)

    def test_historical_releases_and_upgrade_boundaries(self):
        # Keep tests runnable in a source archive without Git history.
        historical = {
            "v2": "7f0aed5d122a759db82a9ea802863bc3979508fe645c232207337f70ea9f1888",
            "v2.1": "d3cf29cfeb2a452190a822156117cf860c7519aac7cb6e0709b251f21a8217d8",
            "v2.2": "27df7f080c9ff3c2be3141e655fe0e6b809fd955c8df2d085bb901ee637c4f97",
            "v3": "113dba522f1c25aff23fdc742dc739074739bd62c6c4e87231b38818b8aaae1b",
        }
        for version, digest in historical.items():
            with self.subTest(version=version):
                self.assertEqual(p.RELEASES[digest], version)
                tag = f"<!-- orcabot-constitution: {version} -->"
                self.assertIn(tag, p.ACCEPTED_VERSIONS)
                header = HEADER.replace(p.CONSTITUTION, tag)
                body = self.old.replace("旧版样本", version)
                start = f"<!-- orcabot-protocol:start {version} -->" if version == "v3" else p.LEGACY_START
                with patch.dict(p.RELEASES, {hashlib.sha256(body.encode()).hexdigest(): version}):
                    m = self.bot("m" + version, header + start + "\n" + body + p.END + TAIL)
                    u = self.bot("u" + version, header + body)
                    verbose = self.run_cmd("--scan", "--verbose")
                    self.assertIn(f"AUTO | [ ] m{version} | 显示名m{version} | 已知旧模板，可同步", verbose)
                    self.assertIn(f"CONFIRM | [ ] u{version} | 显示名u{version} | 首次无标记", verbose)
                    self.run_cmd("--apply", "--migrate", "--bot", "u" + version)
                    self.assertEqual(u.read_text(), header + p.LEGACY_START + "\n" + body + p.END + "\n")
                    self.run_cmd("--apply", "--bot", "m" + version, "--bot", "u" + version)
                    for f, tail in ((m, TAIL), (u, "\n")):
                        self.assertEqual(f.read_bytes(), (header + p.START + "\n" + self.target + p.END + tail).encode())
                        row = p.classify(f.parent, version, f.read_bytes(), self.target)
                        self.assertEqual((row.bucket, row.status, row.action), ("CONFIRM", p.STATUS_OLD_MARKED, ""))
                        self.assertIn("待人工更新为 v3.1", row.reason)

    def test_unknown_misplaced_and_conflicting_tags_block_writes(self):
        old = marked(self.old)
        v2 = "<!-- orcabot-constitution: v2 -->"
        self.bot("misplaced", v2 + "\n" + old.replace(p.CONSTITUTION, ""))
        self.bot("unknown", old.replace("v3.1", "v2.0"))
        self.bot("nover", old.replace(p.CONSTITUTION, ""))
        self.bot("dup", old + "\n" + v2)
        self.bot("future", marked(self.target, p.START.replace("v3.1", "v4")))
        self.bot("wrong", marked(self.old, p.START))
        before = self.snapshot()
        verbose = self.run_cmd("--scan", "--verbose")
        self.assertEqual(verbose.count("核对标题、职责首段与宪法版本标"), 4)
        self.assertEqual(verbose.count("协议标记与正文版本不符"), 2)
        for d in self.root.iterdir():
            self.run_cmd("--apply", "--bot", d.name, reject=True)
            self.run_cmd("--apply", "--migrate", "--bot", d.name, reject=True)
        self.assertEqual(before, self.snapshot())

    def test_v3_unmarked_or_legacy_start(self):
        a = self.bot("a", HEADER + self.target)
        b = self.bot("b", marked(self.target))
        self.run_cmd("--apply", "--migrate", "--bot", "a")
        self.run_cmd("--apply", "--bot", "b")
        self.assertEqual(a.read_text(), marked(self.target, p.START).removesuffix(TAIL) + "\n")
        self.assertEqual(b.read_text(), marked(self.target, p.START))
        self.assertEqual(self.run_cmd().count("| 已最新 | 无需改动 |"), 2)

    def test_scan_default_zero_fluff_and_verbose_redacted_diff(self):
        self.bot("old", marked(self.old))
        self.bot("new", marked(self.target, p.START))
        self.bot("first", HEADER + self.target)
        self.bot("custom", marked(self.target + "专用 HTML 私密内容\n"))
        self.bot("shop", "# 店务\n\n日常预约")
        self.bot("left", marked(self.old), "orphan")
        self.bot("away", marked(self.old), "remote")
        before = self.snapshot()
        out = self.run_cmd()
        self.assertEqual(out, self.run_cmd("--scan"))
        self.assertEqual(before, self.snapshot())
        lines = out.strip().splitlines()
        self.assertEqual(lines[0], "总状态：改了一半（1 个已最新，2 个旧标记版，1 个无标记版，3 个建议跳过）")
        self.assertEqual(lines[2], "| Bot | 目录 | 当前状态 | 建议处理 |")
        self.assertEqual(lines[-1], p.CONFIRM_PROMPT)
        for phrase in ("某几个不动", "跳过的某几个改成 AIPD 系列"):
            self.assertIn(phrase, lines[-1])
        expected_rows = (
            "| 显示名old | old | 旧标记版 | 建议直接替换 |",
            "| 显示名new | new | 已最新 | 无需改动 |",
            "| 显示名first | first | AIPD 无标记版 | 建议更新为标记版 |",
            "| 显示名custom | custom | 旧标记版 | 建议直接替换 |",
            "| 显示名shop | shop | 非 AIPD / 孤儿目录 | 建议跳过 |",
            "| — | left | 非 AIPD / 孤儿目录 | 建议跳过 |",
            "| — | away | 非 AIPD / 孤儿目录 | 建议跳过 |",
        )
        table_rows = [line for line in lines if line.startswith("| ") and not line.startswith("| Bot |")]
        self.assertEqual(len(table_rows), 7)
        for row in expected_rows:
            self.assertIn(row, table_rows)
        for noise in ("diff -", "含 HTML 差异", "AUTO", "CONFIRM", "SKIP", "[ ] ", "诊断明细", "| — | — |", "私密内容"):
            self.assertNotIn(noise, out)
        verbose = self.run_cmd("--scan", "--verbose")
        self.assertEqual(verbose, self.run_cmd("--verbose"))
        self.assertEqual(before, self.snapshot())
        for cell in ("| 分桶 | 勾选（目录） | Bot | 依据 |", "AUTO | [ ] old", "AUTO | new",
                     "CONFIRM | [ ] first", "CONFIRM | custom", "diff -", "含 HTML 差异",
                     "SKIP | shop", "SKIP | left", "SKIP | away"):
            self.assertIn(cell, verbose)
        self.assertNotIn("私密内容", verbose)
        self.assertNotIn("绑定甲库", verbose)
        self.assertNotIn("负责调研。", verbose)
        self.assertNotIn("| — | — |", verbose)

    def test_summary_states_and_no_empty_buckets(self):
        self.bot("shop", "# 店务\n\n日常预约")
        out = self.run_cmd("--scan")
        self.assertEqual(out.splitlines()[0], "总状态：全部未接入标记版（1 个建议跳过）")
        self.bot("u1", HEADER + self.old)
        out = self.run_cmd("--scan")
        self.assertEqual(out.splitlines()[0], "总状态：全部未接入标记版（1 个无标记版，1 个建议跳过）")
        verbose = self.run_cmd("--scan", "--verbose")
        self.assertNotIn("| AUTO |", verbose)
        self.assertNotIn("| 无 |", verbose)
        self.bot("n1", marked(self.target, p.START))
        out = self.run_cmd("--scan")
        self.assertEqual(out.splitlines()[0], "总状态：改了一半（1 个已最新，1 个无标记版，1 个建议跳过）")
        self.run_cmd("--apply", "--migrate", "--bot", "u1")
        out = self.run_cmd("--scan")
        self.assertEqual(out.splitlines()[0], "总状态：改了一半（1 个已最新，1 个旧标记版，1 个建议跳过）")
        self.run_cmd("--apply", "--bot", "u1")
        out = self.run_cmd("--scan")
        self.assertEqual(out.splitlines()[0], "总状态：全最新（2 个已最新，1 个建议跳过）")
        verbose = self.run_cmd("--scan", "--verbose")
        self.assertNotIn("| CONFIRM |", verbose)
        self.assertNotIn("| 无 |", verbose)

    def test_summary_empty_root(self):
        out = self.run_cmd("--scan")
        self.assertEqual(out.splitlines()[0], "总状态：全部未接入标记版（未发现本机 Bot）")
        self.assertNotIn("| AUTO |", out)
        self.assertNotIn("| CONFIRM |", out)
        self.assertNotIn("| SKIP |", out)
        self.assertIn(p.CONFIRM_PROMPT, out)

    def test_sync_selected_preserves_every_other_byte(self):
        a = self.bot("a", marked(self.old))
        b = self.bot("b", marked(self.old).replace("\n", "\r\n"))
        self.bot("ignored", marked(self.old))
        before = self.snapshot()
        self.run_cmd("--apply", "--bot", "a", "--bot", "b", "--bot", "a")
        for f, nl in [(a, "\n"), (b, "\r\n")]:
            self.assertEqual(f.read_bytes(), marked(self.target, p.START).replace("\n", nl).encode())
            self.assertEqual(f.read_text().split("\n\n")[1:3], ["负责调研。", p.CONSTITUTION])
            backup, = f.parent.glob(".SOUL.*.bak")
            self.assertEqual(backup.read_bytes(), before.pop(f)[0])
            self.assertEqual(backup.stat().st_mode & 0o777, 0o600)
        after = self.snapshot()
        self.assertEqual(before, {f: after[f] for f in before})
        self.assertIn("| 显示名a | a | 已最新 | 无需改动 |", self.run_cmd())
        self.assertNotIn("[ ] a ", self.run_cmd("--verbose"))
        self.run_cmd("--apply", "--bot", "a", reject=True)
        self.assertEqual(after, self.snapshot())

    def test_checkbox_defaults_no(self):
        a = self.bot("a", marked(self.old))
        b = self.bot("b", marked(self.old))
        self.run_cmd("--apply", answers=["", "y"])
        self.assertEqual(a.read_text(), marked(self.old))
        self.assertEqual(b.read_text(), marked(self.target, p.START))

    def test_migration_only_adds_markers(self):
        f = self.bot("a", HEADER + self.old)
        before = self.snapshot()
        self.run_cmd("--apply", "--bot", "a", reject=True)
        self.assertEqual(before, self.snapshot())
        self.run_cmd("--apply", "--migrate", "--bot", "a")
        self.assertEqual(f.read_bytes(), (HEADER + p.LEGACY_START + "\n" + self.old + p.END + "\n").encode())
        self.run_cmd("--apply", "--bot", "a")
        self.assertEqual(f.read_bytes(), (HEADER + p.START + "\n" + self.target + p.END + "\n").encode())
        self.assertEqual(before[f.parent/"MEMORY.md"], self.snapshot()[f.parent/"MEMORY.md"])

    def test_refuse_unselected_or_ineligible_batch(self):
        self.bot("ok", marked(self.old))
        self.bot("orphan", marked(self.old), "orphan")
        self.bot("shop", "只接店务")
        self.bot("drift", marked(self.old + "专属 HTML\n"))
        self.bot("mixed", HEADER + self.target + TAIL)
        self.bot("custom", HEADER + "## 双窗调度宪法\n调度中枢\n")
        before = self.snapshot()
        self.run_cmd("--apply", reject=True)
        self.run_cmd("--bot", "ok", reject=True)
        for name in ["orphan", "shop", "drift", "mixed", "custom", "../ok"]:
            self.run_cmd("--apply", "--bot", "ok", "--bot", name, reject=True)
            self.run_cmd("--apply", "--migrate", "--bot", name, reject=True)
        self.assertEqual(before, self.snapshot())

    def test_boundary_and_specialty_guards(self):
        good = marked(self.target, p.START)
        for i, text in enumerate([good.replace(p.END, ""), good + "\n" + p.START,
                                  good.replace(p.START, p.END), good.replace("## 1.", "## 2."),
                                  p.CONSTITUTION + "\n" + good.replace(p.CONSTITUTION, ""),
                                  good.replace("负责调研。", "<!-- hidden -->"),
                                  good.replace("\n", "\r\n", 1)]):
            self.bot(str(i), text)
        before = self.snapshot()
        self.assertEqual(self.run_cmd("--verbose").count("| CONFIRM |"), 7)
        self.assertEqual(self.run_cmd().count("| 旧标记版 | 建议直接替换 |"), 7)
        self.run_cmd("--apply", answers=[])
        self.assertEqual(before, self.snapshot())

    def test_links_and_duplicate_ids(self):
        a = self.bot("a", marked(self.old))
        b = self.bot("b", marked(self.old))
        (b.parent/"bot.json").write_bytes((a.parent/"bot.json").read_bytes())
        c = self.bot("c", marked(self.old))
        c.unlink()
        c.symlink_to(a)
        (self.root/"linked").symlink_to(b.parent)
        self.assertEqual(self.run_cmd("--verbose").count("| SKIP |"), 4)
        self.assertEqual(self.run_cmd().count("| 非 AIPD / 孤儿目录 | 建议跳过 |"), 4)

    def test_backup_failure_aborts_before_replace(self):
        f = self.bot("a", marked(self.old))
        read = Path.read_bytes
        with patch.object(Path, "read_bytes", lambda path: b"" if path.suffix == ".bak" else read(path)):
            with self.assertRaisesRegex(ValueError, "backup mismatch"):
                self.run_cmd("--apply", "--bot", "a")
        self.assertEqual(f.read_text(), marked(self.old))

    def test_atomic_replace_failure_preserves_original_and_private_backup(self):
        f = self.bot("a", marked(self.old))
        before = f.read_bytes()
        with patch.object(p.os, "replace", side_effect=OSError("replace failed")) as replace:
            with self.assertRaisesRegex(OSError, "replace failed"):
                self.run_cmd("--apply", "--bot", "a")
        staged, destination = replace.call_args.args
        self.assertEqual((staged.parent, destination), (f.parent, f))
        self.assertFalse(staged.exists())
        self.assertEqual(f.read_bytes(), before)
        backup, = f.parent.glob(".SOUL.*.bak")
        self.assertEqual(backup.read_bytes(), before)
        self.assertEqual(backup.stat().st_mode & 0o777, 0o600)

    def test_post_write_verification(self):
        self.bot("a", marked(self.old))
        with patch.object(p.os, "replace"), self.assertRaisesRegex(ValueError, "verification failed"):
            self.run_cmd("--apply", "--bot", "a")

    def test_concurrent_change(self):
        f = self.bot("a", marked(self.old))
        row, = p.scan(self.root)
        f.write_bytes(b"newer")
        with self.assertRaisesRegex(ValueError, "file changed"):
            p.write(row)
        self.assertEqual(f.read_bytes(), b"newer")

    def test_cli_failure_stops_apply(self):
        self.bot("a", marked(self.old))
        before = self.snapshot()
        p.subprocess.run.side_effect = subprocess.CalledProcessError(1, "offline")
        with self.assertRaises(subprocess.CalledProcessError):
            self.run_cmd("--apply", "--bot", "a")
        self.assertEqual(before, self.snapshot())


if __name__ == "__main__":
    unittest.main()

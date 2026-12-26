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

HEADER = f"# 样本\n\n负责调研。\n\n{p.VERSION}\n\n## 1. 业务定位与专属边界\n\n绑定甲库，禁止外发，保留 HTML 交付。\n\n"
TAIL = "\n\n## 附录\n专属例外（保留末尾空格）  "


def marked(body):
    return HEADER + p.START + "\n" + body + p.END + TAIL


class Sandbox(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.root = self.home / ".orca/bots"
        self.root.mkdir(parents=True)
        self.bots = []
        self.target = p.template()
        self.old = self.target.replace("双窗解耦架构", "双窗旧版样本")
        digest = hashlib.sha256(self.old.encode()).hexdigest()
        for mock in (patch.dict(os.environ, HOME=tmp.name),
                     patch.object(p, "RELEASES", p.RELEASES | {digest}),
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

    def test_v22_template_and_foreground_result_rule(self):
        self.assertEqual(p.VERSION, "<!-- orcabot-constitution: v2.2 -->")
        self.assertIn("<!-- orcabot-constitution: v2.1 -->", p.ACCEPTED_VERSIONS)
        for digest in (
            "7f0aed5d122a759db82a9ea802863bc3979508fe645c232207337f70ea9f1888",
            "d3cf29cfeb2a452190a822156117cf860c7519aac7cb6e0709b251f21a8217d8",
            "27df7f080c9ff3c2be3141e655fe0e6b809fd955c8df2d085bb901ee637c4f97",
        ):
            self.assertIn(digest, p.RELEASES)
        self.assertEqual(
            hashlib.sha256(self.target.encode()).hexdigest(),
            "27df7f080c9ff3c2be3141e655fe0e6b809fd955c8df2d085bb901ee637c4f97",
        )
        for phrase in (
            "## 3. 主聊天拍板交接铁律（v2.2 三步闭环）",
            "## 7. 通用交付体验、权责与 Memory 规则",
            "前台正文直出关键结果",
            "贴出精炼核心内容与明确选项",
            "严禁因宿主“勿重复卡片”提示而只留一句尾巴",
            "仅纯过程回执（如“已建单开干”）静默 `NO_REPLY`",
        ):
            self.assertIn(phrase, self.target)
        skill = (Path(__file__).resolve().parents[1] / "skills/aipd-orcabot-init/SKILL.md").read_text(encoding="utf-8")
        tpl_head = skill.split("## 统一 `SOUL.md` 宪法模板（v2.2）", 1)[1].split("````markdown\n", 1)[1].splitlines()
        self.assertEqual(tpl_head[0], "# <Bot 显示名称> SOUL")
        self.assertFalse(tpl_head[2].startswith("<!--"))
        self.assertEqual(tpl_head[4], p.VERSION)
        for marker in (
            "## 核心架构模型（单 Bot 内部，v2.2 三步闭环）",
            "生成 `v2.2` `SOUL.md`",
            "平滑升级到最新统一宪法 `v2.2`",
            "当前宪法版本（`v2.2`）",
        ):
            self.assertIn(marker, skill)

    def test_v21_legacy_version_and_unmarked_compat(self):
        v21 = "<!-- orcabot-constitution: v2.1 -->"
        v21_header = HEADER.replace(p.VERSION, v21)
        m = self.bot("m21", v21_header + p.START + "\n" + self.old + p.END + TAIL)
        u = self.bot("u21", v21_header + self.old)
        misplaced = self.bot("badpos", v21 + "\n" + v21_header.replace(v21, "") + p.START + "\n" + self.old + p.END + TAIL)
        v20 = self.bot("v20", HEADER.replace(p.VERSION, "<!-- orcabot-constitution: v2.0 -->") + p.START + "\n" + self.old + p.END + TAIL)
        noversion = self.bot("nover", HEADER.replace(p.VERSION + "\n\n", "") + self.old)
        dup = self.bot("dup", v21_header + p.START + "\n" + self.old + p.END + "\n" + p.VERSION)
        before = self.snapshot()

        verbose = self.run_cmd("--scan", "--verbose")
        self.assertIn("AUTO | [ ] m21 | 显示名m21 | 已知旧模板，可同步（同步后需人工更新版本标）", verbose)
        self.assertIn("CONFIRM | [ ] u21 | 显示名u21 | 首次无标记，已知模板，仅加标", verbose)
        for key in ("badpos", "v20", "nover", "dup"):
            self.assertIn(f"CONFIRM | {key} | 显示名{key} | 核对标题、职责首段与 v2.2/v2.1 版本标", verbose)
            self.run_cmd("--apply", "--bot", key, reject=True)
            self.run_cmd("--apply", "--migrate", "--bot", key, reject=True)
        self.assertEqual(before, self.snapshot())

        self.run_cmd("--apply", "--bot", "m21")
        self.assertEqual(m.read_bytes(), (v21_header + p.START + "\n" + self.target + p.END + TAIL).encode())
        after_m = self.run_cmd("--scan", "--verbose")
        self.assertIn("CONFIRM | m21 | 显示名m21 | 正文已最新，版本标仍为旧版，待人工更新为 v2.2", after_m)
        self.assertNotIn("AUTO | m21", after_m)
        self.assertNotIn("已最新", self.run_cmd("--scan"))
        self.run_cmd("--apply", "--bot", "m21", reject=True)

        self.run_cmd("--apply", "--migrate", "--bot", "u21")
        self.assertEqual(u.read_bytes(), (v21_header + p.START + "\n" + self.old + p.END + "\n").encode())
        self.assertIn("AUTO | [ ] u21 | 显示名u21 | 已知旧模板，可同步（同步后需人工更新版本标）", self.run_cmd("--scan", "--verbose"))
        for unchanged in (misplaced, v20, noversion, dup):
            self.assertEqual(unchanged.read_bytes(), before[unchanged][0])

    def test_scan_default_zero_fluff_and_verbose_redacted_diff(self):
        self.bot("old", marked(self.old))
        self.bot("new", marked(self.target))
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
        self.bot("n1", marked(self.target))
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
            self.assertEqual(f.read_bytes(), marked(self.target).replace("\n", nl).encode())
            self.assertEqual(f.read_text().split("\n\n")[1:3], ["负责调研。", p.VERSION])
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
        self.assertEqual(b.read_text(), marked(self.target))

    def test_migration_only_adds_markers(self):
        f = self.bot("a", HEADER + self.old)
        before = self.snapshot()
        self.run_cmd("--apply", "--bot", "a", reject=True)
        self.assertEqual(before, self.snapshot())
        self.run_cmd("--apply", "--migrate", "--bot", "a")
        self.assertEqual(f.read_bytes(), (HEADER + p.START + "\n" + self.old + p.END + "\n").encode())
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
        good = marked(self.old)
        for i, text in enumerate([good.replace(p.END, ""), good + "\n" + p.START,
                                  good.replace(p.START, p.END), good.replace("## 1.", "## 2."),
                                  p.VERSION + "\n" + good.replace(p.VERSION, ""),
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

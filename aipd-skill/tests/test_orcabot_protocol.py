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

    def test_scan_buckets_and_redacted_diff(self):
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
        for cell in ("AUTO | [ ] old", "AUTO | new", "CONFIRM | [ ] first", "CONFIRM | custom",
                     "diff -", "含 HTML 差异", "SKIP | shop", "SKIP | left", "SKIP | away"):
            self.assertIn(cell, out)
        self.assertNotIn("私密内容", out)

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
        self.assertNotIn("[ ] a ", self.run_cmd())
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
        self.assertEqual(self.run_cmd().count("| CONFIRM |"), 7)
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
        self.assertEqual(self.run_cmd().count("| SKIP |"), 4)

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

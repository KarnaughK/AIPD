#!/usr/bin/env python3
"""Scan local Orca SOUL files. Only reviewed protocol bytes are replaceable."""
import argparse
import difflib
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import tempfile
from collections import Counter
from dataclasses import dataclass

VERSION = "v3.1"
CONSTITUTION = f"<!-- orcabot-constitution: {VERSION} -->"
LEGACY_START = "<!-- orcabot-protocol:start -->"
START = f"<!-- orcabot-protocol:start {VERSION} -->"
END = "<!-- orcabot-protocol:end -->"
# SHA-256 of complete, reviewed sections 2–7 (LF, including final newline).
RELEASES = {
    "7f0aed5d122a759db82a9ea802863bc3979508fe645c232207337f70ea9f1888": "v2",    # 18ad69d
    "d3cf29cfeb2a452190a822156117cf860c7519aac7cb6e0709b251f21a8217d8": "v2.1",  # 650ee3f
    "27df7f080c9ff3c2be3141e655fe0e6b809fd955c8df2d085bb901ee637c4f97": "v2.2",  # 0e6c885
    "113dba522f1c25aff23fdc742dc739074739bd62c6c4e87231b38818b8aaae1b": "v3",    # d0f2133
    "1433b41a16a0992b4288b4ba9d6d58cc6ad0c15a4b962d1e47bbbc83200d8902": VERSION,
}
ACCEPTED_VERSIONS = {f"<!-- orcabot-constitution: {v} -->" for v in RELEASES.values()}


def template():
    doc = (Path(__file__).resolve().parents[1] / "SKILL.md").read_text(encoding="utf-8")
    body, = re.findall(rf"^{START}\n(.*?)^{END}$", doc, re.M | re.S)
    if (doc.count(START) != 1 or doc.count(END) != 1 or
            re.findall(r"^## (\d+)\.", body, re.M) != list("234567") or
            doc.count(CONSTITUTION) != 1 or
            RELEASES.get(hashlib.sha256(body.encode()).hexdigest()) != VERSION):
        raise ValueError("unreviewed template")
    return body


def registry():
    proc = subprocess.run([os.environ.get("ORCA_CLI_COMMAND") or "orca", "bot", "list",
                           "--environment", "local", "--json"], capture_output=True,
                          check=True, timeout=30)
    result = json.loads(proc.stdout)
    bots = result["result"]["bots"]
    if result["ok"] is not True or not isinstance(bots, list):
        raise ValueError("invalid registry")
    local = {}
    for bot in bots:
        if "server" in bot or "client" in bot:
            continue
        key = bot["id"]
        if not isinstance(key, str) or not key or key in local or not isinstance(bot["name"], str):
            raise ValueError("invalid registration")
        local[key] = bot["name"]
    return local


def diff(old, new):
    """Only report hunk coordinates, never copy private free text to stdout."""
    a, b = old.splitlines(), new.splitlines()
    hunks = []
    for tag, i, j, k, l in difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
        if tag != "equal":
            hunks.append(f"-{i+1 if j>i else i},{j-i} +{k+1 if l>k else k},{l-k}")
    html = "，含 HTML 差异" if [s for s in a if "HTML" in s] != [s for s in b if "HTML" in s] else ""
    return "diff " + (" / ".join(hunks) or "换行") + html


STATUS_LATEST = "已最新"
STATUS_OLD_MARKED = "旧标记版"
STATUS_UNMARKED = "AIPD 无标记版"
STATUS_SKIP = "非 AIPD / 孤儿目录"
SUGGESTIONS = {
    STATUS_LATEST: "无需改动",
    STATUS_OLD_MARKED: "建议直接替换",
    STATUS_UNMARKED: "建议更新为标记版",
    STATUS_SKIP: "建议跳过",
}
CONFIRM_PROMPT = "确认后即可全量执行；如需调整，请说明「某几个不动」或「跳过的某几个改成 AIPD 系列」。"


@dataclass
class Row:
    directory: Path
    name: str
    bucket: str
    reason: str
    action: str = ""
    before: bytes = b""
    after: bytes = b""
    status: str = ""


def classify(directory, name, raw, target):
    text = raw.decode("utf-8")
    nl = "\r\n" if "\r\n" in text else "\n"
    s = text.replace(nl, "\n")
    marked = "orcabot-protocol" in s
    legacy = "调度中枢" in s and ("双窗" in s or "ORCA_DISPATCH" in s)
    if not marked and not legacy and "orcabot-constitution:" not in s and target not in s:
        return Row(directory, name, "SKIP", "异构或无公共协议", status=STATUS_SKIP)
    status = STATUS_OLD_MARKED if marked else STATUS_UNMARKED

    def review(reason):
        return Row(directory, name, "CONFIRM", reason, status=status)

    if "\r" in s or s.replace("\n", nl) != text:
        return review("混合换行")
    if marked:
        block = re.search(rf"^<!-- orcabot-protocol:start(?: (v[0-9.]+))? -->\n(.*?)^{END}$",
                          s, re.M | re.S)
        if s.count("orcabot-protocol") != 2 or not block:
            return review("标记异常")
        prefix, suffix = s[:block.start()], s[block.end():]
        tag, body = block.groups()
    else:
        starts = list(re.finditer(r"^## 2\. ", s, re.M))
        if len(starts) != 1:
            return review("首次无标记，非标准章节，人工划界")
        offset = starts[0].start()
        prefix, body = s[:offset], s[offset:]
    lines = [line for line in prefix.splitlines() if line.strip()]
    if (len(lines) < 4 or not lines[0].startswith("# ") or not lines[0][2:].strip() or
            lines[1].strip().startswith(("#", "<!--")) or lines[2] not in ACCEPTED_VERSIONS or
            s.count("orcabot-constitution") != 1):
        return review("核对标题、职责首段与宪法版本标")
    if (not lines[3].startswith("## 1. ") or
            re.findall(r"^## (\d+)\.", prefix, re.M) != ["1"]):
        return review("第 1 节边界异常")
    release = RELEASES.get(hashlib.sha256(body.encode()).hexdigest())
    if not release:
        return review(("协议偏离，" if marked else "首次无标记且偏离，") + diff(body, target))
    if not marked:
        # First migration only wraps an exact match. Never infer the end of custom prose.
        start = START if release == VERSION else LEGACY_START
        new = prefix + start + "\n" + body + END + "\n"
        bucket, reason, action, status = "CONFIRM", "首次无标记，已知模板，仅加标", "migrate", STATUS_UNMARKED
    elif tag and tag != release:
        return review("协议标记与正文版本不符")
    elif body == target and tag == VERSION:
        if lines[2] == CONSTITUTION:
            return Row(directory, name, "AUTO", "已一致，无需写入", status=STATUS_LATEST)
        return review(f"正文已最新，版本标仍为旧版，待人工更新为 {VERSION}")
    else:
        new = prefix + START + "\n" + target + END + suffix
        reason = "已知旧模板，可同步" if lines[2] == CONSTITUTION else "已知旧模板，可同步（同步后需人工更新版本标）"
        bucket, action, status = "AUTO", "sync", STATUS_OLD_MARKED
    return Row(directory, name, bucket, reason, action, raw, new.replace("\n", nl).encode(), status=status)


def scan(root):
    if root.is_symlink() or not root.is_dir():
        raise ValueError("invalid root")
    local, target = registry(), template()
    ids = {}
    for directory in sorted(root.iterdir()):
        if directory.is_symlink():
            ids[directory] = None
        elif directory.is_dir():
            config = directory / "bot.json"
            try:
                if config.is_symlink() or not config.is_file():
                    raise ValueError
                key = json.loads(config.read_bytes())["id"]
                ids[directory] = key if isinstance(key, str) and key else None
            except (OSError, ValueError, TypeError, KeyError):
                ids[directory] = None
    counts = Counter(ids.values())
    for d, key in ids.items():
        soul = d / "SOUL.md"
        if not key or counts[key] > 1:
            yield Row(d, "—", "SKIP", "目录、配置或 ID 异常", status=STATUS_SKIP)
        elif key not in local:
            yield Row(d, "—", "SKIP", "未在本机注册，孤儿目录", status=STATUS_SKIP)
        elif not soul.is_symlink() and soul.is_file() and soul.stat().st_nlink == 1:
            try:
                yield classify(d, local[key], soul.read_bytes(), target)
            except (OSError, UnicodeError):
                yield Row(d, local[key], "SKIP", "无法读取 UTF-8 SOUL", status=STATUS_SKIP)
        else:
            yield Row(d, local[key], "SKIP", "SOUL 缺失或链接", status=STATUS_SKIP)


def _cell(value):
    return " ".join(value.split()).replace("|", r"\|")


def summary(rows):
    latest = sum(1 for r in rows if r.status == STATUS_LATEST)
    old_marked = sum(1 for r in rows if r.status == STATUS_OLD_MARKED)
    unmarked = sum(1 for r in rows if r.status == STATUS_UNMARKED)
    skipped = sum(1 for r in rows if r.status == STATUS_SKIP)
    total_aipd = latest + old_marked + unmarked
    parts = [
        f"{count} 个{label}"
        for count, label in (
            (latest, "已最新"),
            (old_marked, "旧标记版"),
            (unmarked, "无标记版"),
            (skipped, "建议跳过"),
        )
        if count
    ]
    if total_aipd and latest == total_aipd:
        overall = "全最新"
    elif latest + old_marked == 0:
        overall = "全部未接入标记版"
    else:
        overall = "改了一半"
    detail = "，".join(parts) if parts else "未发现本机 Bot"
    return f"总状态：{overall}（{detail}）"


def table(rows, verbose=False, show_prompt=True):
    print(summary(rows))
    print()
    print("| Bot | 目录 | 当前状态 | 建议处理 |")
    print("|---|---|---|---|")
    for r in rows:
        fields = [r.name, r.directory.name, r.status, SUGGESTIONS[r.status]]
        print("| " + " | ".join(_cell(f) for f in fields) + " |")
    if verbose:
        print()
        print("诊断明细：")
        print()
        print("| 分桶 | 勾选（目录） | Bot | 依据 |")
        print("|---|---|---|---|")
        for bucket in ("AUTO", "CONFIRM", "SKIP"):
            for r in rows:
                if r.bucket != bucket:
                    continue
                box = "[ ] " if r.action else ""
                fields = [bucket, box + r.directory.name, r.name, r.reason]
                print("| " + " | ".join(_cell(f) for f in fields) + " |")
    if show_prompt:
        print()
        print(CONFIRM_PROMPT)


def write(row):
    path = row.directory / "SOUL.md"
    if row.directory.is_symlink() or path.is_symlink() or path.read_bytes() != row.before:
        raise ValueError("file changed")
    mode = stat.S_IMODE(path.stat().st_mode)
    with tempfile.NamedTemporaryFile(dir=row.directory, prefix=".SOUL.", suffix=".bak",
                                     delete=False) as backup:
        backup.write(row.before)
        backup.flush()
        os.fsync(backup.fileno())
    print("备份", backup.name)
    if Path(backup.name).read_bytes() != row.before:
        raise ValueError("backup mismatch")
    with tempfile.NamedTemporaryFile(dir=row.directory, delete=False) as tmp:
        staged = Path(tmp.name)
        try:
            tmp.write(row.after)
            tmp.flush()
            os.fsync(tmp.fileno())
            staged.chmod(mode)
            if (staged.read_bytes() != row.after or row.directory.is_symlink() or path.is_symlink() or
                    path.stat().st_nlink != 1 or path.read_bytes() != row.before):
                raise ValueError("file changed")
            os.replace(staged, path)
        finally:
            staged.unlink(missing_ok=True)
    if path.read_bytes() != row.after:
        raise ValueError("verification failed")
    print("已校验", row.directory.name)


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--scan", action="store_true", help="默认只读")
    modes.add_argument("--apply", action="store_true", help="按目录名逐一选择")
    parser.add_argument("--bot", action="append", default=[], help="精确目录名，可重复")
    parser.add_argument("--migrate", action="store_true", help="只为已确认的无标记模板加标")
    parser.add_argument("--verbose", action="store_true", help="显示分桶、diff 行号与诊断明细（不回显私有正文）")
    args = parser.parse_args()
    if not args.apply and (args.bot or args.migrate):
        parser.error("选择或迁移需 --apply")
    root = Path.home() / ".orca/bots"
    rows = list(scan(root))
    table(rows, verbose=args.verbose, show_prompt=not args.apply)
    if not args.apply:
        return
    action = "migrate" if args.migrate else "sync"
    eligible = {r.directory.name: r for r in rows if r.action == action}
    if not args.bot:
        if not sys.stdin.isatty():
            parser.error("非交互模式必须指定 --bot")
        args.bot = [key for key in eligible if input(f"[ ] {key} ({action}) [y/N] ").lower() == "y"]
    if set(args.bot) - eligible.keys():
        parser.error("含不可选、未知或模式不匹配的目录，未写入")
    for key in dict.fromkeys(args.bot):
        row = eligible[key]
        if row not in scan(root):
            raise ValueError("scan changed")
        write(row)


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError):
        sys.exit("注册表、模板或文件校验失败，已停止。检查已列出的备份与当前文件。")

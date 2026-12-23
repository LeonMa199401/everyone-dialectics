#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""《（人民要斗争）人人都能懂的唯物辩证法》每日一篇 · 发布脚本

用法:
    python _tools/publish_daily.py --file "B-一个模型/卷一-钱袋/1-02-xxx.md"
    python _tools/publish_daily.py --file ... --dry-run   # 只检查、不改文件
    python _tools/publish_daily.py --file ... --no-push   # 改文件 + 本地 commit，不 push

做四件事（幂等）:
    1) 卷 README：把该篇那行「待写」改成 [标题](文件名) + 已上线 日期
    2) 01-总索引.md：卷表「已上线」计数 +1、已上线篇目表加一行
    3) README.md「最近更新」表：最上面加一行
    4) CHANGELOG.md「每日连载」加一行
然后 git add / commit / push 到 GitHub 与 Gitee（token 从 .gitee_token 读，不落盘、不打印）。
输出一行 JSON 供自动化读取。
"""
import argparse
import json
import re
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BJ = timezone(timedelta(hours=8))
GITEE_URL_BASE = "https://gitee.com/leonma19940126/everyone-dialectics.git"
TOKEN_FILE = Path(r"D:/WorkBuddy/网络互喷/_开源/.gitee_token")
GITEE_USER = "leonma19940126"


def cjk(s):
    return len(re.findall(r"[\u4e00-\u9fff]", s))


def parse_md(path):
    text = path.read_text(encoding="utf-8").replace("\r\n", "\n")
    fm = {}
    body = text
    if text.startswith("---"):
        parts = text.split("---", 2)
        if len(parts) == 3:
            for line in parts[1].strip().splitlines():
                if ":" in line:
                    k, v = line.split(":", 1)
                    fm[k.strip()] = v.strip()
            body = parts[2]
    title = ""
    for line in body.splitlines():
        if line.startswith("# "):
            title = line[2:].strip()
            break
    return fm, title, body


def run(cmd, cwd=None, timeout=300):
    p = subprocess.run(cmd, cwd=cwd or str(ROOT), capture_output=True, text=True,
                       encoding="utf-8", errors="replace", timeout=timeout)
    return p.returncode, (p.stdout or "") + (p.stderr or "")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--file", required=True, help="相对仓库根的 md 路径，如 B-一个模型/卷一-钱袋/1-02-xxx.md")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--no-push", action="store_true")
    args = ap.parse_args()

    out = {"ok": False, "file": args.file, "changes": [], "committed": None,
           "github": None, "gitee": None, "error": None}

    file_rel = args.file.replace("\\", "/")
    md = ROOT / file_rel
    if not md.exists():
        out["error"] = "file not found: " + str(md)
        print(json.dumps(out, ensure_ascii=False)); return

    fm, title, body = parse_md(md)
    no = fm.get("篇号", "").strip()
    vol = fm.get("卷", "").strip()
    if not no or not vol:
        out["error"] = "frontmatter 缺 篇号 或 卷"
        print(json.dumps(out, ensure_ascii=False)); return

    date = datetime.now(BJ).strftime("%Y-%m-%d")
    vol_dir = md.parent
    vol_readme = vol_dir / "README.md"
    fname = md.name
    link_rel = file_rel  # 相对仓库根

    # 中文字符数（正文，不含「## 深读」及之后）
    hanzi = cjk(body.split("## 深读")[0])
    out["hanzi"] = hanzi
    out["no"] = no
    out["title"] = title
    out["vol"] = vol

    # ---- 1) 卷 README ----
    if vol_readme.exists():
        t = vol_readme.read_text(encoding="utf-8")
        pat = re.compile(r"^\| " + re.escape(no) + r" \| (.+?) \| (.+?) \|\s*$", re.M)
        m = pat.search(t)
        if m:
            if f"({fname})" in m.group(1):
                out["changes"].append("卷README: 已是最新")
            else:
                new_line = f"| {no} | [{title}]({fname}) | 已上线 {date} |"
                t2 = t[:m.start()] + new_line + t[m.end():]
                if not args.dry_run:
                    vol_readme.write_text(t2, encoding="utf-8", newline="\n")
                out["changes"].append("卷README: 更新 " + no)
        else:
            out["changes"].append("卷README: 未找到该篇行（跳过）")
    else:
        out["changes"].append("卷README 不存在（跳过）")

    # ---- 2) 01-总索引.md ----
    idx = ROOT / "01-总索引.md"
    if idx.exists():
        t = idx.read_text(encoding="utf-8")
        changed = False
        # 2a 卷表：| [卷一](...) | 钱袋 | 11 | 1（1-01） |
        rows = list(re.finditer(r"^\| \[(.+?)\]\((B-一个模型/[^)]+)\) \| (.+?) \| (\d+) \| (.+?) \|\s*$", t, re.M))
        for m in rows:
            if m.group(2) == f"B-一个模型/{vol_dir.name}/README.md":
                cell = m.group(5).strip()
                nums = re.findall(r"\d+-\d+", cell)
                if no not in nums:
                    nums.append(no)
                new_cell = f"{len(nums)}（{'、'.join(nums)}）" if nums else "1（%s）" % no
                new_row = f"| [{m.group(1)}]({m.group(2)}) | {m.group(3)} | {m.group(4)} | {new_cell} |"
                t = t[:m.start()] + new_row + t[m.end():]
                changed = True
                break
        # 2b 已上线篇目表：在表头之后 append（找 '| 篇号 | 标题 | 卷 |' 的表）
        m2 = re.search(r"^\| 篇号 \| 标题 \| 卷 \|\n\|---\|---\|---\|\n", t, re.M)
        if m2:
            pos = m2.end()
            # 找该表最后一行
            end = pos
            for line in t[pos:].splitlines(keepends=True):
                if line.startswith("| "):
                    end += len(line)
                else:
                    break
            block = t[pos:end]
            if f"[{title}](" not in block and f"]({link_rel})" not in block:
                t = t[:end] + f"| {no} | [{title}]({link_rel}) | {vol} |\n" + t[end:]
                changed = True
        if changed:
            if not args.dry_run:
                idx.write_text(t, encoding="utf-8", newline="\n")
            out["changes"].append("01-总索引: +" + no)
        else:
            out["changes"].append("01-总索引: 已是该篇在列")

    # ---- 3) README.md 最近更新 ----
    rd = ROOT / "README.md"
    if rd.exists():
        t = rd.read_text(encoding="utf-8")
        m = re.search(r"^## 最近更新\n\n\| 日期 \| 篇目 \| 卷 \|\n\|---\|---\|---\|\n", t, re.M)
        if m:
            pos = m.end()
            end = pos
            for line in t[pos:].splitlines(keepends=True):
                if line.startswith("| "):
                    end += len(line)
                else:
                    break
            block = t[pos:end]
            if f"]({link_rel})" in block:
                out["changes"].append("README 最近更新: 已含本篇")
            else:
                newrow = f"| {date} | [{no} {title}]({link_rel}) | {vol} |\n"
                t = t[:pos] + newrow + t[pos:]
                # 限 7 行
                lines = t[pos:].splitlines(keepends=True)
                rows = [i for i, l in enumerate(lines) if l.startswith("| ")]
                if len(rows) > 7:
                    cut = rows[7]
                    t = t[:pos] + "".join(lines[:cut]) + "".join(lines[cut:])
                if not args.dry_run:
                    rd.write_text(t, encoding="utf-8", newline="\n")
                out["changes"].append("README 最近更新: +" + no)
        else:
            out["changes"].append("README 最近更新: 未找到表头（跳过）")

    # ---- 4) CHANGELOG.md 每日连载 ----
    cl = ROOT / "CHANGELOG.md"
    if cl.exists():
        t = cl.read_text(encoding="utf-8")
        entry = f"- {date} · {no} · 《{title}》上线\n"
        if f"{no} · 《{title}》" in t:
            out["changes"].append("CHANGELOG: 已含本篇")
        else:
            if "## 每日连载" in t:
                i = t.index("## 每日连载")
                j = t.find("\n## ", i + 5)
                j = len(t) if j < 0 else j
                section = t[i:j].rstrip("\n") + "\n" + entry
                t = t[:i] + section + "\n" + t[j:]
            else:
                hdr = "# 更新日志\n\n"
                if t.startswith(hdr):
                    t = hdr + "## 每日连载\n\n" + entry + "\n" + t[len(hdr):]
                else:
                    t = "## 每日连载\n\n" + entry + "\n" + t
            if not args.dry_run:
                cl.write_text(t, encoding="utf-8", newline="\n")
            out["changes"].append("CHANGELOG: +" + no)

    if args.dry_run:
        out["ok"] = True
        print(json.dumps(out, ensure_ascii=False)); return

    # ---- 5) git commit + push ----
    rc, msg = run(["git", "add", "-A"])
    rc2, st = run(["git", "status", "--porcelain"])
    if not st.strip():
        out["committed"] = "nothing-to-commit"
    else:
        rc, msg = run(["git", "commit", "-m", f"正文: {no} {title}"])
        if rc != 0:
            out["error"] = "commit failed: " + msg.strip()[:300]
            print(json.dumps(out, ensure_ascii=False)); return
        rc3, sha = run(["git", "rev-parse", "--short", "HEAD"])
        out["committed"] = sha.strip()

    if args.no_push:
        out["ok"] = True
        print(json.dumps(out, ensure_ascii=False)); return

    # push GitHub（本机到 github 的 git 时通时断：重试 3 次）
    import time
    rc, msg = 1, ""
    for i in range(3):
        rc, msg = run(["git", "push", "origin", "main"], timeout=180)
        if rc == 0:
            break
        time.sleep(4)
    out["github"] = "pushed" if rc == 0 else ("failed: " + msg.strip()[:200])
    # push Gitee（重试 2 次）
    try:
        tok = TOKEN_FILE.read_text(encoding="utf-8").strip()
        url = f"https://{GITEE_USER}:{tok}@gitee.com/leonma19940126/everyone-dialectics.git"
        rc, msg = 1, ""
        for i in range(2):
            rc, msg = run(["git", "push", url, "main:main"], timeout=180)
            if rc == 0:
                break
            time.sleep(3)
        gmsg = msg.replace(tok, "***") if tok else msg
        out["gitee"] = "pushed" if rc == 0 else ("failed: " + gmsg.strip()[:200])
    except Exception as e:
        out["gitee"] = "failed: " + str(e)[:200]

    out["ok"] = (str(out["github"]) == "pushed" or out["github"] == "pushed") and out["gitee"] == "pushed"
    print(json.dumps(out, ensure_ascii=False))


if __name__ == "__main__":
    main()

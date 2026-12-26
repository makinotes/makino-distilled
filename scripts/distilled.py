#!/usr/bin/env python3
"""Distilled terminal client (makino-distilled v5).

Usage:
  distilled.py [--auto] [today]          today's headlines (brief, insights, tracked entities)
  distilled.py [--auto] today full       the same with full text and sources (default with --auto)
  distilled.py [--auto] all              full entity digest, saved to a file
  distilled.py [--auto] <entity>         one entity, e.g. claude, "Claude Code", 千问
  distilled.py [--auto] issue [date]     one of the last 7 issues (YYYY-MM-DD or MM-DD)
  distilled.py [--auto] ebb              topics whose discussion has faded
  distilled.py [--auto] top [topic]      top articles per learning topic
  distilled.py [--auto] learn [topic]    learning packs
  distilled.py [--auto] faq <question>   search the practitioner FAQ (questions only)
  distilled.py [--auto] faq --id A,B,C   up to 3 full FAQ answers
  distilled.py [--auto] year [part]      the 2026 review: themes, h1, h2, reads, reviews

Exit codes: 0 ok, 1 not found or bad usage, 2 data unavailable, 3 paused by the site,
4 this skill is too old for the site.
"""
import json
import math
import os
import re
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

BASE = os.environ.get("DISTILLED_BASE", "https://ai.makinote.cn").rstrip("/")
REMOTE_SKILL = "https://raw.githubusercontent.com/makinotes/makino-distilled/main/SKILL.md"
SKILL_DIR = Path(__file__).resolve().parent.parent
OUT = Path(os.environ.get("DISTILLED_DIR") or Path.home() / "distilled")
CACHE = OUT / ".cache"
BJ = timezone(timedelta(hours=8))
MANIFEST_TTL = 600          # the site switch is read at most every 10 minutes
DAILY_TTL = 12 * 3600       # daily files: same edition and younger than this
DEADLINE = time.monotonic() + 45
FAQ_CANDIDATES = 8
COMMANDS = {"today", "all", "issue", "ebb", "top", "learn", "faq", "year"}
COMMAND_ALIASES = {"2026": "year", "年度": "year", "回顾": "year", "年度回顾": "year", "今天": "today", "今日": "today"}
YEAR_PARTS = {"themes": "年度主题", "h1": "1–6 月大事", "h2": "7–12 月大事", "reads": "年度好文",
              "reviews": "别人怎么盘点 2026（持续更新）"}
YEAR_ALIASES = {"主题": "themes", "events": "themes", "大事": "themes", "上半年": "h1", "下半年": "h2",
                "好文": "reads", "盘点": "reviews"}
TAG = "skill"


class Stop(Exception):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


def version_of(text):
    m = re.search(r'^version:\s*"?([0-9.]+)', text or "", re.M)
    return m.group(1) if m else ""


def newer(a, b):
    pa, pb = ([int(x) for x in v.split(".") if x.isdigit()] for v in (a, b))
    return pa + [0] * (3 - len(pa)) > pb + [0] * (3 - len(pb))


VERSION = version_of((SKILL_DIR / "SKILL.md").read_text(encoding="utf-8")) if (SKILL_DIR / "SKILL.md").exists() else "0"


def curl(url, dest, max_time):
    """Download with curl (its certificates work where Python's sometimes do not)."""
    if not url.startswith("file://"):
        url += ("&" if "?" in url else "?") + "c=" + TAG
    for attempt in range(2):
        left = DEADLINE - time.monotonic()
        if left < 3:
            return False
        args = ["curl", "-fsS", "--connect-timeout", "6", "--max-time", str(int(min(max_time, left))), url, "-o", str(dest)]
        try:
            if subprocess.run(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0:
                return True
        except FileNotFoundError:
            raise Stop(2, "curl is not installed.")
        if attempt == 0:
            time.sleep(1)
    return False


def valid(path, body):
    if not body.strip():
        return False
    if path.endswith(".json"):
        try:
            json.loads(body)
        except ValueError:
            return False
        return True
    return not body.lstrip().startswith("<")


def fetch(path, ttl=None, edition=None):
    """Text of a site file. ttl=None means the path never changes (hashed address)."""
    local = CACHE / path.lstrip("/")
    meta_file = local.with_name(local.name + ".meta")
    meta = {}
    if local.exists() and meta_file.exists():
        try:
            meta = json.loads(meta_file.read_text(encoding="utf-8"))
        except ValueError:
            meta = {}
    age = time.time() - meta.get("fetched", 0)
    if local.exists() and meta and (ttl is None or (age < ttl and (edition is None or meta.get("edition") == edition))):
        return local.read_text(encoding="utf-8"), ""
    local.parent.mkdir(parents=True, exist_ok=True)
    fd, temp = tempfile.mkstemp(dir=local.parent, prefix=".part-")
    os.close(fd)
    try:
        if curl(BASE + path, temp, 20):
            body = Path(temp).read_text(encoding="utf-8", errors="replace")
            if valid(path, body):
                os.replace(temp, local)
                meta_file.write_text(json.dumps({"fetched": time.time(), "edition": edition}), encoding="utf-8")
                return body, ""
    finally:
        if os.path.exists(temp):
            os.remove(temp)
    if local.exists():
        when = datetime.fromtimestamp(meta.get("fetched", local.stat().st_mtime), BJ).strftime("%m-%d %H:%M")
        return local.read_text(encoding="utf-8"), f"（连不上 ai.makinote.cn，下面是 {when} 缓存的版本）"
    raise Stop(2, "Data unavailable. Check that you can reach https://ai.makinote.cn, then retry in a few minutes.")


def manifest():
    body, note = fetch("/skill/manifest.json", MANIFEST_TTL)
    data = json.loads(body)
    if data.get("status") == "off":
        raise Stop(3, "Distilled 暂停对 skill 提供数据" + ("：" + data["message"] if data.get("message") else "。") + " 网页版：https://ai.makinote.cn")
    if newer(data.get("min_client", "0"), VERSION):
        raise Stop(4, f"这个 skill 版本太旧（v{VERSION}，网站要求至少 v{data['min_client']}）。升级：git -C \"{SKILL_DIR}\" pull")
    data["_note"] = note
    return data


def need(data, module):
    if not data.get("modules", {}).get(module):
        raise Stop(3, f"Distilled 的这一部分（{module}）暂时没有提供，网页版：https://ai.makinote.cn")


def daily(data, path):
    return fetch(path, DAILY_TTL, data.get("edition"))


def update_notice():
    """Once a day at most: is there a newer skill on GitHub? Silent on any failure."""
    stamp = CACHE / "update-check.json"
    try:
        known = json.loads(stamp.read_text(encoding="utf-8"))
        if time.time() - known.get("checked", 0) < 86400:
            remote = known.get("remote", "")
        else:
            raise ValueError
    except (OSError, ValueError):
        remote = ""
        stamp.parent.mkdir(parents=True, exist_ok=True)
        fd, temp = tempfile.mkstemp(dir=stamp.parent, prefix=".part-")
        os.close(fd)
        try:
            ok = subprocess.run(["curl", "-fsS", "--max-time", "4", REMOTE_SKILL, "-o", temp],
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0
            if ok:
                remote = version_of(Path(temp).read_text(encoding="utf-8", errors="replace"))
        except OSError:
            pass
        finally:
            if os.path.exists(temp):
                os.remove(temp)
        try:
            stamp.write_text(json.dumps({"checked": time.time(), "remote": remote}), encoding="utf-8")
        except OSError:
            pass
    if remote and newer(remote, VERSION):
        return f"[UPDATE] Distilled v{remote} available (you have v{VERSION}). Run: git -C \"{SKILL_DIR}\" pull\n"
    return ""


def key(text):
    return re.sub(r"[\s\-_.·]+", "", str(text or "")).lower()


def pick(items, query, fields):
    """Exact match on any field first, then a unique partial match."""
    q = key(query)
    exact = [i for i in items if q and q in (key(i.get(f)) for f in fields)]
    if exact:
        return exact
    return [i for i in items if q and any(q in key(i.get(f)) for f in fields)]


def save(name, body):
    OUT.mkdir(parents=True, exist_ok=True)
    target = OUT / name
    target.write_text(body, encoding="utf-8")
    return target


def headlines(body):
    """Only the leads: one line per brief paragraph and insight, plus the entity names."""
    out, section = [], ""
    for i, row in enumerate(body.splitlines()):
        if i < 3:
            out.append(row)
        elif row.startswith("━━━"):
            out += ["", row]
            section = row
        elif row.startswith("◇ ") or ("实体" in section and row.strip()):
            out.append(row)
    return "\n".join(out).strip() + "\n"


def cmd_today(data, args):
    need(data, "today")
    body, note = daily(data, data["paths"]["today"])
    target = save(f"distilled-{data.get('edition') or 'latest'}.md", body)
    full = TAG == "skill-auto" or args[:1] in (["full"], ["全文"])
    shown = body if full else headlines(body) + "\n正文和出处：/makino-distilled today full，或打开下面保存的文件。\n"
    hints = ("单个实体：/makino-distilled claude    学习包：/makino-distilled learn    FAQ：/makino-distilled faq <你的问题>\n"
             "更多：issue（最近 7 期）· top（好文榜）· ebb（退潮榜）· year（2026 回顾）· all（全部实体摘要）")
    return (note + "\n" if note else "") + f"{shown}\nSaved to {target}\n{hints}\n"


def cmd_all(data, args):
    need(data, "entity")
    body, note = daily(data, "/distilled-latest.md")
    if not body.startswith("DISTILLED"):
        raise Stop(2, "Data unavailable (unexpected content). Retry in a few minutes.")
    target = save(f"distilled-{data.get('edition') or 'latest'}-full.md", body)
    return (note + "\n" if note else "") + f"Saved to {target}\n"


def cmd_entity(data, args):
    need(data, "entity")
    query = " ".join(args)
    index = json.loads(daily(data, data["paths"]["entities"])[0])["entities"]
    label = lambda e: f"{e['display']} ({e['id']})"
    hits = pick(index, query, ["id", "display"])
    if len(hits) > 1:
        raise Stop(1, f"'{query}' matches several entities: {', '.join(map(label, hits))}. Be more specific.")
    if not hits:
        raise Stop(1, f"Entity '{query}' not found (or has no digest this month).\nAvailable: {', '.join(map(label, index))}")
    entity = hits[0]
    body, note = daily(data, f"/skill/v1/entities/{entity['id']}.md")
    target = save(f"distilled-{data.get('edition') or 'latest'}-{entity['id']}.md", body)
    return (note + "\n" if note else "") + body + f"\nSaved to {target}\n"


def cmd_issue(data, args):
    need(data, "issue")
    dates = json.loads(daily(data, data["paths"]["issues"])[0])["dates"]
    if not dates:
        raise Stop(2, "No recent issues available.")
    want = args[0] if args else dates[0]
    found = [d for d in dates if d == want or d[5:] == want]
    if not found:
        raise Stop(1, f"只提供最近 {len(dates)} 期：{', '.join(dates)}。更早的请看 https://ai.makinote.cn/issues/")
    body, note = daily(data, f"/skill/v1/issues/{found[0]}.md")
    return (note + "\n" if note else "") + body


def cmd_ebb(data, args):
    need(data, "ebb")
    body, note = daily(data, data["paths"]["ebb"])
    return (note + "\n" if note else "") + body


def cmd_top(data, args):
    need(data, "top")
    index = json.loads(daily(data, data["paths"]["top"])[0])
    topics = index["topics"]
    if not args:
        rows = [f"  {t['id']:<14} {t['label']}" for t in topics]
        return f"好文榜主题（截至 {index.get('as_of')}），用 /makino-distilled top <主题> 看前 {index.get('limit', 10)} 篇：\n" + "\n".join(rows) + "\n"
    hits = pick(topics, " ".join(args), ["id", "label"])
    if len(hits) != 1:
        raise Stop(1, "Topic not found or ambiguous. Available: " + ", ".join(f"{t['label']} ({t['id']})" for t in topics))
    body, note = daily(data, f"/skill/v1/top/{hits[0]['id']}.md")
    return (note + "\n" if note else "") + body


def cmd_learn(data, args):
    need(data, "learn")
    topics = json.loads(daily(data, data["paths"]["learn"])[0])["topics"]
    if not args:
        rows = [f"  {t['id']:<12} {t['title']}（{t['coverage']}）\n               {t['description']}" for t in topics]
        return "Distilled 学习包，用 /makino-distilled learn <主题> 打开：\n" + "\n".join(rows) + "\n"
    hits = pick(topics, " ".join(args), ["id", "label", "title"])
    if len(hits) != 1:
        raise Stop(1, "Learning pack not found or ambiguous. Available: " + ", ".join(f"{t['label']} ({t['id']})" for t in topics))
    path = data["paths"].get("packs", {}).get(hits[0]["id"]) or hits[0]["path"]
    body, note = fetch(path)
    return (note + "\n" if note else "") + body


def grams(text):
    text = str(text or "").lower()
    words = {w for w in re.findall(r"[a-z0-9][a-z0-9+#.]*", text) if len(w) > 1}
    cjk = set()
    for run in re.findall(r"[一-鿿]+", text):
        cjk.update(run[i:i + 2] for i in range(len(run) - 1))
        if len(run) == 1:
            cjk.add(run)
    return words, cjk


def cmd_faq(data, args):
    need(data, "faq")
    index = json.loads(daily(data, data["paths"]["faq"])[0])
    items, limit = index["items"], int(index.get("limit", 3))
    if args[:1] == ["--id"]:
        ids = [i.strip() for i in " ".join(args[1:]).replace("，", ",").split(",") if i.strip()]
        if not ids or len(ids) > limit:
            raise Stop(1, f"Give 1 to {limit} FAQ ids, e.g. faq --id CODE-01,CODE-05")
        known = {i["id"] for i in items}
        bad = [i for i in ids if i not in known]
        if bad:
            raise Stop(1, "Unknown FAQ id: " + ", ".join(bad))
        parts = [daily(data, f"/skill/v1/faq/{i}.md")[0] for i in ids]
        return "\n---\n\n".join(parts)
    query = " ".join(args).strip()
    if not query:
        raise Stop(1, "Usage: faq <你的问题>, then faq --id <最多 3 个 id>")
    qw, qc = grams(query)
    if not qw and not qc:
        raise Stop(1, "The question is too short to search.")
    # Weight each word or character pair by how rare it is across the FAQ, so
    # 「怎么」「如何」 count for little and 「token」「飞书」 for a lot.
    docs = []
    for item in items:
        dw, dc = grams(" ".join([item["question"], *item.get("also_asked", []), item.get("category", "")]))
        docs.append((item, dw | dc))
    df = {}
    for _, grams_ in docs:
        for g in grams_:
            df[g] = df.get(g, 0) + 1
    idf = lambda g: math.log((len(docs) + 1) / (df.get(g, 0) + 1)) * (2 if g in qw else 1)
    query_grams = qw | qc
    total = sum(idf(g) for g in query_grams) or 1
    scored = []
    for item, grams_ in docs:
        score = sum(idf(g) for g in query_grams & grams_) / total
        if score > 0.15:
            scored.append((score, item))
    scored.sort(key=lambda s: -s[0])
    if not scored:
        return "FAQ 里没有找到相关的问题。\n"
    rows = [f"  {i['id']:<10} {i['question']}  [{i['category']}]" for _, i in scored[:FAQ_CANDIDATES]]
    return (f"FAQ 候选（按字面相关度排）。挑真正相关的最多 {limit} 条，用 faq --id <id,id> 取全文：\n"
            + "\n".join(rows) + "\n")


def year_section(body, part):
    """Cut the events file into the themes, January–June or July–December, each short enough to show."""
    rows = body.splitlines()
    try:
        themes, months = rows.index("━━━ 年度主题 ━━━"), rows.index("━━━ 每月大事 ━━━")
    except ValueError:
        return body
    head = rows[:themes]
    if part == "themes":
        picked = rows[themes:months] + ["每月大事：/makino-distilled year h1（1–6 月）、year h2（7–12 月）"]
    else:
        keep, picked = False, []
        for row in rows[months + 1:]:
            m = re.match(r"◆ (\d\d) 月", row)
            if m:
                keep = (int(m.group(1)) <= 6) == (part == "h1")
            if keep:
                picked.append(row)
        picked = [f"━━━ 每月大事（{'1–6 月' if part == 'h1' else '7–12 月'}）━━━", ""] + picked
    return "\n".join(head + picked).strip() + "\n"


def cmd_year(data, args):
    need(data, "year")
    files = data["paths"].get("year", {}).get("2026", {})
    words = [a for a in args if a not in ("2026", "年")]
    part = YEAR_ALIASES.get(words[0], words[0].lower()) if words else ""
    available = [k for k in YEAR_PARTS if files.get("reviews" if k == "reviews" else "reads" if k == "reads" else "events")]
    if part not in available:
        rows = [f"  {k:<8} {YEAR_PARTS[k]}" for k in available]
        lead = f"没有「{words[0]}」这一部分。\n" if words else ""
        return (lead + "2026 年度回顾，用 /makino-distilled year <部分> 打开：\n" + "\n".join(rows)
                + "\n也可以写中文：主题、上半年、下半年、好文、盘点。\n网页版：https://ai.makinote.cn/year/2026/\n")
    if part == "reviews":
        body, note = daily(data, files["reviews"])
    elif part == "reads":
        body, note = fetch(files["reads"])
    else:
        body, note = fetch(files["events"])
        body = year_section(body, part)
    return (note + "\n" if note else "") + body


def main(argv):
    global TAG
    args = [a for a in argv if a != "--auto"]
    if len(args) != len(argv):
        TAG = "skill-auto"
    if args[:1] in (["-h"], ["--help"]):
        print(__doc__.strip())
        return 0
    command = args[0].lower() if args else "today"
    command = COMMAND_ALIASES.get(command, command)
    rest = args[1:]
    if command not in COMMANDS:
        command, rest = "entity", args
    try:
        data = manifest()
        notice = update_notice() if TAG == "skill" else ""
        handler = {"today": cmd_today, "all": cmd_all, "entity": cmd_entity, "issue": cmd_issue, "ebb": cmd_ebb,
                   "top": cmd_top, "learn": cmd_learn, "faq": cmd_faq, "year": cmd_year}[command]
        result = handler(data, rest)
        sys.stdout.write(notice + (data["_note"] + "\n" if data["_note"] and command != "today" else "") + result)
        return 0
    except Stop as stop:
        print(str(stop), file=sys.stderr)
        return stop.code
    except OSError as error:
        print(f"Cannot write to {OUT} ({error.strerror or error}). Set DISTILLED_DIR to a folder you can write to.", file=sys.stderr)
        return 1
    except (KeyError, ValueError, TypeError) as error:
        print(f"Data unavailable (unexpected format: {error}). Retry later or update the skill.", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

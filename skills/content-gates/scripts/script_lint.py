#!/usr/bin/env python3
"""C1 script check: deterministic pre-render lint of a video folder's script.

Usage: python3 script_lint.py <video-folder> [--titles FILE] [--plans-glob GLOB]
       python3 script_lint.py --selftest
Reads <folder>/beats.txt (else beats.json). Header keys in beats.txt (case-insensitive):
  # title: ...   # alt: yes|no   # asset: what | licence | author-or-url
  # ok-number: <N> <reason>      any header line with an http(s) URL = source text
beats.json: title, alt, sources[{url,note}], assets[{what,licence,by}], ok_numbers, voice, beats[{cap,say}].
Past titles (optional): --titles FILE, one title per line; --plans-glob GLOB, JSON lists of {"t": title, "file": path}
(relative "file" paths resolve against the plan file's directory; entries pointing inside this folder are skipped).
With neither, the title check only checks presence and length <= 60.
Checks: sources, assets, title, opening, alt. Writes <folder>/script-checks.json.
Exit codes: 0 pass, 1 fail, 2 usage error / no script file.
"""
import argparse
import difflib
import glob
import json
import os
import re
import sys
import tempfile
import unicodedata

LICENCE = re.compile(r"own|cc0|cc by(-sa)? [234]\.0|pd|public domain|ai|3d", re.I)
NUM = re.compile(r"\d+(?:,\d{3})*(?:\.\d+)?")
DEVANAGARI = str.maketrans("०१२३४५६७८९", "0123456789")


def numbers(text):
    return NUM.findall(text.translate(DEVANAGARI))


def value(tok):
    return float(tok.replace(",", ""))


def number_sourced(tok, source_vals):
    v = value(tok)
    dec = len(tok.split(".")[1]) if "." in tok else 0
    return any(s == v or round(s, dec) == v or abs(s - v) <= 0.01 * abs(v) for s in source_vals)


def norm(s):
    s = s.casefold().replace("#shorts", "")
    s = "".join(c for c in s if c.isalnum() or c.isspace() or unicodedata.category(c)[0] == "M")
    return " ".join(s.split())


def ratio(a, b):
    return difflib.SequenceMatcher(None, norm(a), norm(b)).ratio()


def load_txt(path):
    d = {"file": "beats.txt", "title": None, "alt": None, "sources": [], "assets": [],
         "ok": [], "display": [], "voices": [], "header": ""}
    for raw in open(path, encoding="utf-8").read().splitlines():
        line = raw.strip()
        if line.startswith("#"):
            h = line.lstrip("#").strip()
            d["header"] += h + "\n"
            m = re.match(r"(title|alt|asset|ok-number)\s*:\s*(.*)", h, re.I)
            key, val = (m.group(1).lower(), m.group(2).strip()) if m else (None, "")
            if key == "title":
                d["title"] = val
            elif key == "alt":
                d["alt"] = val.lower().startswith(("y", "t"))
            elif key == "asset":
                parts = [p.strip() for p in val.split("|")] + ["", ""]
                d["assets"].append(parts[:3])
            elif key == "ok-number":
                d["ok"].append(val)
            elif re.search(r"https?://", h):
                d["sources"].append(h)
        elif line.startswith("@"):
            d["voices"].append(line[1:].strip())
        elif line:
            d["display"].append(line.split("|")[0].replace("*", "").strip())
    return d


def src_fields(o):
    if isinstance(o, dict):
        for k, v in o.items():
            if k == "src" and isinstance(v, str):
                yield v
            else:
                yield from src_fields(v)
    elif isinstance(o, list):
        for v in o:
            yield from src_fields(v)


def load_json(path):
    j = json.load(open(path, encoding="utf-8"))
    display = []
    for b in j.get("beats", []):
        for k in ("cap", "say"):
            if isinstance(b.get(k), str) and b[k].strip():
                display.append(b[k].replace("*", "").strip())
    sources = [f"{s.get('url', '')} {s.get('note', '')}" for s in j.get("sources", [])]
    return {"file": "beats.json", "title": j.get("title"),
            "alt": bool(j["alt"]) if "alt" in j else None,
            "sources": sources + list(src_fields(j)),
            "assets": [[a.get("what", ""), a.get("licence", ""), a.get("by", "")] if isinstance(a, dict)
                       else [str(a), "", ""] for a in j.get("assets", [])],
            "ok": [str(n) for n in j.get("ok_numbers", [])],
            "display": display, "voices": [j["voice"]] if j.get("voice") else [],
            "header": str(j.get("header", ""))}


def check_sources(d):
    nums = [n for line in d["display"] for n in numbers(line)]
    src = "\n".join(d["sources"])
    if nums and not re.search(r"https?://", src):
        return "no source line with a URL but script has numbers: " + ", ".join(sorted(set(nums)))
    exempt = {value(n) for o in d["ok"] for n in numbers(o)[:1]}
    vals = [value(n) for n in numbers(src)]
    bad = sorted({n for n in nums if value(n) not in exempt and not number_sourced(n, vals)})
    return ("unsourced numbers: " + ", ".join(bad)) if bad else ""


def check_assets(d):
    bad = []
    for what, lic, by in d["assets"]:
        if not LICENCE.fullmatch(lic.strip()) or (lic.lower().startswith("cc") and not by):
            bad.append(f"{what} | {lic} | {by}")
    if not d["assets"]:
        return "no '# asset:' lines"
    return ("bad asset lines: " + "; ".join(bad)) if bad else ""


def past_titles(folder, titles_file, plans_glob):
    """Yield past titles, skipping plan entries whose file lies inside this video's folder."""
    if titles_file:
        for line in open(titles_file, encoding="utf-8").read().splitlines():
            if line.strip():
                yield line.strip()
    for p in sorted(glob.glob(plans_glob)) if plans_glob else []:
        try:
            plan = json.load(open(p, encoding="utf-8"))
        except (OSError, ValueError):
            continue
        for e in plan if isinstance(plan, list) else []:
            if not isinstance(e, dict) or not isinstance(e.get("t"), str):
                continue
            f = e.get("file")
            if f:
                f = f if os.path.isabs(f) else os.path.join(os.path.dirname(os.path.abspath(p)), f)
                if os.path.abspath(f).startswith(folder + os.sep):
                    continue
            yield e["t"]


def check_title(d, folder, titles_file=None, plans_glob=None):
    title = d["title"]
    if not title:
        return "title missing"
    if len(title) > 60:
        return f"title is {len(title)} chars (max 60)"
    best, best_t = 0.0, ""
    for t in past_titles(folder, titles_file, plans_glob):
        r = ratio(title, t)
        if r > best:
            best, best_t = r, t
    if best >= 0.8:
        return f"too close to past title {best_t!r} (ratio {best:.2f})"
    return ""


def check_opening(d, folder):
    if not d["display"]:
        return "script has no display lines"
    mine = d["display"][0]
    parent = os.path.dirname(folder)
    sibs = []
    for name in os.listdir(parent):
        s = os.path.join(parent, name)
        if s != folder and os.path.isdir(s):
            for f in ("beats.txt", "beats.json"):
                if os.path.exists(os.path.join(s, f)):
                    sibs.append((os.path.getmtime(os.path.join(s, f)), s, f))
                    break
    for _, s, f in sorted(sibs, reverse=True)[:5]:
        try:  # an unreadable sibling is skipped, not fatal
            other = (load_txt if f.endswith(".txt") else load_json)(os.path.join(s, f))["display"]
        except (OSError, ValueError, AttributeError, TypeError, KeyError):
            continue
        if not other:
            continue
        r = ratio(mine, other[0])
        if r >= 0.75 or (norm(mine).split()[:3] == norm(other[0]).split()[:3] and norm(mine)):
            return f"opening matches {os.path.basename(s)} (ratio {r:.2f}): {other[0]!r}"
    return ""


def check_alt(d):
    needs = (any(v.lower().startswith("clone") for v in d["voices"])
             or "look 3d" in d["header"].lower()
             or any(a[1].strip().lower() in ("ai", "3d") for a in d["assets"]))
    if d["alt"] is None:
        return "alt key missing" + (" (clone voice / 3D / AI present: must be yes)" if needs else "")
    if needs and not d["alt"]:
        return "alt must be yes: clone voice, 3D look or AI/3D asset present"
    return ""


def run(folder, titles_file=None, plans_glob=None):
    folder = os.path.abspath(folder)
    txt, js = os.path.join(folder, "beats.txt"), os.path.join(folder, "beats.json")
    if os.path.exists(txt):
        d = load_txt(txt)
    elif os.path.exists(js):
        d = load_json(js)
    else:
        return None, None
    results = [("sources", check_sources(d)), ("assets", check_assets(d)),
               ("title", check_title(d, folder, titles_file, plans_glob)),
               ("opening", check_opening(d, folder)), ("alt", check_alt(d))]
    return d["file"], [{"id": i, "ok": not m, "msg": m or "ok"} for i, m in results]


def selftest():
    GOOD = """# title: Why does sourdough starter bubble?
# alt: no
# 1) Example Lab, "Starter study", https://example.org/p : pH fell from 6.59 to 3.71 in 10 days; keeps 2 years
# asset: starter jar | CC BY-SA 3.0 | Jane Roe
# asset: kitchen | own | me

*२* years of bubbles from one jar | two years
pH *6.6* down to *3.7* | six point six
about *10* days
"""
    SIB = "# title: x\n\n@en-US\nSun-dried fish on a roof | x\n"
    with tempfile.TemporaryDirectory() as tmp:
        plans = os.path.join(tmp, "plans")
        os.makedirs(plans)
        # relative "file" resolves against the plan file's directory; the entry pointing at "../me" is this video
        json.dump([{"t": "Why Sourdough Bubbles", "file": "elsewhere.mp4"},
                   {"t": "Why does sourdough starter bubble?", "file": "../good/me/v.mp4"}],
                  open(os.path.join(plans, "upload-plan-t.json"), "w"))
        glob_ = os.path.join(plans, "upload-plan-*.json")
        titles = os.path.join(tmp, "titles.txt")
        open(titles, "w").write("\nA Totally Different Past Title\n")

        def case(name, text, fname="beats.txt", **kw):
            me = os.path.join(tmp, name, "me")
            os.makedirs(me)
            os.makedirs(os.path.join(tmp, name, "sib"))
            open(os.path.join(tmp, name, "sib", "beats.txt"), "w", encoding="utf-8").write(SIB)
            open(os.path.join(me, fname), "w", encoding="utf-8").write(text)
            return {c["id"]: c["ok"] for c in run(me, **kw)[1]}

        both = dict(titles_file=titles, plans_glob=glob_)
        good = case("good", GOOD, **both)
        assert all(good.values()), good
        assert all(case("bare", GOOD).values())  # no past titles: presence + length only
        assert not case("num", GOOD.replace("*10*", "*99*"))["sources"]
        assert not case("cc", GOOD.replace("| Jane Roe", "|"))["assets"]
        assert not case("alt", GOOD.replace("# alt: no\n", "").replace("@en-US", "@clone-en"))["alt"]
        assert not case("long", GOOD.replace("Why does sourdough starter bubble?", "x" * 61))["title"]
        assert not case("dup", GOOD.replace("Why does sourdough starter bubble?", "Why Sourdough Bubbles #shorts"),
                        **both)["title"]
        assert not case("dup2", GOOD.replace("Why does sourdough starter bubble?", "A totally different past title"),
                        **both)["title"]
        assert not case("open", GOOD.replace("*२* years of bubbles from one jar | two", "Sun-dried fish on a roof! | two"))["opening"]

        j = {"title": "A fresh title about clocks", "alt": False, "sources": [{"url": "https://e.org", "note": "1.5 GB freed"}],
             "assets": [{"what": "shot", "licence": "own", "by": ""}], "voice": "en-US",
             "beats": [{"cap": "My AI agent tried to delete *1.5 GB*", "say": "x"}]}
        assert all(case("jgood", json.dumps(j), "beats.json").values())
        j["sources"] = []
        j["voice"] = "clone-en"
        bad = case("jbad", json.dumps(j), "beats.json")
        assert not bad["sources"] and not bad["alt"], bad
    print("selftest ok")


def main(argv):
    ap = argparse.ArgumentParser(description="C1 script check", usage="%(prog)s <video-folder> [--titles FILE] [--plans-glob GLOB]")
    ap.add_argument("folder", nargs="?")
    ap.add_argument("--titles", help="file with past titles, one per line")
    ap.add_argument("--plans-glob", help="glob of JSON plan files: lists of {\"t\": title, \"file\": path}")
    ap.add_argument("--selftest", action="store_true")
    try:
        a = ap.parse_args(argv)
    except SystemExit as e:
        return 2 if e.code else 0
    if a.selftest:
        return selftest() or 0
    if not a.folder:
        ap.print_usage(sys.stderr)
        return 2
    if a.titles and not os.path.isfile(a.titles):
        print(f"no such titles file: {a.titles}", file=sys.stderr)
        return 2
    fname, checks = run(a.folder, a.titles, a.plans_glob)
    if checks is None:
        print(f"no beats.txt or beats.json in {a.folder}", file=sys.stderr)
        return 2
    ok = all(c["ok"] for c in checks)
    with open(os.path.join(a.folder, "script-checks.json"), "w", encoding="utf-8") as f:
        json.dump({"stage": "C1", "file": fname, "ok": ok, "checks": checks}, f, ensure_ascii=False, indent=1)
    for c in checks:
        print(("PASS " if c["ok"] else "FAIL ") + f"{c['id']}: {c['msg']}")
    print("C1 PASS" if ok else "C1 FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

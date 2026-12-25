# Content Gates

A skill for Claude that checks a short-form or faceless video **before it goes live**. It covers YouTube Shorts, Reels and
short explainers. One builder agent writes the whole video. Two plain scripts and two strong-model reviews stop the bad ones.

## What it does

C1 is a script. It reads your `beats.txt` and fails fast:

```
$ python3 skills/content-gates/scripts/script_lint.py videos/starter-01
FAIL sources: unsourced numbers: 99
PASS assets: ok
PASS title: ok
PASS opening: ok
FAIL alt: alt must be yes: clone voice, 3D look or AI/3D asset present
C1 FAIL
```

G1 is a strong model that reads the script only, before anything is rendered, and writes one line per check:

```
PASS facts: every number matches its source at the same strength
FAIL hook: first line is a setup ("Today we look at…"). Open on the 10-day number instead.
PASS template: opening differs from the last 5 episodes
G1 FAIL
```

## The flow

```
script → C1 script check → G1 script gate → render → C2 render checks → G2 final gate → publish
         (script)          (strong model,            (your own tools:    (strong model,
                            text only)                loudness, frames)   from the render)
```

- **One builder per video.** Don't split writer, editor and packager. The hook, the beat timing and the title are one
  idea. Split across agents, videos start to feel templated.
- **Facts before render.** G1 re-opens every source before you spend time rendering.
- **Deterministic checks are scripts**, not agents.
- **Strong model only at the two gates.** A standard model builds.
- **Bounded retries.** G1: 2 rewrites, then drop and report. G2: 1 fix, then report.
- **A failed video is never shipped to fill a schedule slot.**

| File | What it is |
|---|---|
| `skills/content-gates/SKILL.md` | The flow, the script header, the rules |
| `skills/content-gates/scripts/script_lint.py` | C1. Python 3 standard library only. `--selftest` to check it |
| `skills/content-gates/references/script-gate.md` | The G1 reviewer's role |
| `skills/content-gates/references/render-gate.md` | The G2 checklist: 8 musts, 6 shoulds, at least 4 of 6 |

C2 is up to you. Measure loudness and look for black or frozen frames with the tools you already use.

## Script header

```
# title: Why does sourdough starter bubble?
# alt: no
# 1) Example Lab, "Starter study", https://example.org/p : pH fell from 6.59 to 3.71 in 10 days
# asset: starter jar | CC BY-SA 3.0 | Jane Roe
# asset: kitchen | own | me

*10* days and the jar doubles | ten days
```

Every number in the script must appear in a source line. Every asset needs a licence. Set `# alt: yes` when the voice is
cloned or the visuals are AI or 3D. Past titles are optional: `--titles FILE` (one per line) or `--plans-glob GLOB`.
Details are in `SKILL.md`.

## Install

**Claude Code (plugin):**

```
/plugin marketplace add secdevhub/claude-content-gates
/plugin install content-gates@secdevhub-content-gates
```

**Claude Code (plain skill):** copy `skills/content-gates` into `~/.claude/skills/` (all projects) or `.claude/skills/`
(one project).

**Claude apps:** zip the `skills/content-gates` folder and upload it under Settings → Capabilities → Skills.

It triggers on its own when you ask to check, gate or fact-check a script or video before upload. To call it directly in
Claude Code: `/content-gates:content-gates`.

## Built by Secure DevHub

[Secure DevHub](https://secdevhub.com) teaches practical, safe use of AI. This is one of our small open tools.

## Licence

MIT

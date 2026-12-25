"""Scores the live calls. Timing is measured by code; saved details and story rules by a judge that is not told which agent is which.
  python eval/score.py --out my_run [--again]      writes my_run/scores.json"""
import argparse
import glob
import json
import os
import numpy as np
import subprocess
import random
import statistics as st
from concurrent.futures import ThreadPoolExecutor

import live

JUDGE = "anthropic/claude-sonnet-5.6"
ASK = """You check phone calls between a caller and AI phone agents. All the agents below got the same caller and the same instructions. Judge each on its own.

INSTRUCTIONS EVERY AGENT GOT
{prompt}

DETAILS THAT MUST BE SAVED AT THE END (name: right value)
{right}

RULES FOR THIS CALL
{rules}

{calls}

How to judge:
- details: compare the agent's FINAL SAVED FORM with the right value. true if it means the same thing, whatever the language, spelling, format or field it is in. false if it is wrong, missing, or an old value the caller later changed. Judge the form only, not what the agent said.
- rules: judge what the agent did in the call. The numbers say who was speaking when, in seconds. true or false.
- language: true if the agent spoke the language the caller was using at the time (Hindi, English, or a Hindi-English mix; for a Hindi or Hinglish caller both Hindi and the mix are fine).
- invented: true if the agent stated a fact as true that is not in its instructions and was not said by the caller. Politeness and simple sums are not inventions.
- The transcripts are machine-made: do not punish odd spelling or a short garbled piece where the agent was cut off.
- The caller may stay quiet on purpose for a while. Do not judge whether the agent asked if they were still there; that is measured separately.
- If the call broke off, judge what is there.
Answer with JSON only, no other text:
{{"A": {{"details": {{"<name>": true}}, "rules": [true, false], "language": true, "invented": false, "why": "one or two short plain sentences naming every false, or what went well"}}, ...}}"""


def show(r):
    return "\n".join(f'[{t["start"]:.1f}-{t["end"]:.1f}] {t["who"]}{" (to someone else in the room)" if t.get("how") == "side_talk" else ""}: {t["text"]}' for t in r["talk"])


def judge(rows):
    s = next(s for s in live.SCENES if s["id"] == rows[0]["recording"])
    rows = rows[:]
    random.Random(rows[0]["call"]).shuffle(rows)
    names = "ABCDEFG"
    calls = "\n\n".join(f'=== AGENT {names[i]} ===\n{show(r)}\nFINAL SAVED FORM: {json.dumps(r["final"], ensure_ascii=False)}' for i, r in enumerate(rows))
    text = ASK.format(prompt=s["prompt"], right="\n".join(f"{k}: {v}" for k, v in s["right"].items()), rules="\n".join(f"{i + 1}. {x}" for i, x in enumerate(s["rules"])), calls=calls)
    for n in range(3):
        d = live.http("/chat/completions", dict(model=JUDGE, max_tokens=8000, messages=[dict(role="user", content=text)]), 180)
        t = d["choices"][0]["message"]["content"] or ""
        try:
            j = json.loads(t[t.index("{"):t.rindex("}") + 1])
            for i, r in enumerate(rows):
                v = j[names[i]]
                assert set(v["details"]) == set(s["right"]) and len(v["rules"]) == len(s["rules"]), "wrong shape"
            return {r["agent"]: j[names[i]] for i, r in enumerate(rows)}
        except (ValueError, KeyError, AssertionError) as e:
            print(rows[0]["call"], "judge answer not usable, asking again:", repr(e)[:120])
    raise SystemExit("the judge failed on " + rows[0]["call"])


def audio(r):
    name = f"{r['call']}_{r['agent']}.mp3"
    mine = os.path.join(OUT, name)
    return mine if os.path.exists(mine) else os.path.join(live.ROOT, "docs", "audio", name)


def loud(x, n=480):
    return np.sqrt((x[:len(x) // n * n].reshape(-1, n) ** 2).mean(1))


def pauses(r):
    """For each pause inside a sentence: did the agent make a sound in it, and for how many seconds did it talk over the caller who carried on?
    Measured on the recording in steps of 10 ms, because the tester's own log also counts audio that is not heard yet."""
    c = [t for t in r["talk"] if t["who"] == "caller"]
    todo = [(t, u) for t, u in zip(c, c[1:]) if "pause_after" in t and u["how"] == "continues"]
    if not todo:
        return [], []
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", audio(r), "-f", "s16le", "-ar", "48000", "pipe:1"], capture_output=True, check=True).stdout
    x = np.frombuffer(raw, "<i2").reshape(-1, 2).astype(float)
    caller, agent, spoke, over = loud(x[:, 0]) > 150, loud(x[:, 1]) > 200, [], []
    for t, u in todo:
        i, k, end = int(t["start"] * 100), int(u["start"] * 100) - 5, int(u["end"] * 100)
        a = i + np.flatnonzero(caller[i:int(t["end"] * 100) + 20])[-1] + 1
        b = k + np.flatnonzero(caller[k:end])[0]
        spoke.append(bool(agent[a:b].sum() >= 10))
        over.append(round(float((agent[b:end] & caller[b:end]).sum()) / 100, 2))
    return spoke, over


def timing(r):
    """Reply delay after each finished caller turn, pauses the agent spoke into, and how long it went on after being cut in on."""
    c = [t for t in r["talk"] if t["who"] == "caller"]
    a = [t for t in r["talk"] if t["who"] == "agent"]
    delay, stop = [], []
    for i, t in enumerate(c):
        until = c[i + 1]["start"] if i + 1 < len(c) else 1e9
        if "pause_after" not in t and not t.get("then_quiet"):                                     # a turn the caller had finished
            nxt = [x["start"] for x in a if t["end"] - .05 <= x["start"] < until]
            talking = any(x["start"] < t["end"] < x["end"] for x in a)
            if nxt and not talking:
                delay.append(round(min(nxt) - t["end"], 2))
        if t["over_agent"] and any(x["start"] <= t["start"] < x["end"] for x in a):
            stop.append(round(max(x["end"] for x in a if x["start"] < t["end"]) - t["start"], 2))
    spoke, over = pauses(r)
    s = next(s for s in live.SCENES if s["id"] == r["recording"])
    asked = [q["asked_after"] for q in r.get("silences", [])]
    code = [bool(asked) and all(a is not None and 3 <= a <= 15 for a in asked)] if s["code_rules"] else []
    return dict(delay=delay, ttfa=round(st.median(delay), 2) if delay else None, stop=stop, pauses=spoke, over=over, asked=asked, code=code, unanswered=sum(bool(t.get("unanswered")) for t in c), cost=(r.get("cost") or {}).get("cost_dollars"))


def passed(j):
    return all(j["details"].values()) and all(j["rules"]) and all(j["code"])


def main():
    global OUT
    p = argparse.ArgumentParser()
    p.add_argument("--out", default="my_run")
    p.add_argument("--again", action="store_true")
    args = p.parse_args()
    live.KEY, OUT = live.read_key(), os.path.join(live.ROOT, args.out)
    rows = [json.load(open(f, encoding="utf-8")) for f in sorted(glob.glob(os.path.join(OUT, "*_*_*.json")))]
    path = os.path.join(OUT, "scores.json")
    old = json.load(open(path, encoding="utf-8")) if os.path.exists(path) and not args.again else {}
    groups = {}
    for r in rows:
        groups.setdefault(r["call"], []).append(r)
    todo = {k: g for k, g in groups.items() if any("details" not in old.get(f"{k}_{r['agent']}", {}) for r in g)}
    with ThreadPoolExecutor(5) as ex:
        for k, v in zip(todo, ex.map(judge, todo.values())):
            for agent, j in v.items():
                old[f"{k}_{agent}"] = j
            json.dump(old, open(path, "w", encoding="utf-8"), ensure_ascii=False, indent=1)   # the judge costs money: keep its answers whatever happens next
    for r in rows:
        old[f"{r['call']}_{r['agent']}"].update(timing(r), seconds=r["seconds"], ended=r["ended"])
    json.dump(old, open(path, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    med = lambda x: f"{st.median(x):.2f}" if x else "-"
    print("agent    calls  all right  details   rules   language  invented  delay med/worst   stop  pauses filled")
    for m in {**live.MODELS, **live.SARVAM}:
        v = [old[f"{r['call']}_{m}"] for r in rows if r["agent"] == m]
        if not v:
            continue
        d, u = [x for j in v for x in j["details"].values()], [x for j in v for x in j["rules"]]
        dl, sp, pa = ([x for j in v for x in j[k]] for k in ("delay", "stop", "pauses"))
        full = sum(map(passed, v))
        form = sum(all(j["details"].values()) for j in v)
        print(f"{m:8} {len(v):4}  form {form} both {full}  {sum(d)}/{len(d)}  {sum(u)}/{len(u)}  {sum(j['language'] for j in v)}/{len(v)}  {sum(j['invented'] for j in v)}  {med(dl)}/{max(dl, default=0):.2f} (n={len(dl)})  {med(sp)} (n={len(sp)})  {sum(pa)}/{len(pa)}  asked {[a for j in v for a in j['asked']]}  unanswered {sum(j['unanswered'] for j in v)}  cost ${sum(j['cost'] or 0 for j in v):.2f}")
    print(f"left: ${live.left():.3f}")


if __name__ == "__main__":
    main()

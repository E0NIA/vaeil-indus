"""Runs and judges the calls with a Sarvam key alone, no OpenRouter key.
  python eval/sarvam_only.py run   [--callers callers_sarvam] [--models sarvam] [--only 16a] [--rounds 2] [--out my_run] [--cap 60]
  python eval/sarvam_only.py judge [--out my_run]
DeepSeek V4.1 Flash picks the caller's next recorded line, Saaras writes down the agent, and GLM-5.3 Flash judges three times (the majority counts).
--cap is in rupees before tax; no new call starts after it. The agents need SARVAM_API_KEY, SARVAM_TTS_MODEL and SARVAM_TTS_VOICE."""
import argparse
import asyncio
import copy
import glob
import json
import os
import random
import statistics as st
from concurrent.futures import ThreadPoolExecutor

import numpy as np

import live
import sarvam_helpers as S
import score

PICKER, JUDGE = "deepseekv4.1-flash-1017", "glm5.3-flash"
ANSWER = lambda text: dict(choices=[dict(message=dict(content=text))])


class Call(live.Call):
    async def choose(self, said, talk, model=live.MIND):
        new = [str(t["key"]) for t in self.c["turns"] if t["kind"] == "caller" and t["how"] != "side_talk" and str(t["key"]) not in said]
        if model == live.FAST:                                         # if the picker is late, the caller goes on with the script
            await asyncio.sleep(6)
            return (new or ["end"])[0]
        pick = await super().choose(said, talk, model)
        return new[0] if pick in new[2:] else pick                     # never jumps over two lines or more


def voice(folder, rec):
    """The lines of one caller, from another folder than callers/."""
    out, root = {}, live.ROOT
    for f in glob.glob(os.path.join(root, folder, rec, "*.flac")):
        x = np.frombuffer(live.subprocess.run(["ffmpeg", "-v", "error", "-i", f, "-f", "s16le", "-ac", "1", "-ar", str(live.SR), "pipe:1"], capture_output=True, check=True).stdout, "<i2")
        on = np.flatnonzero(np.abs(x.astype(np.int32)) > 350)
        out[os.path.basename(f)[:-5]] = x[max(0, on[0] - 1200):on[-1] + 1200]
    return out


async def run(a):
    S.key()
    live.http = lambda path, body=None, timeout=60: ANSWER(S.chat(PICKER, body["messages"][0]["content"], "low", 1500, 12, 2))
    live.hear = lambda x: "" if len(x) < live.SR * .15 or np.abs(x).max() < 200 else S.hear(x, live.SR)
    spent, gate = [0.0], asyncio.Semaphore(a.at_once)

    async def one(s, m):
        cid = s["id"].rsplit("_", 1)[0]
        if os.path.exists(os.path.join(live.OUT, f"{cid}_{m}.json")):
            return
        async with gate:
            if spent[0] + S.SPENT[0] > a.cap:
                return print(cid, m, "not run: cap reached", flush=True)
            c = live.CALLERS[s["id"]]
            k = Call(m, s, c, await asyncio.to_thread(voice, a.callers, s["id"]))
            k.mean = {t["key"]: t["english"] for t in c["turns"] if t["kind"] != "silence"}
            try:
                r = await k.run()
            except Exception as e:
                return print(f"{cid} {m} FAILED {type(e).__name__} {str(e)[:250]}", flush=True)
            spent[0] += (r["cost"] or {}).get("rupees") or 0
            print(f"{cid:7} {m:7} {r['seconds']:5.0f} s  {r['ended']}  {json.dumps(r['final'], ensure_ascii=False)[:150]}", flush=True)
    for n in range(1, a.rounds + 1):                                   # one round after the other, each in its own folder
        live.OUT = os.path.join(live.ROOT, a.out, str(n))
        os.makedirs(live.OUT, exist_ok=True)
        await asyncio.gather(*(one(s, m) for s in live.SCENES if not a.only or s["id"].split("_")[0].lstrip("0") in a.only.split(",") for m in a.models.split(",")))
    print(f"spent before tax: agents ₹{spent[0]:.2f}, tester ₹{S.SPENT[0]:.2f}")


def judge(a):
    """All runs of one caller are judged side by side, in mixed order. Every answer is saved as it comes."""
    S.CAP = a.cap
    live.http = lambda path, body=None, timeout=60: ANSWER(S.chat(JUDGE, body["messages"][0]["content"], None, 16000, 240))
    root, groups = os.path.join(live.ROOT, a.out), {}
    for f in sorted(glob.glob(os.path.join(root, "*", "*_*_*.json"))):
        r = json.load(open(f, encoding="utf-8"))
        groups.setdefault(r["call"], []).append(dict(r, agent=f"{r['agent']}_{os.path.basename(os.path.dirname(f))}", file=f))
    path = os.path.join(root, "judged.json")
    have = json.load(open(path, encoding="utf-8")) if os.path.exists(path) else {}

    def one(job):
        n, call = job
        rows = groups[call][:]
        random.Random(f"order-{n}-{call}").shuffle(rows)
        v = score.judge(rows)
        with S.LOCK:
            have.setdefault(n, {}).update({f"{call}_{k}": j for k, j in v.items()})
            json.dump(have, open(path, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    with ThreadPoolExecutor(4) as ex:
        list(ex.map(one, [(n, c) for n in "123" for c in groups if any(f"{c}_{r['agent']}" not in have.get(n, {}) for r in groups[c])]))
    out = {}
    for r in (r for g in groups.values() for r in g):
        v = [have[n][f"{r['call']}_{r['agent']}"] for n in "123"]
        j = copy.deepcopy(v[0])
        j["details"] = {d: sum(x["details"][d] for x in v) > 1 for d in j["details"]}
        j["rules"] = [sum(x) > 1 for x in zip(*(x["rules"] for x in v))]
        j["language"], j["invented"], j["why"] = sum(x["language"] for x in v) > 1, sum(x["invented"] for x in v) > 1, [x["why"] for x in v]
        score.OUT = os.path.dirname(r["file"])
        j.update(score.timing(dict(r, agent=r["agent"].rsplit("_", 1)[0])), seconds=r["seconds"], ended=r["ended"])
        out[f"{r['call']}_{r['agent']}"] = j
        print(f"{r['call']:7} {r['agent']:10} {'passed' if score.passed(j) else 'FAILED'}  median reply {j['ttfa']} s  {[d for d, b in j['details'].items() if not b]} {[i + 1 for i, b in enumerate(j['rules']) if not b]}")
    json.dump(out, open(os.path.join(root, "scores.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    delay = [d for j in out.values() for d in j["delay"]]
    print(f"passed {sum(map(score.passed, out.values()))} of {len(out)}, median reply {st.median(delay):.2f} s, slowest {max(delay):.2f} s; judging cost ₹{S.SPENT[0]:.2f} before tax")


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("what", choices=["run", "judge"])
    p.add_argument("--callers", default="callers_sarvam", help="callers_sarvam, or callers for the Maya 2 voices")
    p.add_argument("--models", default="sarvam")
    p.add_argument("--only")
    p.add_argument("--rounds", type=int, default=1)
    p.add_argument("--at-once", type=int, default=2)
    p.add_argument("--out", default="my_run")
    p.add_argument("--cap", type=float, default=60)
    a = p.parse_args()
    asyncio.run(run(a)) if a.what == "run" else judge(a)

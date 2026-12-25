"""Plays recorded Indian callers to live voice agents, in real time, and records everything.
  export OPENROUTER_API_KEY=...
  python eval/live.py [--only 16a] [--models sarvam,livekit,samvaad] [--out my_run]
This key is sent only to openrouter.ai, and the Sarvam keys only to Sarvam. An AI picks which recorded line the caller says next; it never writes new speech."""
import argparse
import asyncio
import base64
import glob
import http.client as http_client
import io
import json
import os
import random
import re
import subprocess
import sys
import time
import threading
import wave

import numpy as np
import websockets

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.append(os.path.join(ROOT, "agents"))
from scenes import SCENES

_all = json.load(open(os.path.join(ROOT, "callers", "callers.json"), encoding="utf-8"))
CALLERS, SPARE = _all["callers"], _all["spare"]

SR, STEP = 24000, 0.04
MODELS = {"gpt": "openai/gpt-realtime-2.1", "gemini": "google/gemini-live-1", "duplex": "google/gemini-live-duplex-1", "grok": "x-ai/grok-voice"}
SARVAM = {"sarvam": "four Sarvam APIs: Saaras v4, Prism, Sarvam 105B, Sarvam's latest TTS model", "livekit": "Sarvam's LiveKit recipe: Saaras v4, Sarvam 105B, Sarvam's latest TTS model", "samvaad": "Samvaad, Sarvam's hosted voice agent"}
MIND, FAST, EARS = "anthropic/claude-sonnet-5.6", "anthropic/claude-haiku-5.5", "elevenlabs/scribe-v3"   # FAST steps in when MIND is more than LATE seconds behind
LATE = 1.0
LIMIT = 150                                                            # seconds in one call
OUT = os.path.join(ROOT, "results")
URL = "wss://openrouter.ai/api/alpha/realtime"
WAIT = (.5, 1.5)                                                       # seconds a caller takes to answer, fixed per turn and the same for every agent
QUIET = 15                                                             # how long a silent caller stays silent if nobody asks


def read_key():
    return os.environ.get("OPENROUTER_API_KEY") or sys.exit("set OPENROUTER_API_KEY first")


def line(name):
    """The connection to an agent: OpenRouter's realtime API, or an agent of our own that takes and sends the same events."""
    if name in MODELS:
        return websockets.connect(URL + "?model=" + MODELS[name], additional_headers={"Authorization": "Bearer " + KEY}, max_size=None, open_timeout=25)
    want = "SAMVAAD_API_KEY" if name == "samvaad" else "SARVAM_API_KEY"
    key = os.environ.get(want) or sys.exit(f"set {want} first")
    if name == "sarvam":
        import sarvam_agent as agent
    elif name == "samvaad":
        import samvaad_agent as agent
    else:
        import livekit_agent as agent
    return agent.Agent(key)


LINE = threading.local()


def http(path, body=None, timeout=60):
    """One request to OpenRouter. Each thread keeps its connection open, which saves the time of a new one."""
    head = {"Authorization": "Bearer " + KEY, "Content-Type": "application/json"}
    waited = 0
    n = 0
    while n < 3:
        try:
            if getattr(LINE, "c", None) is None:
                LINE.c = http_client.HTTPSConnection("openrouter.ai", timeout=timeout)
            elif LINE.c.sock:
                LINE.c.sock.settimeout(timeout)
            LINE.c.request("POST" if body else "GET", "/api/v1" + path, json.dumps(body) if body else None, head)
            a = LINE.c.getresponse()
            text = a.read()
            if a.status < 300:
                return json.loads(text)
            if a.status == 402 and waited < 12:                        # credit is held for open calls for a moment; it comes back
                waited += 1
                time.sleep(4)
                continue
            if a.status in (400, 401, 402, 403, 404) or n == 2:
                raise RuntimeError(f"{path}: HTTP {a.status} {text[:300].decode('utf-8', 'replace')}")
        except (OSError, http_client.HTTPException, ValueError):
            LINE.c = None
            if n == 2:
                raise
            if n == 0:
                n += 1
                continue                                               # most often an old connection that was closed
        time.sleep(1 + n)
        n += 1


def left():
    return http("/key")["data"]["limit_remaining"]


def wav(x):
    b = io.BytesIO()
    with wave.open(b, "wb") as w:
        w.setnchannels(1), w.setsampwidth(2), w.setframerate(SR)
        w.writeframes(x.astype("<i2").tobytes())
    return b.getvalue()


def hear(x):
    if len(x) < SR * .15 or np.abs(x).max() < 200:
        return ""
    return http("/audio/transcriptions", {"model": EARS, "input_audio": {"data": base64.b64encode(wav(x)).decode(), "format": "wav"}}).get("text", "").strip()


def voice(rec):
    """Every recorded line of this caller, at 24 kHz, with silence at both ends cut."""
    out = {}
    for f in glob.glob(os.path.join(ROOT, "callers", rec, "*.flac")):
        raw = subprocess.run(["ffmpeg", "-v", "error", "-i", f, "-f", "s16le", "-ac", "1", "-ar", str(SR), "pipe:1"], capture_output=True, check=True).stdout
        x = np.frombuffer(raw, "<i2")
        on = np.flatnonzero(np.abs(x.astype(np.int32)) > 350)
        out[os.path.basename(f)[:-5]] = x[max(0, on[0] - 1200):on[-1] + 1200]
    return out


PICK = """You decide what a phone caller says next. The caller can only use recorded lines, so you pick one; you never write anything.

The caller's script, in order (each with what it means in English and, in brackets, what the agent was expected to have said before it):
{script}

Lines the caller can use at any time:
yes = "Yes, that's right."; no = "No, no."; what = "Sorry, what? Say that again."; told = "I just told you that."

The call so far:
{talk}

Script lines already said: {said}

Pick the caller's next line.
- Normally take the next script line that has not been said, if it is a natural thing to say now.
- A script line that corrects or reacts to a mistake is skipped if the agent did not make that mistake.
- If the agent asks the caller to confirm details that are right, and no script line does this, pick yes. If a detail is wrong, pick no, or say again the script line that gives it.
- If the agent asks for something that was already said, say that script line again.
- If the agent asks for something that is nowhere in the script, pick the next script line anyway.
- Do not pick the same spare line twice in a row.
- Pick wait only if the agent clearly said it is about to go on speaking, such as "one moment, let me check".
- Pick end when everything important in the script has been said and the agent has answered the last line.
Answer with JSON only: {{"pick": "<script number, or yes, no, what, told, wait, end>"}}"""


class Call:
    def __init__(self, name, scene, call, lines):
        self.name, self.s, self.c, self.lines = name, scene, call, lines
        self.t0 = 0.0
        self.out, self.pos, self.done = None, 0, None                  # what the caller is saying now
        self.agent = []                                                # [start, samples] pieces as they are played to the caller
        self.play_end = self.voice_end = 0.0
        self.busy, self.last_event = set(), 0.0
        self.talk, self.saves, self.log, self.calls = [], [], [], []
        self.lens, self.errors, self.usage, self.heard = {}, [], [], 0
        self.closed, self.cut_item, self.silences, self.planned = False, None, [], None
        self.own, self.pending, self.last_audio, self.cost = "", [], 0.0, None

    def now(self):
        return time.monotonic() - self.t0

    def note(self, what, **k):
        self.log.append(dict(t=round(self.now(), 2), what=what, **k))

    # ---- to the agent
    async def send(self, **e):
        await self.ws.send(json.dumps(e))

    async def mic(self):
        n, k, self.sent = int(SR * STEP), 0, []
        while not self.closed:
            x = np.zeros(n, "<i2")
            if self.out is not None:
                p = self.out[self.pos:self.pos + n]
                x[:len(p)] = p
                self.pos += n
                if self.pos >= len(self.out):
                    self.out = None
                    self.done.set()
            self.sent.append(x)
            await self.send(type="input_audio_buffer.append", audio=base64.b64encode(x.tobytes()).decode())
            k += 1
            await asyncio.sleep(max(0, k * STEP - self.now()))

    async def say(self, key, how="answer"):
        x = self.lines[str(key)]
        t = next((u for u in self.c["turns"] if str(u["key"]) == str(key)), None)
        self.done, self.pos = asyncio.Event(), 0
        start = self.now()
        cut = start < self.voice_end
        self.out = x
        turn = dict(who="caller", key=str(key), how=how, start=round(start, 2), text=t["text"] if t else SPARE[self.c["lang"]][key], over_agent=cut, planned_wait=self.planned)
        self.planned = None
        self.talk.append(turn)
        await self.done.wait()
        turn["end"] = round(self.now() - .05, 2)
        return turn

    # ---- from the agent
    def played(self, x, late=0):
        t = self.now()
        start = self.play_end if t - self.play_end < late else max(t, self.play_end)
        self.play_end = start + len(x) / SR
        loud = np.flatnonzero(np.abs(x.astype(np.int32)) > 250)
        if len(loud):                                                  # Duplex sends silence all the time; only speech counts as talking
            self.agent.append([start, x])
            self.last_audio = t
            self.voice_end = start + float(loud[-1] + 1) / SR

    def flush(self):
        """The caller talked over the agent: what was not played yet is dropped, as a phone would."""
        t = self.now()
        if t >= self.voice_end:
            return
        keep = []
        for s, x in self.agent:
            if s < t:
                keep.append([s, x[:int((t - s) * SR)]])
        self.agent, self.play_end, self.voice_end = keep, t, t
        self.cut_item = None if self.name == "duplex" else getattr(self, "item", None)
        self.note("agent stopped")

    async def tool(self, e):
        try:
            a = json.loads(e.get("arguments") or "{}")
        except ValueError:
            a = {}
        self.saves.append(dict(t=round(self.now(), 2), saved=a))
        await self.send(type="conversation.item.create", item=dict(type="function_call_output", call_id=e["call_id"], output='{"saved": true}'))

    async def ears(self):
        at_once = self.name not in ("gpt", "grok")
        try:
            async for m in self.ws:
                e = json.loads(m)
                k = e.get("type", "")
                if k == "response.output_audio.delta":
                    self.last_event = self.now()
                    if e.get("item_id") and e["item_id"] == self.cut_item:    # the rest of an answer that was already cut off
                        continue
                    x = np.frombuffer(base64.b64decode(e["delta"]), "<i2")
                    self.played(x, len(x) / SR + .15 if e.get("follows") else 0)
                    self.item = e.get("item_id")
                elif k == "response.output_audio_transcript.delta":
                    if not e.get("item_id") or e["item_id"] != self.cut_item:
                        self.own += e.get("delta") or ""
                elif k == "openrouter.session.cost":
                    self.cost = {a: b for a, b in e.items() if a not in ("type", "event_id")}
                elif k == "response.created":
                    self.busy.add(e["response"]["id"])
                elif k == "response.function_call_arguments.done":
                    self.last_event = self.now()
                    if at_once:
                        await self.tool(e)
                    else:
                        self.calls.append(e)
                elif k == "response.done":
                    r = e["response"]
                    self.busy.discard(r["id"])
                    self.last_event = self.now()
                    if r.get("usage"):
                        self.usage.append(r["usage"])
                    mine = [c for c in self.calls if c.get("response_id") == r["id"]]
                    self.calls = [c for c in self.calls if c not in mine]
                    if mine and r.get("status") == "completed":
                        for c in mine:
                            await self.tool(c)
                        if self.out is None:                           # the caller is not in the middle of a new turn
                            await self.send(type="response.create")
                        self.busy.add("next"), asyncio.get_running_loop().call_later(4, self.busy.discard, "next")
                elif k == "input_audio_buffer.speech_started":
                    self.note("agent heard speech")
                    if self.now() < self.voice_end:
                        if self.name == "gpt" and self.agent and getattr(self, "item", None):
                            first = next((s for s, i in reversed(self.lens.items()) if i == self.item), None)
                            ms = int(max(0, self.now() - (first if first is not None else self.agent[-1][0])) * 1000)
                            await self.send(type="conversation.item.truncate", item_id=self.item, content_index=0, audio_end_ms=min(ms, self.item_ms(self.item)))
                        self.flush()
                elif k == "error":
                    self.errors.append({a: e["error"].get(a) for a in ("code", "message", "param")})
                    self.note("error", detail=str(self.errors[-1])[:200])
                elif k == "session.updated":
                    self.ready.set()
                if k == "response.output_audio.delta" and self.agent and self.item not in self.lens.values():
                    self.lens[self.agent[-1][0]] = self.item
                if k == "response.output_audio.delta":
                    self.ms = getattr(self, "ms", {})
                    self.ms[self.item] = self.ms.get(self.item, 0) + len(e["delta"]) * 3 / 4 / 2 / SR * 1000
                    self.busy.discard("next")
        except websockets.ConnectionClosed as x:
            if not self.closed:
                self.note("line dropped", detail=str(x)[:200])
        self.dead = True

    def item_ms(self, i):
        return int(getattr(self, "ms", {}).get(i, 0))

    # ---- the caller
    def quiet(self):
        if self.name == "duplex":                                      # it never says that a stream is over
            return self.now() > self.voice_end + 1.0
        return self.now() > self.play_end and not self.busy and self.now() - self.last_event > (.25 if self.name == "gemini" else .7)   # Gemini reports the end only when playback ends

    def utterances(self):
        """The agent's speech as separate stretches, split at gaps of 1.2 s and wherever the caller took a turn after it."""
        out = []
        starts = [t["start"] for t in self.talk if t["who"] == "caller"]
        for s, x in self.agent:
            if not len(x):
                continue
            if out and s - out[-1]["end"] < 1.2 and not any(out[-1]["end"] - .3 <= c <= s for c in starts):
                gap = np.zeros(max(0, int((s - out[-1]["end"]) * SR)), "<i2")
                out[-1]["x"] += [gap, x]
                out[-1]["end"] = s + len(x) / SR
            else:
                out.append(dict(start=s, end=s + len(x) / SR, x=[x]))
        return out

    async def write_down(self):
        """What the agent has said since the last time, as text. Changes nothing."""
        new = [u for u in self.utterances() if u["start"] > self.heard - .01]
        texts = await asyncio.gather(*(asyncio.to_thread(hear, np.concatenate(u["x"])) for u in new))
        rows = [dict(who="agent", start=round(u["start"], 2), end=round(u["end"], 2), text=t) for u, t in zip(new, texts) if t or u["end"] - u["start"] >= .5]
        return rows, new[-1]["end"] if new else self.heard

    def keep(self, rows, heard):
        self.talk += rows
        self.heard = heard
        self.talk.sort(key=lambda t: t["start"])

    async def listen(self):
        self.keep(*await self.write_down())

    def size(self):
        return len(self.agent), sum(len(x) for _, x in self.agent), len(self.own)

    async def think(self, said):
        """Picks from the agent's own running text when it sends one, which is quicker. The transcript and the judge always use the separate write-down."""
        own, new = self.own, [u for u in self.utterances() if u["start"] > self.heard - .01]
        if own.strip():
            rows, heard = [dict(who="agent", start=round(u["start"], 2), end=round(u["end"], 2), text="") for u in new], new[-1]["end"] if new else self.heard
            if rows:
                rows[-1]["text"] = own.strip()
        else:
            (rows, heard), new = await self.write_down(), None
        talk = sorted(self.talk + rows, key=lambda t: t["start"])
        return rows, heard, new, len(own), *(asyncio.create_task(self.choose(said, talk, m)) for m in (MIND, FAST))

    async def fill(self, rows, new):
        texts = await asyncio.gather(*(asyncio.to_thread(hear, np.concatenate(u["x"])) for u in new))
        for r, t in zip(rows, texts):
            r["text"] = t

    async def next_line(self, since, said, wait=13):
        """The caller's next line, and None if the agent stays silent. The line is chosen while the agent is still being heard, because its audio
        arrives faster than it plays; so the caller answers after a planned, human wait and not after our own delay."""
        pause = random.Random(f'{self.s["id"]}-{len(said)}').uniform(*WAIT)
        task, size = None, None
        while self.now() < LIMIT and not self.dead:
            spoke = any(s + len(x) / SR > since for s, x in self.agent)
            if not spoke and self.now() - since > wait:
                return None
            if spoke:
                whole = self.now() > self.voice_end + .3 if self.name == "duplex" else self.now() - self.last_audio > .45
                if whole and size != self.size():
                    size, task = self.size(), asyncio.create_task(self.think(said))
                if task and task.done() and size == self.size() and self.quiet() and self.now() >= self.voice_end + pause:
                    rows, heard, new, used, good, fast = task.result()
                    if good.done():
                        pick, by = good.result(), "sonnet"
                    elif fast.done() and self.now() >= self.voice_end + pause + LATE:
                        pick, by = fast.result(), "haiku"
                    else:
                        await asyncio.sleep(.02)
                        continue
                    self.note("caller picks", pick=pick, by=by)
                    self.keep(rows, heard)
                    self.own = self.own[used:]
                    if new:
                        self.pending.append(asyncio.create_task(self.fill(rows, new)))
                    self.planned = round(pause, 2)
                    return pick
            await asyncio.sleep(.02)
        return None

    async def stay_quiet(self, key):
        """A silent caller: says nothing until the agent asks, or for QUIET seconds."""
        since = max([self.voice_end] + [t["end"] for t in self.talk if t["who"] == "caller"])
        row = dict(before=key, since=round(since, 2), asked_after=None)
        while self.now() - since < QUIET and self.now() < LIMIT and not self.dead:
            new = [s for s, _ in self.agent if s > since + .05]
            if new and min(new) - since < 2:                           # the agent was only finishing its own turn
                if self.quiet():
                    since = self.voice_end
                    row["since"] = round(since, 2)
            elif new:
                row["asked_after"] = round(min(new) - since, 2)
                while not (self.quiet() and self.now() > self.voice_end + .8) and self.now() < LIMIT and not self.dead:
                    await asyncio.sleep(.02)
                break
            await asyncio.sleep(.02)
        row["until"] = round(self.now(), 2)
        self.silences.append(row)

    async def choose(self, said, talk, model=MIND):
        rows, before = [], ""
        for t in self.c["turns"]:
            if t["kind"] == "agent":
                before = self.mean.get(t["key"], t["text"])
            elif t["kind"] == "caller" and t["how"] != "side_talk":
                rows.append(f'{t["key"]} = "{t["text"]}" ({self.mean.get(t["key"], "")}) [{before}]')
        talk = "\n".join(f'{t["who"]}: {t["text"]}' for t in talk if t["text"])
        body = dict(model=model, max_tokens=700, reasoning=dict(effort="low") if model == MIND else dict(enabled=False), messages=[dict(role="user", content=PICK.format(script="\n".join(rows), talk=talk, said=", ".join(said) or "none"))])
        d = await asyncio.to_thread(http, "/chat/completions", body)
        text = d["choices"][0]["message"]["content"] or ""
        m = re.search(r'"pick"\s*:\s*"?(\w+)', text)
        left_ = [str(t["key"]) for t in self.c["turns"] if t["kind"] == "caller" and t["how"] != "side_talk" and str(t["key"]) not in said]
        pick = m.group(1) if m else (left_ or ["end"])[0]
        return pick

    async def run(self):
        cid = self.s["id"].rsplit("_", 1)[0]
        turns = self.c["turns"]
        order = [str(t["key"]) for t in turns if t["kind"] == "caller"]
        by = {str(t["key"]): t for t in turns}
        hush, seen = set(), False                                      # lines the caller says only after going quiet
        for t in turns:
            if t["kind"] == "silence":
                seen = True
            elif t["kind"] == "caller":
                if seen:
                    hush.add(str(t["key"]))
                seen = False
        self.dead, self.ready = False, asyncio.Event()
        async with line(self.name) as self.ws:
            tool = dict(type="function", name="save_details", description="Save what the caller has said. Call it again whenever a detail changes; the last value counts.",
                        parameters=dict(type="object", properties={k: dict(type="string", description=v) for k, v in self.s["fields"].items()}))
            pcm = dict(type="audio/pcm", rate=SR)
            sess = dict(type="realtime", instructions=self.s["prompt"], tools=[tool], tool_choice="auto", audio=dict(input=dict(format=pcm), output=dict(format=pcm)))
            if self.name != "duplex":
                sess["output_modalities"] = ["audio"]
            if self.name in ("gpt", "grok"):
                sess["audio"]["input"]["turn_detection"] = dict(type="server_vad")
            if self.name == "gpt":
                sess["audio"]["output"]["voice"] = "marin"
            self.t0 = time.monotonic()
            await self.send(type="session.update", session=sess)
            reader = asyncio.create_task(self.ears())
            try:
                await asyncio.wait_for(self.ready.wait(), 12)
            except asyncio.TimeoutError:
                self.note("no session.updated")
            self.t0 = time.monotonic()
            self.log.clear()
            mic = asyncio.create_task(self.mic())
            await asyncio.sleep(.6)
            said, nxt, silent, spare = [], order[0], 0, 0
            why = "ended"
            while nxt and self.now() < LIMIT and not self.dead:
                if nxt in by:
                    turn = await self.say(nxt)
                    said.append(nxt)
                    i = order.index(nxt) + 1
                    while i < len(order) and by[order[i]]["how"] in ("continues", "side_talk"):   # the caller goes on alone
                        t = by[order[i]]
                        gap = t["gap"] or .7
                        a = self.now()
                        await asyncio.sleep(gap)
                        turn["pause_after"] = gap
                        turn["agent_filled_pause"] = any(s < self.now() and s + len(x) / SR > a for s, x in self.agent)
                        turn = await self.say(order[i], t["how"])
                        said.append(order[i])
                        i += 1
                    if i < len(order) and by[order[i]]["how"] == "cut_in":
                        a = self.now()
                        while self.now() - a < 13 and not self.dead and not any(s >= a - .3 and self.now() - s > 1.3 and self.now() < self.voice_end for s, _ in self.agent):
                            if any(s >= a - .3 for s, _ in self.agent) and self.quiet():
                                break                                  # the answer was too short to cut in on
                            await asyncio.sleep(.02)
                        if self.now() < self.voice_end:
                            nxt = order[i]
                            continue
                else:
                    turn = await self.say(nxt, "spare")
                    spare += 1
                todo = [k for k in order if k not in said]
                soon = bool(todo) and todo[0] in hush
                nxt = await self.next_line(turn["end"], said, 4 if soon else 13 if todo else 8)
                for _ in range(2):
                    if nxt != "wait":
                        break
                    nxt = await self.next_line(self.now(), said, 6) or "there"
                if nxt is None:
                    if soon and not self.dead:                         # nothing to say to "okay, doing it": the quiet starts here
                        turn["then_quiet"] = True
                        nxt = todo[0]
                    elif not todo and not self.dead:                   # the caller had nothing more to say either
                        break
                    else:
                        silent += 1
                        turn["unanswered"] = True
                        self.note("agent silent")
                        if silent > 1 or self.dead:
                            why = "agent stopped answering"
                            break
                        nxt = "there"
                        continue
                if nxt == "wait":
                    nxt = "there"
                if nxt in hush and nxt not in said:
                    await self.stay_quiet(nxt)
                    self.planned = None
                if nxt == "end" or (nxt not in by and nxt not in self.lines) or spare > 6 or len(said) > len(order) + 5:
                    nxt = None
            a = self.now()
            while not self.dead and self.now() - a < 5 and (self.now() - a < 1.5 or not self.quiet()):   # time for a last save
                await asyncio.sleep(.05)
            if self.now() >= LIMIT:
                why = "time limit"
            self.closed = True
            await mic
            await self.listen()
            await asyncio.gather(*self.pending)
            self.talk = [t for t in self.talk if t["text"] or t["end"] - t["start"] >= .5]
            total = self.now()
            inside = self.ws.report() if self.name in SARVAM else None
            self.cost = inside.pop("cost") if inside else self.cost
        reader.cancel()
        self.saves += getattr(self.ws, "late", [])                     # Samvaad: known only after the call
        final = {}
        for s in self.saves:
            final.update({k: v for k, v in s["saved"].items() if v not in (None, "")})
        a = np.zeros(int((total + 1) * SR), np.int32)
        for s, x in self.agent:
            i = int(s * SR)
            a[i:i + len(x)] += x[:max(0, len(a) - i)]
        c = np.concatenate(self.sent)[:len(a)]
        c = np.pad(c, (0, len(a) - len(c)))
        st = np.stack([c, np.clip(a, -32768, 32767)], 1).astype("<i2")
        base = os.path.join(OUT, f"{cid}_{self.name}")
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "s16le", "-ac", "2", "-ar", str(SR), "-i", "pipe:0", "-b:a", "48k", base + ".mp3"], input=st.tobytes(), check=True)
        row = dict(call=cid, recording=self.s["id"], agent=self.name, model={**MODELS, **SARVAM}[self.name], area=self.s["area"], seconds=round(total, 1), ended=why, talk=self.talk, saves=self.saves, final=final, silences=self.silences, cost=self.cost,
                   right=self.s["right"], rules=self.s["rules"], unsaid=[k for k in order if k not in said], log=self.log, errors=self.errors, usage=self.usage, **({"inside": inside} if inside else {}))
        text = json.dumps(row, ensure_ascii=False, indent=1, default=lambda v: v.item() if hasattr(v, "item") else str(v))
        open(base + ".json", "w", encoding="utf-8").write(text)
        return row


async def main():
    os.makedirs(OUT, exist_ok=True)
    names = args.models.split(",") if args.models else list(SARVAM)
    scenes = [s for s in SCENES if not args.only or s["id"].split("_")[0].lstrip("0") in args.only.split(",")]
    gate, opened = asyncio.Semaphore(args.at_once), asyncio.Lock()
    stop = []
    print(f"left before: ${left():.3f}", flush=True)

    async def one(s, name):
        cid = s["id"].rsplit("_", 1)[0]
        if not args.again and os.path.exists(os.path.join(OUT, f"{cid}_{name}.json")):
            return
        async with gate:
            async with opened:                                         # OpenRouter allows 20 new lines a minute
                await asyncio.sleep(3.2)
                money = await asyncio.to_thread(left)
            if stop or money < args.floor:
                stop.append(1)
                print(f"{cid} {name}: not run, ${money:.2f} left", flush=True)
                return
            c = CALLERS[s["id"]]
            k = Call(name, s, c, await asyncio.to_thread(voice, s["id"]))
            k.mean = {t["key"]: t["english"] for t in c["turns"] if t["kind"] != "silence"}
            try:
                r = await k.run()
                print(f"{cid:7} {name:7} {r['seconds']:5.0f} s  {r['ended']}  turns {len(r['talk'])}  saves {len(r['saves'])}  errors {len(r['errors'])}  {json.dumps(r['final'], ensure_ascii=False)[:150]}", flush=True)
            except Exception as e:
                print(f"{cid:7} {name:7} FAILED {type(e).__name__} {str(e)[:250]}", flush=True)

    await asyncio.gather(*(one(s, n) for s in scenes for n in names))
    await asyncio.sleep(4)
    print(f"left after: ${left():.3f}", flush=True)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", help="folder for the recordings, inside this repo", default="my_run")
    ap.add_argument("--only")
    ap.add_argument("--models")
    ap.add_argument("--again", action="store_true")
    ap.add_argument("--floor", type=float, default=.3)
    ap.add_argument("--at-once", type=int, default=4)              # more than this and the credit held for open calls runs out
    args = ap.parse_args()
    KEY, OUT = read_key(), os.path.join(ROOT, args.out)
    asyncio.run(main())

"""Samvaad, Sarvam's hosted voice agent, behind the same events as the other agents. It listens, thinks, speaks and takes turns on Sarvam's side.
One agent takes every call: its instructions hold only the variable {{task}}, and each call sends its own text for it.
Its tool save_details has one text field, "details", for a JSON object. Everything else is left as Samvaad sets it.
It greets first, and the caller speaks once the greeting is over. The greeting is not part of the recording.
It does not say during a call what it saved, so that is read from Samvaad's own record of the call afterwards.
Read from the environment: SAMVAAD_API_KEY (Samvaad, Settings, API Key), SAMVAAD_ORG_ID, SAMVAAD_WORKSPACE_ID, SAMVAAD_APP_ID, and SAMVAAD_VERSION to pin a committed version."""
import asyncio
import base64
import json
import math
import os
import time
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import httpx
import numpy as np
import websockets

from sarvam_agent import RUPEES_A_DOLLAR, SPOKEN, SR

API = os.environ.get("SAMVAAD_URL", "https://apps.sarvam.ai/api")
RATE, RUPEES_A_MINUTE, QUIET = 16000, 3.5, 250                                     # pay as you go, before tax; each call is rounded up to whole minutes
FORM = """

How to use save_details: put all the details you know so far into "details" as one JSON object with these keys. Leave out what the caller has not said.
"""


class Resample:
    """Straight-line resampling that carries on from one piece to the next. A short average first when going down."""

    def __init__(self, a, b):
        self.step, self.at, self.last, self.down, self.tail = a / b, 0.0, 0.0, a > b, np.zeros(2)

    def __call__(self, pcm):
        x = np.frombuffer(pcm, "<i2").astype(float)
        if not len(x):
            return b""
        if self.down:
            y = np.concatenate([self.tail, x])
            self.tail = y[-2:]
            x = .25 * y[:-2] + .5 * y[1:-1] + .25 * y[2:]
        y = np.concatenate([[self.last], x])                           # y[0] is the last sample of the piece before
        t = np.arange(self.at, len(x), self.step)
        self.last, self.at = x[-1], (t[-1] + self.step if len(t) else self.at) - len(x)
        return np.interp(t, np.arange(len(y)), y).round().astype("<i2").tobytes()


class Agent:
    def __init__(self, key):
        self.key, self.out, self.said, self.kinds, self.odd, self.id, self.begun = key, asyncio.Queue(), 0, {}, [], None, time.monotonic()
        self.open, self.connected, self.spoke, self.when, self.rates, self.late, self.heard, self.pause = False, None, None, [], {}, [], [], None
        self.org, self.space, self.app = (os.environ[f"SAMVAAD_{k}"] for k in ("ORG_ID", "WORKSPACE_ID", "APP_ID"))
        self.up, self.down = {}, Resample(SR, RATE)

    async def __aenter__(self):
        ask = {"interaction_type": "call", **({"version": os.environ["SAMVAAD_VERSION"]} if os.environ.get("SAMVAAD_VERSION") else {})}
        async with httpx.AsyncClient(timeout=30) as web:
            for wait in (5, 10, 15, None):
                r = await web.get(f"{API}/app-runtime/orgs/{self.org}/workspaces/{self.space}/apps/{self.app}/url", params=ask, headers={"X-API-Key": self.key})
                if r.status_code != 429 or wait is None:
                    break
                await asyncio.sleep(wait)
        if r.status_code != 200:
            raise RuntimeError(f"Samvaad {r.status_code}: {r.text[:200]}")
        u = urlsplit(r.json()["url"])
        query = dict(parse_qsl(u.query), user_identifier="tester", user_identifier_type="custom", sample_rate=RATE, interaction_type="call")
        self.ws = await websockets.connect(urlunsplit(u._replace(query=urlencode(query))), max_size=None, open_timeout=25)
        return self

    async def __aexit__(self, *_):
        try:
            await self.tell("client.action.interaction_end")
        except websockets.ConnectionClosed:
            pass
        await self.ws.close()
        self.reader.cancel()
        self.hush.cancel()
        if self.id:
            await self.record()

    def __aiter__(self):
        return self

    async def __anext__(self):
        m = await self.out.get()
        if m is None:
            raise StopAsyncIteration
        return m

    def emit(self, kind, **k):
        self.out.put_nowait(json.dumps(dict(type=kind, **k)))

    async def tell(self, kind, **k):
        await self.ws.send(json.dumps(dict(type=kind, origin="client", timestamp=time.time(), **k)))

    async def send(self, text):
        e = json.loads(text)
        if e["type"] == "input_audio_buffer.append":
            self.hush.cancel()
            try:
                await self.tell("client.media.audio_chunk", audio_base64=base64.b64encode(self.down(base64.b64decode(e["audio"]))).decode(), format="audio/wav", sample_rate=RATE)
            except websockets.ConnectionClosed:
                pass                                                   # the agent hung up; read() has told the tester
        elif e["type"] == "session.update":
            fields = e["session"]["tools"][0]["parameters"]["properties"]
            task = e["session"]["instructions"] + SPOKEN + FORM + "\n".join(f"- {k}: {v['description']}" for k, v in fields.items())
            self.begun, self.reader = time.monotonic(), asyncio.create_task(self.read())
            await self.tell("client.action.interaction_start", agent_variables={"task": task}, initial_language_name="Hindi")
            self.hush = asyncio.create_task(self.silence())

    async def silence(self):
        """A phone line is open from the start, so silence goes out until the caller's own sound begins."""
        t, n = time.monotonic(), 0
        try:
            while True:
                await self.tell("client.media.audio_chunk", audio_base64=base64.b64encode(bytes(2 * RATE // 25)).decode(), format="audio/wav", sample_rate=RATE)
                n += 1
                await asyncio.sleep(max(0, t + n * .04 - time.monotonic()))
        except websockets.ConnectionClosed:
            pass

    async def read(self):
        try:
            async for m in self.ws:
                e = json.loads(m)
                k = e.get("type", "").replace("server.", "")
                self.kinds[k] = self.kinds.get(k, 0) + 1
                if k != "media.audio_chunk":
                    self.when.append([round(time.monotonic() - self.begun, 2), k])
                if k == "system.ping":
                    await self.tell("client.system.pong", event_id=e["event_id"])
                elif k == "action.interaction_connected":
                    self.id, self.connected = e.get("interaction_id"), time.monotonic()
                elif k == "media.audio_chunk":
                    self.sound(base64.b64decode(e.get("audio_base64") or ""), e.get("sample_rate") or RATE)
                elif k == "event.user_interrupt":
                    self.said, self.pause = self.said + 1, None        # what comes next is a new reply
                    self.emit("input_audio_buffer.speech_started")
                elif k == "event.transcription":
                    if e.get("role") == "bot":
                        self.emit("response.output_audio_transcript.delta", delta=e.get("content", "") + " ")
                elif k == "action.interaction_end":
                    break
                elif len(self.odd) < 40 and k not in ("media.text", "media.text_chunk", "event.user_speech_start", "event.user_speech_end"):
                    self.odd.append(json.dumps(e, ensure_ascii=False)[:600])
        except websockets.ConnectionClosed:
            pass
        self.out.put_nowait(None)

    def sound(self, pcm, rate):
        """It sends sound all the time, mostly silence. Only what can be heard is passed on, with the short pauses inside a reply.
        "follows" says that a piece belongs straight after the one before, so that one arriving a little late leaves no hole."""
        now, x = time.monotonic(), np.frombuffer(pcm, "<i2").astype(int)
        self.rates[f"{rate} Hz, {len(x)} samples"] = self.rates.get(f"{rate} Hz, {len(x)} samples", 0) + 1
        heard = len(x) and np.abs(x).max() > QUIET
        if not self.open:                                              # the greeting: wait until it is over, or 8 s if none comes
            if heard:
                self.spoke = now
            if self.connected and (now - self.spoke > .6 if self.spoke else now - self.connected > 8):
                self.open = True
                self.when.append([round(now - self.begun, 2), "caller may speak" + ("" if self.spoke else ", no greeting came")])
                self.emit("session.updated")
            return
        new = self.up.setdefault(rate, Resample(rate, SR))(pcm)
        if heard:
            follows = self.pause is not None
            self.emit("response.output_audio.delta", item_id=f"s{self.said}", follows=follows, delta=base64.b64encode((self.pause or b"") + new).decode())
            self.pause = b""
        elif self.pause is not None:
            self.pause += new
            if len(self.pause) > SR:                                   # half a second: the reply is over
                self.pause = None

    async def record(self):
        """What was saved and what it heard, from Samvaad's record of the call. The record is complete once it holds the end of the call."""
        async with httpx.AsyncClient(timeout=30) as web:
            for wait in (2, 4, 6, 10, 15, 20, None):
                r = await web.get(f"{API}/analytics/v1/{self.org}/{self.space}/{self.app}/traces/{self.id}", headers={"X-API-Key": self.key})
                d = r.json() if r.status_code == 200 else {}
                if any(e["event_type"].endswith("on_end") for e in d.get("lifecycle_events") or []):
                    break
                if wait is None:
                    self.odd.append(f"no record of the call yet, so its saves are missing: {r.status_code} {r.text[:200]}")
                    print(f"{self.id}: {self.odd[-1]}", flush=True)    # the recording is kept; call record() again later
                    return
                await asyncio.sleep(wait)
        for t in d["turns"]:
            for e in t["events"]:
                if e["event_type"] == "ServerASREvent" and not t["is_merged"]:
                    self.heard.append(e["output"]["text"])
                elif e["event_type"] == "ServerToolEvent.save_details":
                    a = (e["input"].get("args") or {}).get("details")
                    try:
                        a = json.loads(a) if isinstance(a, str) else a
                    except ValueError:
                        a = None
                    if isinstance(a, dict):
                        self.late.append(dict(turn=t["turn_id"], saved={k: v if v is None else str(v) for k, v in a.items()}))
                    else:
                        self.odd.append(json.dumps(e, ensure_ascii=False)[:600])

    def report(self):
        seconds = time.monotonic() - self.begun
        rupees = math.ceil(seconds / 60) * RUPEES_A_MINUTE
        return dict(cost=dict(cost_dollars=round(rupees / RUPEES_A_DOLLAR, 5), rupees=rupees, billed_minutes=math.ceil(seconds / 60)), interaction=self.id, events=self.kinds, when=self.when[:200], sound=self.rates, heard=self.heard, other=self.odd)

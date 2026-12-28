"""A full-duplex phone agent made of four Sarvam APIs:
  ears     Saaras v4, live: never closes, also hears the caller while the agent speaks
  listener Sarvam Prism: wait, answer or ignore; and while the agent speaks, stop or carry on
  thinker  Sarvam 105B: saves details and writes the reply; after each reply a second request checks that nothing was missed
  voice    Sarvam's latest TTS model
It takes and sends the same events as a realtime voice API, so live.py can use it like any other agent. The key is read from SARVAM_API_KEY,
the voice model and speaker from SARVAM_TTS_MODEL and SARVAM_TTS_VOICE. For Tamil and Telugu it can have other speakers: SARVAM_TTS_VOICE_TA, SARVAM_TTS_VOICE_TE."""
import asyncio
import base64
import json
import os
import re
import sys
import time

import httpx
import numpy as np
import websockets
from sarvamai import AsyncSarvamAI

EARS = "wss://api.sarvam.ai/speech-to-text-realtime/ws?model=saaras:v4&language_code=auto&stream_type=fast&endpointing=manual"
LISTENER, THINKER = "sarvam-prism", "sarvam-105b-conversations"
RUPEES = dict(ears_minute=.49, listener_token=4e-6, token_in=10e-6, token_cached=.25e-6, token_out=25e-6, voice_char=2e-3)   # before tax
RUPEES_A_DOLLAR = 92.9                                                 # 24 December 2026
SR = 24000
END = .24                                                              # seconds of quiet before the ears are told to finish
ASK_AGAIN = (0, .8, 1.6, 2.6, 4.0)                                     # after "wait", the listener is asked again when the pause has grown to this
SURE = .85                                                             # "ignore" counts only when the listener is this sure: misheard words often get an unsure "ignore"
NUDGE = 6.0                                                            # seconds of silence before the thinker is told about it

SPOKEN = """

How your words are used:
- They are read out by a speech engine. Write only what is to be spoken: no symbols, lists, brackets or emoji.
- Write phone numbers digit by digit with spaces between the digits."""
APART = """
- Text in (brackets) in the caller's messages is a note about the call, not the caller's words."""
SAVE = """The call so far:
{talk}

Saved so far: {saved}

Call save_details with every detail that is new or has changed. If nothing is new, answer with the word none."""
HEARD = dict(hi="\n(Language heard: Hindi. Answer in Hindi, in Devanagari.)", en="\n(Language heard: English. Answer in English.)",
             ta="\n(Language heard: Tamil. Answer in Tamil, in Tamil script.)", te="\n(Language heard: Telugu. Answer in Telugu, in Telugu script.)")   # without this 105B often answers English in Hindi
ROMAN = set("hai hain ho hoon hun tha thi ko ka ki ke se mein nahi nahin haan kya kab kahan kaise kitna kitne mujhe mera meri mere aap aapka chahiye kar karo karna raha rahi wala wali aur lekin phir abhi theek accha acha yeh woh bhi toh jaana dena lena".split())
TURN = dict(type="choice", instructions="A person is on the phone with a voice agent. The person has just stopped making sound. Look at the agent's last words, the person's words and the length of the pause. What should the agent do now?",
            criteria=dict(wait="The person has not finished: the sentence or number is cut off, or they said they are thinking, looking something up or need a moment",
                          answer="The person has finished what they wanted to say to the agent and expects the agent to speak",
                          ignore="The words are meant for someone else near the person, such as a child, a family member or a shopkeeper, and not for the agent"))
BARGE = dict(type="choice", instructions="A voice agent is speaking on the phone and the person makes a sound at the same time. Look at what the agent is saying and at the person's words so far. What should the agent do?",
             criteria=dict(stop="The person is cutting in: they answer, correct, object, ask something or want to say something to the agent",
                           carry_on="It is only a short sign of listening such as haan, hmm, ji or okay, or the words are meant for someone else near the person"))


def voice():
    """The voice model and speaker, from the environment."""
    return [os.environ.get(k) or sys.exit(f"set {k} first") for k in ("SARVAM_TTS_MODEL", "SARVAM_TTS_VOICE")]


def halves(taps=48):
    """Filters that turn 24 kHz into 16 kHz: two output samples for every three that come in."""
    k = np.arange(taps) - taps / 2
    out = []
    for shift in (0, .5):
        h = np.sinc((k - shift) * 2 / 3) * np.hanning(taps + 1)[:taps]
        out.append((h / h.sum())[::-1])
    return out


FILTERS = halves()


SCRIPT = dict(ta="[\u0b80-\u0bff]", te="[\u0c00-\u0c7f]", hi="[\u0900-\u097f]")


def script(text):
    """ta, te or hi if the text has letters of that script, else en."""
    return next((k for k, v in SCRIPT.items() if re.search(v, text)), "en")


def spoken_in(text, label, before):
    """hi, ta, te or en for what the caller just said. A mix counts as the Indian language. One or two words, or only numbers, do not change it."""
    if script(text) in ("ta", "te"):
        return script(text)
    if (label or "")[:2] in ("ta", "te") and len(text.split()) > 2:    # Tamil or Telugu written in Latin letters
        return label[:2]
    words = re.findall(r"[a-z\u0900-\u097f]+", text.lower())
    if re.search("[\u0900-\u097f]", text) or ROMAN & set(words):
        return "hi"
    if len(words) < 3 and before:
        return before
    return "en" if (label or "").startswith("en") else before or "hi"


class Agent:
    def __init__(self, key):
        self.key, self.out, (self.model, self.speaker) = key, asyncio.Queue(), voice()
        self.speakers = {k: os.environ[f"SARVAM_TTS_VOICE_{k.upper()}"] for k in ("ta", "te") if os.environ.get(f"SARVAM_TTS_VOICE_{k.upper()}")}
        self.old, self.before, self.floor, self.loud_run, self.on = np.zeros(47), [], 60.0, 0, False
        self.last_loud = self.onset = self.play_end = self.ended = 0.0
        self.waiting, self.partial, self.heard, self.turns = 0, "", [], []
        self.saved, self.saving, self.reply, self.judging, self.cutting = {}, asyncio.Lock(), None, None, None
        self.language = None
        self.pieces, self.saying, self.sounded, self.nudged, self.taken, self.n = [], None, False, False, "", 0
        self.times = dict(thinker=[], voice=[], ears=[])                  # seconds to the first words, first sound, and last words
        self.used, self.decisions, self.extra, self.t0 = dict(ears=0.0, listener=0, token_in=0, token_cached=0, token_out=0, voice=0), [], set(), time.monotonic()

    # ---- the line to the tester
    async def __aenter__(self):
        self.http = httpx.AsyncClient(timeout=30, limits=httpx.Limits(max_keepalive_connections=20, keepalive_expiry=55))
        self.api = AsyncSarvamAI(api_subscription_key=self.key, httpx_client=self.http)
        self.ears = await websockets.connect(EARS, additional_headers={"api-subscription-key": self.key}, max_size=None, open_timeout=20)
        await asyncio.gather(*(self.http.get("https://api.sarvam.ai/") for _ in range(5)), return_exceptions=True)   # opens the connections, so the first reply is not slower
        self.jobs = [asyncio.create_task(self.listen()), asyncio.create_task(self.clock())]
        return self

    async def __aexit__(self, *_):
        for t in [*self.jobs, self.reply, self.judging, self.cutting, *self.extra]:
            if t:
                t.cancel()
        await self.ears.close()
        await self.http.aclose()

    def __aiter__(self):
        return self

    async def __anext__(self):
        return await self.out.get()

    def emit(self, kind, **k):
        self.out.put_nowait(json.dumps(dict(type=kind, **k)))

    def go(self, job):
        """Starts a side job; a failure is reported and never ends the call."""
        async def safe():
            try:
                return await job
            except Exception as e:
                self.emit("error", error=dict(code=type(e).__name__, message=str(getattr(e, "body", None) or e)[-300:], param=getattr(job, "__name__", "")))
        t = asyncio.create_task(safe())
        self.extra.add(t)
        t.add_done_callback(self.extra.discard)
        return t

    async def send(self, text):
        e = json.loads(text)
        if e["type"] == "session.update":
            self.prompt, self.tool = e["session"]["instructions"], e["session"]["tools"][0]
            self.t0 = time.monotonic()
            self.emit("session.updated")
        elif e["type"] == "input_audio_buffer.append":
            await self.hear(np.frombuffer(base64.b64decode(e["audio"]), "<i2"))

    def report(self):
        u, r = self.used, RUPEES
        parts = dict(ears=u["ears"] / 60 * r["ears_minute"], listener=u["listener"] * r["listener_token"], voice=u["voice"] * r["voice_char"],
                     thinker=(u["token_in"] - u["token_cached"]) * r["token_in"] + u["token_cached"] * r["token_cached"] + u["token_out"] * r["token_out"])
        total = sum(parts.values())
        return dict(cost=dict(cost_dollars=round(total / RUPEES_A_DOLLAR, 5), rupees=round(total, 3), parts={k: round(v, 3) for k, v in parts.items()}, used={k: round(v, 1) for k, v in u.items()}), decisions=self.decisions, times=self.times)

    # ---- ears
    async def hear(self, x):
        now, level = time.monotonic(), float(np.sqrt((x.astype(float) ** 2).mean()))
        self.floor = min(self.floor * 1.01 + .2, max(level, 1.0))
        loud = level > max(150.0, 3.5 * self.floor)
        y = np.concatenate([self.old, x])
        self.old = y[-47:]
        w = np.lib.stride_tricks.sliding_window_view(y, 48)[:len(x)]
        z = np.empty(len(x) * 2 // 3)
        z[0::2], z[1::2] = w[0::3] @ FILTERS[0], w[1::3] @ FILTERS[1]
        pcm = np.clip(z, -32768, 32767).astype("<i2").tobytes()
        if not self.on:
            self.before = (self.before + [pcm])[-8:]
            self.loud_run = self.loud_run + 1 if loud else 0
            if self.loud_run < 2:
                return
            self.on, self.onset, self.last_loud = True, now, now
            self.started()
            await self.ears.send('{"event": "speech_start"}')
            pcm, self.before = b"".join(self.before), []
        elif loud:
            self.last_loud = now
        self.used["ears"] += len(pcm) / 32000
        await self.ears.send(json.dumps(dict(event="audio_input", audio=base64.b64encode(pcm).decode())))
        if now - self.last_loud >= END:
            self.on, self.loud_run = False, 0
            self.waiting += 1
            self.ended = now
            await self.ears.send('{"event": "speech_end"}')

    async def listen(self):
        async for m in self.ears:
            e = json.loads(m)
            k = e.get("event")
            if k == "transcript.partial":
                self.partial = e["text"]
                if self.talking() and not (self.cutting and not self.cutting.done()):
                    self.cutting = self.go(self.cut_in(self.partial))
            elif k == "transcript.final":
                self.waiting, self.partial, text = max(0, self.waiting - 1), "", e["text"].strip()
                self.times["ears"].append((round(self.ended - self.t0, 2), round(time.monotonic() - self.ended, 2)))
                self.language = spoken_in(text, e.get("language"), self.language) if text else self.language
                if text and self.talking():
                    self.go(self.cut_in(text, True))
                elif text:
                    self.heard.append(text)
                    self.consider()
            elif k == "error":
                self.emit("error", error=dict(code=e.get("code"), message=e.get("message"), param="ears"))

    # ---- listener
    async def ask(self, question, **state):
        t = time.monotonic()
        r = await self.api.decisions.create(model=LISTENER, state=state, questions=dict(act=question))
        a, p = r.answers["act"], r.answers["act"].probabilities
        act = max(("wait", "answer"), key=p.get) if a.choice == "ignore" and p["ignore"] < SURE else a.choice
        self.used["listener"] += r.usage.input_tokens
        self.decisions.append(dict(t=round(t - self.t0, 2), took=round(time.monotonic() - t, 3), state=state, choice=a.choice, done=act, p={k: round(v, 3) for k, v in p.items()}))
        return act

    def last_words(self):
        return next((t["content"] for t in reversed(self.turns) if t["role"] == "assistant"), "(nothing yet)")

    def talking(self):
        return self.sounded and time.monotonic() < self.play_end

    def started(self):
        """The caller makes a sound. A reply that is on its way but not yet audible is dropped, and its words wait for the rest of the turn."""
        self.nudged = False
        if self.reply and not self.reply.done() and not self.sounded:
            self.reply.cancel()
            self.emit("response.done", response=dict(id=f"r{self.n}", status="cancelled"))
            self.turns.pop()
            self.heard = [self.taken] if self.taken else []

    def consider(self):
        if self.judging:
            self.judging.cancel()
        self.judging = self.go(self.judge())

    async def judge(self):
        text, draft = " ".join(self.heard), None
        try:
            for pause in ASK_AGAIN:
                await asyncio.sleep(max(0, self.last_loud + pause - time.monotonic()))
                if self.on or self.waiting:
                    return
                draft = draft or self.write(text)                      # the thinker starts at once; its words are only used if the listener says answer
                act = await self.ask(TURN, agent_last_said=self.last_words(), person_said=text, pause_seconds=round(time.monotonic() - self.last_loud, 1))
                if self.on or self.waiting:
                    return
                if act == "answer":
                    mine, draft = draft, None
                    self.answer(text, mine)
                    return
                if act == "ignore":
                    self.heard = []
                    self.turns.append(dict(role="user", content=f"(The caller said to someone else in the room: {text})"))
                    return
        finally:
            if draft:
                draft[1].cancel()

    async def cut_in(self, text, final=False):
        """The caller makes a sound while the agent speaks."""
        long = self.on and time.monotonic() - self.onset > 2 and len(text.split()) > 3
        act = "stop" if long else await self.ask(BARGE, agent_is_saying=self.saying["content"] if self.saying else "", person_said=text)
        if act == "stop" and self.talking():
            self.stop()
        if final and self.talking():
            self.turns.append(dict(role="user", content=f"(While you spoke, the caller said: {text})"))
        elif final:
            self.heard.append(text)
            self.consider()

    async def clock(self):
        while True:
            await asyncio.sleep(.1)
            quiet = time.monotonic() - max(self.play_end, self.last_loud)
            if self.turns and not self.nudged and not self.on and not self.waiting and quiet > NUDGE and (not self.reply or self.reply.done()):
                self.nudged = True
                text = " ".join([*self.heard, f"(The caller has been silent for {NUDGE:.0f} seconds.)"])
                if self.judging:
                    self.judging.cancel()
                self.answer(text, self.write(text))

    # ---- thinker
    def messages(self, *more):
        out = [dict(role="system", content=self.prompt + SPOKEN + APART)]
        for t in [*self.turns, *more]:
            if out[-1]["role"] == t["role"]:
                out[-1]["content"] += "\n" + t["content"]
            else:
                out.append(dict(t))
        return out

    def count(self, usage):
        if usage:
            self.used["token_in"] += usage.prompt_tokens or 0
            self.used["token_out"] += usage.completion_tokens or 0
            self.used["token_cached"] += getattr(getattr(usage, "prompt_tokens_details", None), "cached_tokens", 0) or 0

    def write(self, text):
        """Starts writing the reply. Gives a queue that ends with None, and the job. The queue holds sentences, and details to save as dicts.
        When told to save, 105B calls the tool and says nothing until it has the tool's answer, so it is asked again with that answer."""
        q = asyncio.Queue()

        async def job():
            now, t, first, more = "", time.monotonic(), False, [dict(role="user", content=text + HEARD.get(self.language, ""))]
            try:
                for _ in range(3):
                    calls = {}
                    stream = self.api.chat.completions_v2(model=THINKER, messages=self.messages(more[0]) + more[1:], tools=self.tools(), stream=True, stream_options=dict(include_usage=True), temperature=.3, max_tokens=250)
                    async for c in (await stream if asyncio.iscoroutine(stream) else stream):
                        self.count(getattr(c, "usage", None))
                        if not c.choices:
                            continue
                        for x in c.choices[0].delta.tool_calls or []:
                            call = calls.setdefault(x.index or 0, dict(id="", name="", arguments=""))
                            call["id"] = call["id"] or x.id or ""
                            call["name"] += (x.function.name or "") if x.function else ""
                            call["arguments"] += (x.function.arguments or "") if x.function else ""
                        now += c.choices[0].delta.content or ""
                        if now and not first:
                            first = True
                            self.times["thinker"].append((round(t - self.t0, 2), round(time.monotonic() - t, 2)))
                        while m := re.search(r"(?:[।?!]|(?<!\.)\.)(?=\s)", now):
                            q.put_nowait(now[:m.end()].strip())
                            now = now[m.end():]
                    if now.strip():
                        q.put_nowait(now.strip())
                    for x in calls.values():
                        q.put_nowait(dict(save=x["arguments"], id=x["id"]))
                    if first or not calls:
                        break
                    more.append(dict(role="assistant", content="", tool_calls=[dict(id=x["id"], type="function", function=dict(name=x["name"], arguments=x["arguments"])) for x in calls.values()]))
                    more += [dict(role="tool", tool_call_id=x["id"], content='{"saved": true}') for x in calls.values()]
                if not first:
                    self.emit("error", error=dict(code="empty reply", message="105B gave no words", param="write"))
            finally:
                q.put_nowait(None)
        return q, self.go(job())

    def tools(self):
        return [dict(type="function", function={k: self.tool[k] for k in ("name", "description", "parameters")})]

    def store(self, arguments, call):
        try:
            new = {k: v for k, v in json.loads(arguments).items() if k in self.tool["parameters"]["properties"] and v not in (None, "")}
        except (ValueError, AttributeError):
            return
        if any(self.saved.get(k) != v for k, v in new.items()):
            self.saved.update(new)
            self.emit("response.function_call_arguments.done", call_id=call or "save", name="save_details", arguments=json.dumps(new, ensure_ascii=False))

    async def save(self):
        async with self.saving:
            talk = "\n".join(f'{"agent" if t["role"] == "assistant" else "caller"}: {t["content"]}' for t in self.turns)
            ask = SAVE.format(talk=talk, saved=json.dumps(self.saved, ensure_ascii=False))
            r = await self.api.chat.completions_v2(model=THINKER, messages=[dict(role="system", content=self.prompt), dict(role="user", content=ask)], tools=self.tools(), temperature=.1, max_tokens=400)
            self.count(r.usage)
            for c in r.choices[0].message.tool_calls or []:
                self.store(c.function.arguments, c.id)

    # ---- voice
    def answer(self, text, draft):
        self.heard, self.taken, self.sounded, self.pieces, self.saying, self.n = [], text, False, [], None, self.n + 1
        self.turns.append(dict(role="user", content=text))
        self.emit("response.created", response=dict(id=f"r{self.n}"))
        self.reply = self.go(self.speak(draft, f"r{self.n}"))

    async def sound(self, text, q):
        """One sentence as sound. Quiet at the start is cut, so it does not count as a slow reply."""
        text = re.sub(r"[*_#()\[\]\"“”]", "", text)
        self.used["voice"] += len(text)
        rest, begun, t = b"", False, time.monotonic()
        try:
            async for b in self.api.text_to_speech.convert_stream(text=text, language_code=script(text) + "-IN", model=self.model, speaker=self.speakers.get(self.language, self.speaker), output_audio_codec="linear16", speech_sample_rate=SR, enable_preprocessing=True):
                b = rest + b
                rest = b[len(b) // 2 * 2:]
                x = np.frombuffer(b[:len(b) // 2 * 2], "<i2")
                if not begun:
                    on = np.flatnonzero(np.abs(x.astype(np.int32)) > 250)
                    if not len(on):
                        continue
                    x, begun = x[max(0, on[0] - 480):], True
                    self.times["voice"].append((round(t - self.t0, 2), round(time.monotonic() - t, 2)))
                q.put_nowait(x)
        finally:
            q.put_nowait(None)

    async def speak(self, draft, rid):
        words, job = draft
        line, voices = asyncio.Queue(), []

        async def order():                                             # the next sentence is made while the last one is still being heard
            while (s := await words.get()) is not None:
                if isinstance(s, dict):
                    self.store(s["save"], s["id"])
                    continue
                if not re.search(r"\w", s):                            # only dots or dashes: nothing to say
                    continue
                q = asyncio.Queue()
                voices.append(self.go(self.sound(s, q)))
                line.put_nowait((s, q))
            line.put_nowait(None)
        voices.append(self.go(order()))
        try:
            while (item := await line.get()) is not None:
                s, q = item
                piece = None
                while (x := await q.get()) is not None:
                    now = time.monotonic()
                    start = max(now, self.play_end)
                    if piece is None:
                        piece = [s, start, start]
                        self.pieces.append(piece)
                        if not self.sounded:
                            self.saying = dict(role="assistant", content="")
                            self.turns.append(self.saying)
                        self.sounded = True
                        self.saying["content"] = (self.saying["content"] + " " + s).strip()
                        self.emit("response.output_audio_transcript.delta", item_id=rid, delta=s + " ")
                    self.play_end = piece[2] = start + len(x) / SR
                    self.emit("response.output_audio.delta", item_id=rid, delta=base64.b64encode(x.tobytes()).decode())
            self.emit("response.done", response=dict(id=rid, status="completed"))
            self.go(self.save())
        except asyncio.CancelledError:
            for t in [job, *voices]:
                t.cancel()
            raise

    def stop(self):
        """The caller cut in: the sound stops at once, and the thinker is told only what the caller really heard."""
        now, heard = time.monotonic(), []
        for s, a, b in self.pieces:
            w = s.split()
            heard += w if b <= now else w[:int(len(w) * max(0, now - a) / max(.01, b - a))]
        self.saying["content"] = " ".join(heard) or "..."
        self.turns.append(dict(role="user", content="(You were cut off here; the caller did not hear the rest.)"))
        self.play_end = now
        self.emit("input_audio_buffer.speech_started")
        if self.reply and not self.reply.done():
            self.reply.cancel()
            self.emit("response.done", response=dict(id=f"r{self.n}", status="cancelled"))
        self.go(self.save())

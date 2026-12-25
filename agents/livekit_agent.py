"""Sarvam's own recipe for a voice agent on LiveKit, with the settings of the "complete optimized example" in their guide:
  https://docs.sarvam.ai/api/integration/build-voice-agent-with-live-kit
Saaras v4 listens and decides when the caller's turn is over, Sarvam 105B answers and saves the details, Sarvam's latest TTS model speaks.
Only the ends differ: sound comes from and goes to live.py and not a LiveKit room, and the agent does not speak first.
Needs: pip install "livekit-agents[sarvam]>=1.9.0,<2". The key is read from SARVAM_API_KEY,
the voice model and speaker from SARVAM_TTS_MODEL and SARVAM_TTS_VOICE."""
import asyncio
import base64
import json
import time

import aiohttp
import numpy as np
from livekit import rtc
from livekit.agents import function_tool
from livekit.agents.voice import Agent as Talker, AgentSession, io
from livekit.plugins import sarvam

from sarvam_agent import RUPEES, RUPEES_A_DOLLAR, SPOKEN, SR, THINKER, voice


class Mic(io.AudioInput):
    def __init__(self):
        super().__init__(label="tester")
        self.q, self.down = asyncio.Queue(), rtc.AudioResampler(SR, 16000, num_channels=1)

    def push(self, pcm):
        for f in self.down.push(rtc.AudioFrame(pcm, SR, 1, len(pcm) // 2)):
            self.q.put_nowait(f)

    async def __anext__(self):
        return await self.q.get()


class Speaker(io.AudioOutput):
    """Hands the sound to the tester at once and reports it as played when a phone would have played it. Like a LiveKit room it can pause and go on,
    which LiveKit uses when the caller makes a sound that turns out to be nothing."""

    def __init__(self, tell):
        super().__init__(label="tester", capabilities=io.AudioOutputCapabilities(pause=True), sample_rate=SR)
        self.tell, self.n, self.sound, self.base, self.start, self.paused, self.task = tell, 0, b"", 0.0, 0.0, False, None   # base: seconds played when this stretch began

    def length(self):
        return len(self.sound) / 2 / SR

    def position(self):
        return self.base if self.paused else min(self.length(), self.base + time.monotonic() - self.start)

    def give(self, pcm):
        self.tell("response.output_audio.delta", item_id=f"s{self.n}", delta=base64.b64encode(pcm).decode())

    async def capture_frame(self, frame):
        if self.task and not self.task.done():
            await self.task
        await super().capture_frame(frame)
        now = time.monotonic()
        if not self.sound:
            self.n, self.base, self.start = self.n + 1, 0.0, now
            self.on_playback_started(created_at=time.time())
        elif not self.paused and self.base + now - self.start > self.length():   # the voice came late: the phone was silent for a moment
            self.base, self.start = self.length(), now
        self.sound += bytes(frame.data)
        if not self.paused:
            self.give(bytes(frame.data))

    def flush(self):
        super().flush()
        if self.sound and not (self.task and not self.task.done()):
            self.task = asyncio.create_task(self.play())

    async def play(self):
        while self.paused or self.position() < self.length():
            await asyncio.sleep(.02)
        self.over(False)

    def over(self, cut):
        position, self.sound, self.base = self.position(), b"", 0.0
        self.on_playback_finished(playback_position=position, interrupted=cut)

    def pause(self):
        super().pause()
        if not self.paused:
            self.base, self.paused = self.position(), True
            if self.sound:
                self.tell("input_audio_buffer.speech_started")

    def resume(self):
        super().resume()
        if self.paused:
            self.paused, self.start, self.n = False, time.monotonic(), self.n + 1
            rest = self.sound[int(self.base * SR) * 2:]
            if rest:
                self.give(rest)

    def clear_buffer(self):
        if self.sound:
            if self.task and not self.task.done():
                self.task.cancel()
                self.task = None
            else:
                super().flush()
            if not self.paused:
                self.tell("input_audio_buffer.speech_started")
            self.over(True)


class Words(io.TextOutput):
    """The agent's own running text, for the tester."""

    def __init__(self, tell):
        super().__init__(label="tester", next_in_chain=None)
        self.tell = tell

    async def capture_text(self, text):
        self.tell("response.output_audio_transcript.delta", delta=str(text))

    def flush(self):
        self.tell("response.output_audio_transcript.delta", delta=" ")


class Agent:
    def __init__(self, key):
        self.key, self.out, self.n, self.busy, self.times = key, asyncio.Queue(), 0, False, []

    async def __aenter__(self):
        self.http = aiohttp.ClientSession()
        self.mic, self.speaker = Mic(), Speaker(self.emit)
        self.session = AgentSession(vad=None, turn_handling={"turn_detection": "stt", "endpointing": {"min_delay": 0.2}})
        self.session.input.audio, self.session.output.audio, self.session.output.transcription = self.mic, self.speaker, Words(self.emit)
        self.session.on("agent_state_changed", self.state)
        self.session.on("error", lambda e: self.emit("error", error=dict(code=type(e.source).__name__, message=str(e.error)[-300:], param=None)))
        self.session.on("conversation_item_added", self.said)
        return self

    async def __aexit__(self, *_):
        await self.session.aclose()
        await self.http.close()

    def __aiter__(self):
        return self

    async def __anext__(self):
        return await self.out.get()

    def emit(self, kind, **k):
        self.out.put_nowait(json.dumps(dict(type=kind, **k)))

    def state(self, e):
        """Tells the tester when a reply is being made, so that the caller does not speak too early."""
        if e.new_state == "thinking" and not self.busy:
            self.n, self.busy = self.n + 1, True
            self.emit("response.created", response=dict(id=f"r{self.n}"))
        elif e.new_state != "thinking" and self.busy:
            self.busy = False
            self.emit("response.done", response=dict(id=f"r{self.n}", status="completed"))

    def said(self, e):
        m = getattr(e.item, "metrics", None)
        if m:
            self.times.append({k: round(v, 3) for k, v in dict(m).items() if isinstance(v, float) and v < 1e6})

    async def send(self, text):
        e = json.loads(text)
        if e["type"] == "input_audio_buffer.append":
            self.mic.push(base64.b64decode(e["audio"]))
        elif e["type"] == "session.update":
            tool, (model, speaker) = e["session"]["tools"][0], voice()

            async def save(raw_arguments: dict):
                self.emit("response.function_call_arguments.done", call_id="save", name="save_details", arguments=json.dumps(raw_arguments, ensure_ascii=False))
                return '{"saved": true}'
            talker = Talker(instructions=e["session"]["instructions"] + SPOKEN,
                            tools=[function_tool(save, raw_schema={k: tool[k] for k in ("name", "description", "parameters")})],
                            stt=sarvam.STTRealtime(language="auto", model="saaras:v4", mode="transcribe", stream_type="fast", api_key=self.key, http_session=self.http),
                            llm=sarvam.LLM(model=THINKER, api_key=self.key),
                            tts=sarvam.TTS(target_language_code="hi-IN", model=model, speaker=speaker, speech_sample_rate=SR, api_key=self.key, http_session=self.http))
            await self.session.start(agent=talker)
            self.emit("session.updated")

    def report(self):
        u, r = dict(ears=0.0, token_in=0, token_cached=0, token_out=0, voice=0), RUPEES
        for m in self.session.usage.model_usage:
            u["ears"] += m.audio_duration if m.type == "stt_usage" else 0
            u["voice"] += m.characters_count if m.type == "tts_usage" else 0
            if m.type == "llm_usage":
                u["token_in"], u["token_cached"], u["token_out"] = u["token_in"] + m.input_tokens, u["token_cached"] + m.input_cached_tokens, u["token_out"] + m.output_tokens
        parts = dict(ears=u["ears"] / 60 * r["ears_minute"], voice=u["voice"] * r["voice_char"],
                     thinker=(u["token_in"] - u["token_cached"]) * r["token_in"] + u["token_cached"] * r["token_cached"] + u["token_out"] * r["token_out"])
        total = sum(parts.values())
        return dict(cost=dict(cost_dollars=round(total / RUPEES_A_DOLLAR, 5), rupees=round(total, 3), parts={k: round(v, 3) for k, v in parts.items()}, used={k: round(v, 1) for k, v in u.items()}), times=self.times)

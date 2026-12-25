# VAEIL Indus

Three voice agents built on Sarvam take the same 12 phone calls. The callers speak Hindi, Hinglish and English. They pause, change their mind, cut in, switch language and go quiet.

**[Hear every call](https://e0nia.github.io/vaeil-indus/)**

This builds on [VAEIL](https://github.com/E0NIA/vaeil) (Voice Agent Eval for Indic Languages), our test of live voice agents. It is our project for the Sarvam Year-End Hackathon, December 2026.

## The three agents

| Agent | How it is built | Code |
|---|---|---|
| **Our full-duplex agent** | Saaras v4 listens all the time, even while the agent speaks. Sarvam Prism decides when to wait, answer, ignore, stop or carry on. Sarvam 105B thinks and saves the details. Sarvam's latest TTS model speaks. | [`agents/sarvam_agent.py`](agents/sarvam_agent.py) |
| **Sarvam LiveKit recipe** | The example from [Sarvam's own guide](https://docs.sarvam.ai/api/integration/build-voice-agent-with-live-kit): Saaras v4, Sarvam 105B and Sarvam's latest TTS model | [`agents/livekit_agent.py`](agents/livekit_agent.py) |
| **Samvaad** | Sarvam's hosted voice agent, with its default settings apart from the setup steps below | [`agents/samvaad_agent.py`](agents/samvaad_agent.py) |

## Results, 25 December 2026

One run per call, 12 calls per agent.

| Agent | Calls passed | Median reply | Slowest reply | Details saved right | Rules kept | Caller's language | Spoke into a mid-sentence pause | Asked a silent caller | Cost a minute, before tax |
|---|---|---|---|---|---|---|---|---|---|
| Our full-duplex agent * | 6 of 12 | 0.77 s | 6.6 s | 37 of 39 | 18 of 26 | 10 of 12 | 5 of 11 | 4 of 4 | ₹1.1 |
| Sarvam LiveKit recipe | 6 of 12 | 1.88 s | 2.9 s | 32 of 39 | 21 of 26 | 10 of 12 | 5 of 5 | 0 of 3 | ₹1.4 |
| Samvaad | 3 of 12 | 1.08 s | 2.6 s | 25 of 39 | 18 of 26 | 12 of 12 | 9 of 9 | 2 of 2 | ₹5.2 |

\* Recorded before a bug fix. In 13 turns it sent back an empty reply and the caller waited about six seconds. The code here has the fix, but it has not taken these calls again yet.

On the same 12 calls, the four agents in VAEIL (Gemini Live, Gemini Live Duplex, GPT-Realtime and Grok Voice) passed 6 to 8.

A call passes when every saved detail and every rule is right. Language is scored separately. Reply time runs from the caller's last word to the agent's first sound, and includes the internet trip from India.

## What we learned about building on Sarvam

- **Prism is fast enough to manage turns.** It answered in about 0.09 seconds during the calls. With it, our agent stayed quiet in 6 of 11 mid-sentence pauses. The other two spoke into every one.
- **Tell 105B which language you heard.** When its instructions mentioned Hindi, it often answered English callers in Hindi. Adding "Language heard: English" to the caller's message fixed it in our small test.
- **Offer 105B the tool its instructions mention.** When told to save details without being given the tool, it sent back nothing at all.
- **Give Samvaad a greeting.** With an empty one, it connected but heard nothing in our test call.
- **Check Samvaad's silence setting.** By default it asks a quiet caller once and hangs up right after.

## What comes next

Today's 12 callers come from VAEIL and speak with Maya 2 voices. The plan is to make a new set of callers with Sarvam's own models:

1. **Write:** six situations in 10 Indian languages and English, 66 callers in all, written with Sarvam 105B.
2. **Speak:** every line spoken by Sarvam's latest TTS model, some with street noise or a phone line.
3. **Check:** Saaras writes down each line, and lines it cannot follow are made again.
4. **Test:** the three agents take all the calls, starting with the fixed version of ours.

Saaras may find Sarvam's own voices easy to understand, so results on the 12 older callers will be shown separately.

## Run it

You need Python 3.11 or newer, ffmpeg, a Sarvam key and an OpenRouter key. OpenRouter is used only for the test itself: an AI picks the caller's next recorded line, and Claude Sonnet 5.6 judges the calls.

```
pip install -r requirements.txt
export OPENROUTER_API_KEY=...
export SARVAM_API_KEY=...
export SARVAM_TTS_MODEL=...      # a Sarvam text-to-speech model
export SARVAM_TTS_VOICE=...      # one of its speakers
python eval/live.py --only 16a --models sarvam --out my_run
python eval/score.py --out my_run
```

`--models` takes `sarvam`, `livekit` and `samvaad`. Without `--only`, all 12 callers phone in. Use `--at-once 2` to stay inside Sarvam's limits.

<details><summary>Setting up Samvaad</summary>

1. Make an agent whose instructions are only `{{task}}`, with a text variable `task`. Each call sends its own instructions.
2. Give it a short greeting, such as "Hello?".
3. Add a tool `save_details` with one text field, `details`. It receives a JSON object. The tool can call any address that answers, because the tester reads the saves from Samvaad's own record of the call.
4. Turn off background sound, and commit a version.
5. Set `SAMVAAD_API_KEY`, `SAMVAAD_ORG_ID`, `SAMVAAD_WORKSPACE_ID`, `SAMVAAD_APP_ID` and `SAMVAAD_VERSION`.

</details>

| Folder | What is in it |
|---|---|
| `agents/` | The three Sarvam agents |
| `callers/` | The 12 callers: recorded lines, words and English meaning |
| `eval/` | The tester, the scoring, the instructions and the right answers |
| `results/` | Transcript, saved details and scores of all 36 calls |
| `docs/` | [The website](https://e0nia.github.io/vaeil-indus/) and the 36 recordings |

## What is new, and what came before

- **From VAEIL, made before 25 December:** the 12 callers, the tester, the scoring and the page design.
- **New for this hackathon:** the three Sarvam agents, the 36 calls, their scores and the findings above.

## Limits

- One run per call. Small gaps between agents may not repeat.
- We used lines from some of these callers while looking for bugs in our own agent.
- Samvaad is set up a little differently. It greets before the caller speaks, and it saves all details through one text field, which may cost it some saves.
- Our agent and the LiveKit recipe were judged three times. For Samvaad, only the five calls that rest on the judge got three votes. In the other seven, the saved form was already wrong.
- No person has checked the judge or the Hindi scripts yet. English lines for the agents are machine translated.
- No background noise in these calls.
- Business facts, prices, medicine and farming advice are made up. Do not follow them.

VAEIL's full set of 2,952 calls, and the way it is made, stay private, so that nobody can train on near copies and top the test.

Licences and credits: [CREDITS.md](CREDITS.md)

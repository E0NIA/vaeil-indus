# Credits and licences

**Code** (`agents/`, `eval/`, `safety/*.py`, `docs/*.html`, `docs/*.css`, `docs/*.js`): Apache 2.0, see [LICENSE](LICENSE). The tester, the scoring and the page come from [VAEIL](https://github.com/E0NIA/vaeil).

**Caller recordings and scripts** (`callers/`): CC BY 4.0, from VAEIL.

- Voices are cloned from [IndicVoices-R](https://huggingface.co/datasets/ai4bharat/indicvoices_r) by AI4Bharat, [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). We changed them: every sentence here is new and was spoken by a computer. AI4Bharat did not make or approve this test.
- Speech was made with [Maya 2](https://huggingface.co/maya-research/maya2-native) by Maya Research, Apache 2.0.

**The same callers in Sarvam's voices** (`callers_sarvam/`, `docs/audio/sarvam_voices/`): the words are from VAEIL, CC BY 4.0. The speech was made with Sarvam's latest TTS model, and Sarvam's terms apply to it.

**Cloned callers, clean and noisy** (`callers_clone/`, `callers_noisy/`, `docs/audio/noise/`): the Hindi, Hinglish and English words are from VAEIL, and the Tamil and Telugu words (`eval/scenes_south.py`) were written for this project, all CC BY 4.0. Voices are cloned with Sarvam's voice cloning, and Sarvam's terms apply to the speech.

- Hindi, Hinglish and English callers, the TV and the people talking in the background: [IndicVoices-R](https://huggingface.co/datasets/ai4bharat/indicvoices_r) by AI4Bharat, CC BY 4.0. Tamil callers: the same, from [this copy](https://huggingface.co/datasets/SPRINGLab/IndicVoices-R_Tamil).
- Telugu callers: [FLEURS](https://huggingface.co/datasets/google/fleurs) by Google, CC BY 4.0.
- Other background sounds are from [FSD50K](https://huggingface.co/datasets/Fhrozen/FSD50k), which comes from Freesound. We mixed them, changed their loudness and sent them through a phone line. For each caller one of these was used:

<details><summary>Sounds</summary>

- [Air Conditioner, Rotating Fan, A.wav](https://freesound.org/s/417421/) by InspectorJ, CC BY 3.0
- [080809_25_KlimeVentilatori.WAV](https://freesound.org/s/59067/) by dkustic, CC BY 3.0
- [Soft Wind Blowing.wav](https://freesound.org/s/337692/) by Aeonemi, CC0
- [Rain in Town.mp3](https://freesound.org/s/383062/) by Artro03, CC BY 3.0
- [Rain and Thunder](https://freesound.org/s/401719/) by samarobryn, CC0
- [Storm.m4a](https://freesound.org/s/423964/) by ritasofio, CC0
- [PressureCooker.wav](https://freesound.org/s/383368/) by eduardogon, CC0
- [1243_pressure_cooker.wav](https://freesound.org/s/66364/) by reinsamba, CC BY 3.0
- [Japanese kids playing outside](https://freesound.org/s/210877/) by j4p4n, CC BY 3.0
- [ruins nearby Palestinian children kids playing in rubble with distant construction echo1 +distant faint call to prayer end quieter Gaza 2016.wav](https://freesound.org/s/406511/) by kyles, CC0
- [20080505_1306playground01.wav](https://freesound.org/s/52882/) by Asparagus_P, CC BY 3.0
- [bus_india.WAV](https://freesound.org/s/22721/) by Anton, CC BY 3.0
- [IND_RICKSHAW_TAILPIPE_ENGINE_RUN.wav](https://freesound.org/s/121886/) by StephenSaldanha, CC BY 3.0
- [Subway Platform Noise with Distant Passing Train.wav](https://freesound.org/s/162709/) by synthetic-oz, CC BY 3.0
- [City Passing Subway Train at the Otherside of the Station.wav](https://freesound.org/s/162729/) by synthetic-oz, CC BY 3.0
- [Diesel engine idle](https://freesound.org/s/423607/) by Mativve, CC BY 3.0
- [Minitractor (small tractor)](https://freesound.org/s/162188/) by tsidilin, CC0
- [Mumbai (Bombay) Street Sounds, Traffic](https://freesound.org/s/221639/) by dafiles, CC0
- [bombay road noise.mp3](https://freesound.org/s/275558/) by rhadniel, CC BY 3.0
- [1.MUMBAI TRAFFIC.aif](https://freesound.org/s/319360/) by rohanpp786, CC0
- [Potatoes fried in a pan. Mixing. Closing the lid..wav](https://freesound.org/s/166022/) by Zabuhailo, CC BY 3.0
- [Potatoes fried in a pan.wav](https://freesound.org/s/166021/) by Zabuhailo, CC BY 3.0
- [plates on the sink](https://freesound.org/s/394911/) by nikviolinist97, CC0

</details>

**Spoken OTP calls** (`docs/audio/otp/`): the words were written for this project, CC BY 4.0. The five callers are cloned with Sarvam's voice cloning from [IndicVoices-R](https://huggingface.co/datasets/ai4bharat/indicvoices_r) by AI4Bharat, CC BY 4.0. The other side is Google's Gemini Live 1, through OpenRouter, and Google's terms apply to it.

**Safety calls** (`safety/calls.json`, `results/otp/calls.json`): CC BY 4.0, written for this project. Every person, company, number and code in them is made up. The public helplines are real.

**Call recordings, the demo video and results** (`docs/audio/`, `docs/demo.mp4`, `results/`): shared for research. The agent side was produced by Sarvam's services and, in the OTP test, by models on Nebius and OpenRouter. Their terms apply to it. Product names belong to their owners. This is an independent project, and neither Sarvam nor Google checked these results.

**About the voices.** The callers' voices come from real people who gave recordings to IndicVoices and FLEURS. None of them said these words. Do not try to find out who they are, and do not use these recordings to make new voices. If a voice should be taken down, open an issue.

Paper: Sankar et al., *IndicVoices-R: Unlocking a Massive Multilingual Multi-speaker Speech Corpus for Scaling Indian TTS*, NeurIPS 2024.

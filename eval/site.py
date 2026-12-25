"""Builds docs/data.js, the data behind the website, from results/.   python eval/site.py"""
import glob
import json
import os

from live import ROOT
from scenes import SCENES
from score import passed

TEST = {"01a": "Hindi fractions", "03a": "Phone number in pieces", "15a": "Changes the order", "16a": "Cuts in to correct", "27a": "Stumbles mid-sentence", "29a": "Talks to someone else", "31a": "Goes silent",
        "31b": "Goes silent, older caller", "35a": "Asks for repeats", "45a": "Switches language", "56a": "Fake bank officer", "77b": "Spray dose safety"}
LANG = {"hi": "Hindi", "en": "English", "hx": "Hinglish"}
VOICE = {"clean": "Clear", "mood": "Strong mood", "pron": "Unclear pronunciation", "all": "Whisper, unclear"}
scores = json.load(open(os.path.join(ROOT, "results", "scores.json"), encoding="utf-8"))
scenes, calls = [], {}
for s in SCENES:
    cid, voice = s["id"].rsplit("_", 1)
    scenes.append(dict(id=cid, area=s["area"], test=TEST[cid[:3]], lang="Hindi, then English" if cid == "45a_hi" else LANG[cid[-2:]], voice=VOICE[voice], prompt=s["prompt"], fields=s["fields"], right=s["right"], rules=s["rules"] + s["code_rules"]))
scenes.sort(key=lambda s: s["id"] != "27a_hi")                         # the page opens on this caller
for f in sorted(glob.glob(os.path.join(ROOT, "results", "*_*_*.json"))):
    r = json.load(open(f, encoding="utf-8"))
    k = f"{r['call']}_{r['agent']}"
    j = scores[k]
    calls[k] = dict(sec=r["seconds"], final=r["final"], ok=passed(j), details=j["details"], rules=j["rules"] + j["code"], language=j["language"], why=j["why"], ttfa=j["ttfa"], delay=j["delay"], pauses=j["pauses"], stop=j["stop"], asked=j["asked"],
                    cost=j["cost"], talk=[[t["who"][0], t["start"], t["end"], t["text"], t["english"], t.get("how") == "side_talk"] for t in r["talk"]])
open(os.path.join(ROOT, "docs", "data.js"), "w", encoding="utf-8").write("const DATA = " + json.dumps(dict(scenes=scenes, calls=calls), ensure_ascii=False) + ";\n")
print(len(scenes), "callers,", len(calls), "calls")

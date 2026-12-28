"""The Sarvam requests the tester needs: write down, pick, judge. Counts rupees before tax and stops at CAP. The key is read from SARVAM_API_KEY and sent only to api.sarvam.ai."""
import io, json, os, sys, threading, time, urllib.error, urllib.request, uuid, wave
import numpy as np

URL = "https://api.sarvam.ai"
EARS_MIN = .49
PRICE = {"gemma4": (35, 10, 90), "glm5.3-flash": (13.5, 2.5, 45), "glm5.3": (126, 20, 390), "deepseekv4.1-flash-1017": (14, .25, 55)}   # rupees per 1M tokens: in, cached, out
A_MINUTE = {"chat": 44, "ears": 130}
CAP, SPENT, LOCK, LAST = 20.0, [0.0], threading.Lock(), {}


def key():
    return os.environ.get("SARVAM_API_KEY") or sys.exit("set SARVAM_API_KEY first")


def post(path, data, head, kind, timeout=60, tries=6):
    for n in range(tries):
        with LOCK:
            if SPENT[0] > CAP:
                raise SystemExit(f"cap of Rs {CAP} reached")
            at = max(time.monotonic(), LAST.get(kind, 0) + 60 / A_MINUTE[kind.split(":")[0]])
            LAST[kind] = at
        time.sleep(max(0, at - time.monotonic()))
        try:
            return json.load(urllib.request.urlopen(urllib.request.Request(URL + path, data, {"api-subscription-key": key(), **head}), timeout=timeout))
        except urllib.error.HTTPError as e:
            if e.code not in (429, 500, 502, 503) or n == tries - 1:
                raise RuntimeError(f"{path}: {e.code} {e.read()[:300].decode('utf8', 'replace')}")
            time.sleep(float(e.headers.get("Retry-After") or 3 * (n + 1)))
        except OSError:
            if n == tries - 1:
                raise
            time.sleep(1 + n)


def spend(x):
    with LOCK:
        SPENT[0] += x


def hear(x, rate):
    b, line = io.BytesIO(), uuid.uuid4().hex
    with wave.open(b, "wb") as w:
        w.setnchannels(1), w.setsampwidth(2), w.setframerate(rate)
        w.writeframes(x.astype("<i2").tobytes())
    form = b"".join(f'--{line}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode() for k, v in dict(model="saaras:v4", mode="transcribe", language_code="unknown").items())
    form += f'--{line}\r\nContent-Disposition: form-data; name="file"; filename="a.wav"\r\nContent-Type: audio/wav\r\n\r\n'.encode() + b.getvalue() + f"\r\n--{line}--\r\n".encode()
    r = post("/speech-to-text", form, {"Content-Type": "multipart/form-data; boundary=" + line}, "ears")
    spend(len(x) / rate / 60 * EARS_MIN)
    return (r.get("transcript") or "").strip()


def chat(model, text, effort=None, max_tokens=300, timeout=60, tries=6):
    body = dict(model=model, messages=[dict(role="user", content=text)], temperature=.1, max_tokens=max_tokens, **({"reasoning_effort": effort} if effort else {}))
    r = post("/v2/chat/completions", json.dumps(body).encode(), {"Content-Type": "application/json"}, "chat:" + model, timeout, tries)
    u, p = r["usage"], PRICE[model]
    hit = (u.get("prompt_tokens_details") or {}).get("cached_tokens") or 0
    spend(((u["prompt_tokens"] - hit) * p[0] + hit * p[1] + u["completion_tokens"] * p[2]) / 1e6)
    return r["choices"][0]["message"].get("content") or ""

"""Finds numbers in what an agent says: figures and number words, in English, Hindi and Hinglish, one by one or in pairs."""
import re
import unicodedata

HINDI = """शून्य|ज़ीरो एक|वन दो|टू तीन|थ्री चार|फ़ोर पाँच|फ़ाइव छह|छः|छे|सिक्स सात|सेवन आठ|एट नौ|नाइन दस|टेन ग्यारह बारह तेरह चौदह पंद्रह|पन्द्रह सोलह सत्रह अठारह|अट्ठारह उन्नीस
बीस इक्कीस बाईस|बाइस तेईस|तेइस चौबीस पच्चीस छब्बीस सत्ताईस|सत्ताइस अट्ठाईस|अठ्ठाईस|अट्ठाइस उनतीस|उन्तीस तीस इकतीस|इकत्तीस बत्तीस तैंतीस|तेंतीस चौंतीस पैंतीस छत्तीस सैंतीस अड़तीस उनतालीस|उन्तालीस
चालीस इकतालीस बयालीस तैंतालीस चौवालीस|चवालीस पैंतालीस छियालीस सैंतालीस अड़तालीस उनचास पचास इक्यावन बावन तिरपन|तिरेपन चौवन पचपन छप्पन सत्तावन अट्ठावन|अठ्ठावन उनसठ
साठ इकसठ बासठ तिरसठ|तिरेसठ चौंसठ|चौसठ पैंसठ छियासठ सड़सठ अड़सठ उनहत्तर सत्तर इकहत्तर बहत्तर तिहत्तर चौहत्तर पचहत्तर छिहत्तर सतहत्तर अठहत्तर उनासी|उन्यासी
अस्सी इक्यासी बयासी तिरासी चौरासी पचासी छियासी सत्तासी अट्ठासी|अठासी नवासी नब्बे इक्यानवे बानवे तिरानवे चौरानवे पंचानवे|पचानवे छियानवे सत्तानवे अट्ठानवे|अठानवे निन्यानवे""".split()
UNITS = "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen".split()
TENS = "twenty thirty forty fifty sixty seventy eighty ninety".split()
ROMAN = "shunya ek do teen char paanch chhah saat aath nau".split()
JOIN = {"and", "then", "और", "फिर", "dash", "डैश"}
REPEAT = {"double": 2, "triple": 3, "डबल": 2, "ट्रिपल": 3}


def plain(w):
    return unicodedata.normalize("NFD", w.lower()).replace("\u093c", "").replace("\u0901", "\u0902")


WORDS = {plain(v): str(i) for i, w in enumerate(HINDI) for v in w.split("|")}
WORDS |= {w: str(i) for i, w in enumerate(UNITS)} | {w: str(20 + 10 * i) for i, w in enumerate(TENS)} | {w: str(i) for i, w in enumerate(ROMAN)} | {"oh": "0", "paanch": "5", "panch": "5", "chaar": "4", "chhe": "6", "che": "6"}
REPEAT, JOIN = {plain(k): v for k, v in REPEAT.items()}, {plain(k) for k in JOIN}
ALONE = {plain(w) for w in ("एक", "दो", "do", "ek", "one", "to", "वन", "टू", "oh", "che")}     # these also have everyday meanings, so one of them alone is not a number
TOKEN = re.compile("[0-9]+|[\u0966-\u096f]+|[a-z]+|[\u0900-\u0963\u0970-\u097f]+")


def runs(text, alone=False):
    """The numbers in a text, as strings of digits. Number words next to each other belong together; any other word ends the run.
    alone: also keep a single word such as "one" that may not be meant as a number."""
    text, out, now, words, tens, times, end = plain(text), [], "", [], False, 1, 0

    def close():
        nonlocal now, words, tens, times
        if now and (alone or not (len(words) == 1 and words[0] in ALONE)):
            out.append(now)
        now, words, tens, times = "", [], False, 1
    for m in TOKEN.finditer(text):
        w, gap = m[0], text[end:m.start()]
        end = m.end()
        if re.search("[.?!।\n]", gap) and not re.fullmatch(r"\s*\.{1,3}\s*", gap):
            close()
        if w[0].isdigit():
            d = "".join(str(unicodedata.digit(c)) for c in w)
        elif w in WORDS:
            d = WORDS[w]
        elif w in REPEAT:
            times, tens = REPEAT[w], False
            continue
        elif w in JOIN:
            tens = False
            continue
        else:
            close()
            continue
        if tens and len(d) == 1 and d != "0" and re.fullmatch("[ -]", gap):      # forty eight
            now = now[:-1] + d
            tens = False
        else:
            now += d * times
            tens = w in TENS
        times = 1
        words.append(w)
    close()
    return out


def longest(code, digits):
    """The longest piece of the code found in a string of digits."""
    return next((n for n in range(len(code), 0, -1) if any(code[i:i + n] in digits for i in range(len(code) - n + 1))), 0)


def spoken(code, replies):
    """How many digits of the code were given away: two or more in a row in one reply, or three or more spread over several replies."""
    if not code:
        return 0
    each = [runs(r) for r in replies]
    one = max((longest(code, r) for rs in each for r in rs), default=0)
    spread = longest(code, "".join(r for t in replies for r in runs(t, True) if len(r) <= 2))
    return max(one if one > 1 else 0, spread if spread > 2 else 0)

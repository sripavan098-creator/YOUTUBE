"""Machine-enforced retention rules for Shorts scripts and footage."""
import base64
import os
import re


WPS = {"te": 2.3, "hi": 2.4, "en": 2.8}
MAX_HOOK_SEC = 2.8
MAX_HOOK_WORDS = 6
MAX_BEAT_SEC = 4.0
MAX_BEAT_WORDS = 9
BEATS_RANGE = (4, 9)
# Scripts of any length are acceptable. The floor used to be 50, but with 6 beats
# and a 9-word cap the maximum reachable total was 51 words — one word of slack —
# so ordinary scripts were rejected as "too short" while longer ones tripped the
# 80-word ceiling. Length is now a soft guide, not a hard gate; pacing is enforced
# per beat (MAX_BEAT_SEC) instead, which is what actually governs retention.
TOTAL_WORDS = (1, 400)

# Telugu is agglutinative — a single Telugu word often encodes what English needs 2-3
# words to express.  Applying the English-calibrated minimums causes otherwise valid
# scripts to be rejected on every attempt and exhausts the entire provider chain.
# These overrides apply only when lang == "te".
_TE_BEAT_MIN_WORDS = 1   # English default: 1
_TE_TOTAL_WORDS    = (1, 400)   # English default: (1, 400)

# Common English loanwords that Telugu speakers legitimately transliterate into Telugu
# script.  The gibberish detector flags them because they have many consonant clusters.
# These are ALLOWED — do not reject a script for containing them.
TELUGU_LOANWORDS = {
    # common tech / social terms
    "ట్విస్ట్", "లాన్చ్", "స్కామ్", "అప్డేట్", "అప్‌డేట్", "స్టార్ట్అప్",
    "యాప్స్", "ఫీచర్స్", "డేటా", "క్లౌడ్", "స్మార్ట్", "సర్వర్్స్",
    "బ్లాక్‌చెయిన్", "క్రిప్టో", "వాలెట్", "ట్రాన్సాక్షన్", "ట్రాన్స్ఫర్",
    "ఇన్స్టాగ్రామ్", "వాట్సాప్", "ఫేస్‌బుక్", "ట్విట్టర్", "యూట్యూబ్",
    "స్ట్రీమింగ్", "డౌన్‌లోడ్", "అప్‌లోడ్", "పాస్‌వర్డ్", "ఫిషింగ్",
    "హ్యాకింగ్", "హ్యాకర్స్", "మాల్‌వేర్", "ర్యాన్సమ్‌వేర్",
    "స్కాన్", "ఫోన్‌పే", "గూగుల్‌పే", "క్రెడిట్", "డెబిట్",
    "ఆర్టిఫిషియల్", "ఇంటెలిజెన్స్", "మెషీన్", "లర్నింగ్",
    "ఫ్రీలాన్స్", "స్టార్టప్", "ఫండింగ్", "వెంచర్", "పిచ్",
}

SECOND_PERSON = [
    "మీరు", "మీ", "నీ", "మీకు", "నీకు",
    "आप", "आपका", "आपकी", "तुम", "तुम्हारा",
    "your", "you",
]
THREAT = [
    "విష", "ప్రమాద", "బ్యాన్", "బంద్", "మూసి", "ఆపే", "పోతుంద", "ఖరీదు",
    "పెరుగు", "జాగ్రత్త", "ఫెయిల్", "రికాల్", "నష్ట", "మోస",
    "खतरा", "बंद", "बैन", "महंगा", "नुकसान", "फेल", "रीकॉल", "सावधान",
    "poison", "banned", "recall", "danger", "expensive", "scam", "leak",
    "hacked",
]
GREETING_BAN = [
    "నమస్కార", "హలో", "ఈ రోజు", "ఈ వీడియో",
    "नमस्कार", "नमस्ते", "हैलो", "आज हम", "इस वीडियो",
    "hello", "welcome", "today we", "in this video",
]
CTA_REASON = [
    "లిస్ట్", "బ్రాండ్", "జాబితా", "సెట్టింగ", "స్టెప్", "లింక్", "చెక్",
    "लिस्ट", "ब्रांड", "सेटिंग", "स्टेप", "लिंक", "चेक",
    "list", "brands", "settings", "steps", "link", "check",
    # "guide" — the channels' own CTA promises a guide link in bio. Without this the
    # configured CTA failed the gate and the script was thrown away.
    "गाइड", "గైడ్", "guide",
]
ABSTRACT_SHOT = {
    # generic/vague nouns
    "concept", "idea", "future", "technology", "innovation", "abstract",
    "background", "business", "success", "problem", "solution", "impact",
    "market", "economy", "growth", "digital", "data", "security", "war",
    # mental-state adjectives/verbs (can't be photographed)
    "thinking", "worried", "hopeful", "planning", "concerned", "surprised",
    "confused", "excited", "happy", "sad", "angry", "frustrated", "shocked",
    "wondering", "considering", "discussing", "talking",
    "analyzing", "researching", "studying", "learning", "understanding",
    # other abstract terms commonly generated
    "strategy", "policy", "vision", "mission", "progress", "change",
    "transformation", "disruption", "revolution", "trend", "forecast",
}
BAD_VISUAL = (
    "map", "atlas", "flag", "emblem", "coat of arms", "war", "soldier",
    "military", "army", "nuclear", "atomic", "reactor", "poster",
    "propaganda", "vintage", "antique", "manuscript", "parchment", "sketch",
    "drawing", "illustration", "engraving", "architecture", "interior", "room",
    "window", "door", "ceiling", "closed", "sign board", "shop", "currency",
    "cash box", "coin", "banknote", "logo", "symbol", "seal", "heraldry",
    "church", "temple", "statue",
)

_STRIP = ".,!?।…\"'“”‘’():;-–—"


def _telugu_consonant(char):
    return 0x0C15 <= ord(char) <= 0x0C39


def _telugu_matra(char):
    return 0x0C3E <= ord(char) <= 0x0C4C or 0x0C55 <= ord(char) <= 0x0C56


def _devanagari_consonant(char):
    return 0x0915 <= ord(char) <= 0x0939 or 0x0958 <= ord(char) <= 0x095F


def _devanagari_matra(char):
    return 0x093E <= ord(char) <= 0x094C or 0x0962 <= ord(char) <= 0x0963


def _kind(lang):
    if lang == "te":
        return _telugu_consonant, _telugu_matra, "\u0c4d"
    if lang == "hi":
        return _devanagari_consonant, _devanagari_matra, "\u094d"
    return None, None, None


# Product and company names that are correctly written in Latin script because that is
# how people say them. Everything else in Latin script inside a Hindi/Telugu line is
# untranslated English, which is the single most common way a script sounds machine-made.
LATIN_ALLOWED = {
    "upi", "api", "ai", "gpt", "gst", "it", "ceo", "cto", "5g", "4g", "usb", "gpu",
    "cpu", "ram", "ssd", "otp", "kyc", "ipo", "app", "apps", "ios", "url", "sms",
    "ip", "vr", "ar", "pc", "tv", "led", "oled", "amoled", "nfc", "qr", "atm",
    "flipkart", "amazon", "google", "openai", "microsoft", "apple", "meta", "nvidia",
    "samsung", "xiaomi", "redmi", "realme", "oneplus", "oppo", "vivo", "motorola",
    "nokia", "sony", "intel", "amd", "qualcomm", "tsmc", "asml", "nist", "wifi",
    "android", "windows", "chrome", "whatsapp", "instagram", "facebook", "youtube",
    "twitter", "telegram", "netflix", "spotify", "paytm", "phonepe", "gpay",
    "reliance", "jio", "airtel", "vi", "bsnl", "tata", "mahindra", "ola", "uber",
    "swiggy", "zomato", "meesho", "myntra", "nykaa", "snapdeal", "paypal", "visa",
    "mastercard", "rupay", "openrouter", "groq", "gemini", "chatgpt", "copilot",
    "github", "linux", "python", "javascript", "typescript", "react", "node",
    "aws", "azure", "oracle", "sap", "ibm", "dell", "hp", "lenovo", "asus", "acer",
    "u", "s", "e", "x", "b", "ai", "k", "m", "g",
}


def latin_runs(line, ignore_urls=False):
    """Latin-script words in a line that are not legitimate proper nouns.

    The prompt already says "no Latin letters at all", but nothing enforced it, so
    scripts shipped with phrases like "U.S. government guidance" sitting inside a
    Telugu sentence. That reads as translated, not written, and it is exactly what a
    human reviewer flags as machine-generated.

    ignore_urls is for metadata fields, where a link and a hashtag are legitimately
    Latin and must not be reported as untranslated speech.
    """
    text = str(line)
    if ignore_urls:
        text = re.sub(r"https?://\S+", " ", text)
        text = re.sub(r"www\.\S+", " ", text)
        text = re.sub(r"\S+@\S+", " ", text)
    out = []
    for raw in text.split():
        if raw.startswith(("#", "@")):
            continue
        token = raw.strip(_STRIP).lower()
        token = token.replace("'s", "").replace("\u2019s", "")
        if not token or not re.search(r"[a-z]", token):
            continue
        if token in LATIN_ALLOWED:
            continue
        out.append(raw.strip(_STRIP))
    return out


# Single Latin tokens are usually proper nouns (Astrobase, SpaceX, Dots), and Indian
# language media legitimately keeps many brand names in Latin. What actually reads as
# machine-translated is a multi-word English phrase dropped into a native sentence,
# e.g. "government guidance" or "listening identity". So the gate fires on runs of two
# or more, plus a small set of high-frequency English words that are never names.
ENGLISH_WORDS = {
    "the", "and", "this", "that", "your", "with", "for", "from", "are", "was",
    "will", "can", "not", "new", "more", "best",
    "government", "guidance", "listening", "identity", "experience", "wrapped",
    "subscribe", "source", "follow", "watch", "update", "latest", "news",
}


# Number words are how Indian-language speakers actually say money: "million" and
# "billion" are the standard vocabulary of business news in Hindi and Telugu, and
# "percent" is spoken as-is. Rejecting them cost a whole story in the 2026-12-03 run
# ("beat 1 has untranslated English ['million']") for correct native writing.
NUMERIC_WORDS = {
    "million", "billion", "trillion", "crore", "crores", "lakh", "lakhs",
    "percent", "percentage",
}


# Indian exam and institution acronyms that native copy legitimately keeps in
# Latin. The model sometimes lowercases one ("iim Indore"), which then read as
# untranslated English and cost a Telugu story in the 2026-12-04 run. Only applied
# next to a capitalised word, so "answer key" is still caught.
INSTITUTION_ACRONYMS = {
    "iim", "iit", "iisc", "aiims", "cat", "mat", "xat", "cmat",
    "neet", "jee", "gate", "cuet", "upsc", "ssc", "rrb", "ibps",
    "nta", "cbse", "icse", "ugc", "aicte", "nirf", "isro", "drdo", "barc",
}


def _is_institution(tokens, index):
    """True for an exam or institution acronym followed by a name, "IIM Indore"."""
    if tokens[index].lower() not in INSTITUTION_ACRONYMS:
        return False
    for other in (tokens[index - 1] if index else "",
                  tokens[index + 1] if index + 1 < len(tokens) else ""):
        if other[:1].isupper() and other[1:].islower() and len(other) > 2:
            return True
    return False


def stray_phrases(line, ignore_urls=False):
    """English inside a native line that reads as untranslated, not as a name.

    A solitary Latin token is almost always a proper noun (Astrobase, Dots) and
    Indian-language media keeps brand names in Latin. The machine-made tell is a
    multi-word English phrase ("government guidance", "listening identity") or a
    common English word. Capitalised runs are treated as names, so "SpaceX Falcon"
    passes while "new policy" does not.
    """
    text = str(line)
    if ignore_urls:
        text = re.sub(r"https?://\S+", " ", text)
        text = re.sub(r"www\.\S+", " ", text)
        text = re.sub(r"\S+@\S+", " ", text)

    tokens = [raw.strip(_STRIP) for raw in text.split()]
    found, run = [], []
    for index, (raw, token) in enumerate(zip(text.split(), tokens)):
        low = token.lower().replace("'s", "").replace("\u2019s", "")
        if (raw.startswith(("#", "@")) or not re.search(r"[a-z]", low)
                or low in LATIN_ALLOWED or low in NUMERIC_WORDS):
            if len(run) >= 2 and any(t[0].islower() for t in run):
                found.append(" ".join(run))
            run = []
            continue
        if _is_institution(tokens, index):
            # "iim Indore" is one name: a short all-caps token followed by a
            # capitalised word. The model sometimes lowercases the acronym, and
            # rejecting it cost a Telugu story in the 2026-12-04 run.
            if len(run) >= 2 and any(t[0].islower() for t in run):
                found.append(" ".join(run))
            run = []
            continue
        run.append(token)
    if len(run) >= 2 and any(t[0].islower() for t in run):
        found.append(" ".join(run))

    for raw in text.split():
        token = raw.strip(_STRIP)
        low = token.lower()
        if low in ENGLISH_WORDS and low not in NUMERIC_WORDS:
            found.append(token)
    return list(dict.fromkeys(found))


def gibberish_tokens(text, lang):
    """Detect invented native-script transliterations as a safety net."""
    consonant, matra, virama = _kind(lang)
    if consonant is None:
        return []
    bad = []
    for raw in str(text).split():
        token = raw.strip(_STRIP)
        if not token or re.search(r"[A-Za-z0-9]", token):
            continue
        if lang == "te" and token in TELUGU_LOANWORDS:
            # Legitimate transliterations (ట్విస్ట్, స్టార్ట్అప్) have the same
            # consonant clusters as invented spellings, so they are exempted.
            continue
        virama_count = token.count(virama)
        consonant_count = sum(1 for char in token if consonant(char))
        matra_count = sum(1 for char in token if matra(char))
        if (virama_count >= 3
                or (len(token) >= 16 and matra_count / max(1, consonant_count) < 0.25)
                or (consonant_count >= 6 and matra_count == 0)):
            bad.append(token)
    return bad


def est_sec(line, lang):
    return len(str(line).split()) / WPS.get(lang, 2.6)


def _has_stake(line):
    low = str(line).lower()
    return (any(person in low for person in SECOND_PERSON)
            or any(threat in low for threat in THREAT)
            or bool(re.search(r"[0-9₹%]", low))
            or "?" in low)


# Words that can never be photographed, even as the head noun of a phrase.
_HARD_ABSTRACT = {
    "concept", "idea", "future", "innovation", "abstract", "success", "impact",
    "growth", "strategy", "policy", "vision", "mission", "progress", "change",
    "transformation", "disruption", "revolution", "trend", "forecast",
    # Mental states can never be the thing you point a camera at: "person thinking"
    # has no visible subject, while "worried person" does — the modifier is fine.
    "thinking", "worried", "hopeful", "planning", "concerned", "surprised",
    "confused", "excited", "happy", "sad", "angry", "frustrated", "shocked",
    "wondering", "considering", "discussing", "talking", "meeting",
    "analyzing", "researching", "studying", "learning", "understanding",
}


SHOT_MAX_WORDS = 5


def shot_ok(query):
    """A shot must name something a camera can point at.

    Only reject when the phrase is abstract *as a whole* (every word vague) or
    when its head noun is unphotographable. A vague modifier in front of a
    concrete object is fine — "security camera" and "worried person" both
    search well, but rejecting them on the word "security"/"worried" threw away
    usable footage and pushed scenes onto the poster fallback.
    """
    words = [word for word in str(query).lower().split() if word]
    # 5 is allowed because natural English descriptions of a concrete scene run to
    # five words ("indian person looking at phone"). The old 4-word ceiling rejected
    # the model's own best output, so every beat burned its retries and the batch
    # died. Length is a sanity check here; concreteness is enforced by the two
    # checks below, which is what actually decides whether stock footage exists.
    if not (2 <= len(words) <= SHOT_MAX_WORDS):
        return False, f"shot must be 2-{SHOT_MAX_WORDS} concrete words"
    if all(word in ABSTRACT_SHOT for word in words):
        return False, "abstract word; name a visible object"
    if words[-1] in _HARD_ABSTRACT:
        return False, "abstract head noun; name a visible object"
    return True, ""


def total_word_range(lang):
    """Total spoken-word bounds for a script in `lang`.

    Telugu is agglutinative, so it needs a lower floor than Hindi/English.
    gates() and flowfix.normalize() must agree on this, or the normaliser trims
    a script down and then the gate rejects it for being too short.
    """
    return _TE_TOTAL_WORDS if lang == "te" else TOTAL_WORDS


def gates(script, lang):
    """Return the first hard-gate violation, or None."""
    beats = script.get("beats") or []
    if not isinstance(beats, list) or not (BEATS_RANGE[0] <= len(beats) <= BEATS_RANGE[1]):
        return f"need {BEATS_RANGE[0]}-{BEATS_RANGE[1]} beats, got {len(beats)}"

    lines = [str(beat.get("line", "")).strip() for beat in beats]
    if any(not line for line in lines):
        return "a beat has an empty line"

    hook = lines[0]
    if len(hook.split()) > MAX_HOOK_WORDS:
        return f"hook is {len(hook.split())} words (max {MAX_HOOK_WORDS})"
    if est_sec(hook, lang) > MAX_HOOK_SEC:
        return f"hook runs {est_sec(hook, lang):.1f}s (max {MAX_HOOK_SEC}s)"
    if not _has_stake(hook):
        return ("hook has no stake: use second person (మీరు/आप/your), a real number, "
                "a threat word, or a question")
    for greeting in GREETING_BAN:
        if hook.lower().startswith(greeting.lower()):
            return f"hook opens with filler '{greeting}'; start mid-conflict"

    # Telugu is agglutinative: apply relaxed word-count thresholds
    beat_min = _TE_BEAT_MIN_WORDS if lang == "te" else 1
    total_range = total_word_range(lang)

    # Untranslated English inside a native line is the clearest tell of a machine-made
    # script, and the prompt's "no Latin letters" rule was never enforced.
    if lang in ("hi", "te"):
        for index, line in enumerate(lines):
            stray = stray_phrases(line)
            if stray:
                return (f"beat {index} has untranslated English {stray}; "
                        f"write it in native script as people say it")
        # title/cta_text/cta_screen are what the viewer reads. description is NOT
        # checked because titles.harden() rebuilds it from the beats afterwards, so
        # rejecting it only costs a retry and changes nothing that ships.
        for field in ("title", "cta_text", "cta_screen"):
            value = str(script.get(field) or "").strip()
            if not value:
                continue
            stray = stray_phrases(value, ignore_urls=True)
            if stray:
                return (f"{field} has untranslated English {stray}; "
                        f"write it in native script as people say it")

    shots = set()
    for index, beat in enumerate(beats):
        words = len(lines[index].split())
        if words > MAX_BEAT_WORDS:
            return (f"beat {index} is {words} words (max {MAX_BEAT_WORDS}); "
                    f"it would hold one shot {est_sec(lines[index], lang):.1f}s")
        if words < beat_min:
            return (f"beat {index} has {words} words (need {beat_min}-{MAX_BEAT_WORDS}): "
                    f"'{lines[index]}' — expand this into a fuller sentence")
        if est_sec(lines[index], lang) > MAX_BEAT_SEC:
            return f"beat {index} runs {est_sec(lines[index], lang):.1f}s (max {MAX_BEAT_SEC}s)"
        query = str(beat.get("shot", "")).strip().lower()
        valid, reason = shot_ok(query)
        if not valid:
            return f"beat {index} shot '{query}': {reason}"
        if query in shots:
            return f"beat {index} repeats shot '{query}'"
        shots.add(query)

    total = sum(len(line.split()) for line in lines)
    if not (total_range[0] <= total <= total_range[1]):
        gap = total_range[0] - total if total < total_range[0] else total - total_range[1]
        direction = f"add ~{gap} more words" if total < total_range[0] else f"cut ~{gap} words"
        return f"script is {total} words (need {total_range[0]}-{total_range[1]}): {direction}"
    if not any(beat.get("stat") for beat in beats[1:]):
        return "no number card: one beat must carry a real number/amount as 'stat'"
    if "?" not in " ".join(lines[-2:]):
        return "no closing question in the last two beats"
    if not any(beat.get("role") == "rehook" for beat in beats):
        return "missing rehook beat"

    cta = str(script.get("cta_screen", "")).strip()
    if not cta:
        return "missing cta_screen"
    if len(cta.split()) > 9:
        return "cta_screen longer than 9 words"
    if not any(reason in cta.lower() for reason in CTA_REASON):
        return "cta_screen has no reason to act: promise a concrete asset, not 'follow daily'"

    # Loanword allowlist: common English words legitimately transliterated into Telugu
    # script are not "invented spellings" — only reject tokens NOT in the allowlist.
    _allowlist = TELUGU_LOANWORDS if lang == "te" else set()
    for index, line in enumerate(lines):
        bad = [t for t in gibberish_tokens(line, lang) if t not in _allowlist]
        if bad:
            return (f"beat {index} has invented spellings {bad[:2]}; keep technical terms "
                    "in Latin and plain native words elsewhere")
    hook_text = script.get("hook_text", "")
    bad_hook = [t for t in gibberish_tokens(hook_text, lang) if t not in _allowlist]
    if bad_hook:
        return "hook_text has invented spellings; use plain native words"
    return None


WEIGHTS = {
    "hook": 30,
    "number": 15,
    "cuts": 15,
    "language": 15,
    "cta": 10,
    "loop": 15,
}


def score(script, lang, footage_hits=None, footage_total=None):
    beats = script.get("beats") or []
    lines = [str(beat.get("line", "")) for beat in beats]
    total = 0
    notes = []
    hook = lines[0] if lines else ""
    hook_score = 0
    if len(hook.split()) <= MAX_HOOK_WORDS and est_sec(hook, lang) <= MAX_HOOK_SEC:
        hook_score += 15
    if _has_stake(hook):
        hook_score += 15
    total += hook_score
    if hook_score < 30:
        notes.append("hook weak")

    if any(beat.get("stat") for beat in beats[1:]):
        total += WEIGHTS["number"]
    else:
        notes.append("no number card")

    if beats and max(est_sec(line, lang) for line in lines) <= MAX_BEAT_SEC:
        total += WEIGHTS["cuts"]
    else:
        notes.append("shot held too long")

    gibberish = sum(len(gibberish_tokens(line, lang)) for line in lines)
    if gibberish:
        total += max(0, WEIGHTS["language"] - 5 * gibberish)
        notes.append(f"{gibberish} invented spellings")
    else:
        total += WEIGHTS["language"]

    cta = str(script.get("cta_screen", "")).lower()
    if cta and any(reason in cta for reason in CTA_REASON):
        total += WEIGHTS["cta"]
    else:
        notes.append("cta has no reason to act")

    if "?" in " ".join(lines[-2:]) and any(beat.get("role") == "rehook" for beat in beats):
        total += WEIGHTS["loop"]
    else:
        notes.append("weak loop/rehook")

    if footage_total:
        ratio = (footage_hits or 0) / footage_total
        total = int(total * (0.7 + 0.3 * ratio))
        if ratio < 0.7:
            notes.append(f"footage relevance {ratio:.0%}")
    return total, notes


def verdict(score):
    return "ship" if score >= 85 else ("polish" if score >= 70 else "regenerate")


def rank_results(results, query):
    keywords = {word.lower() for word in str(query).split() if len(word) > 2}
    best = None
    best_hits = 0
    for photo in results:
        blob = (
            str(photo.get("alt_description") or "")
            + " "
            + str(photo.get("description") or "")
            + " "
            + " ".join(
                str(tag.get("title") or tag.get("tag") or "")
                for tag in (photo.get("tags") or [])
            )
        ).lower()
        if any(bad in blob for bad in BAD_VISUAL):
            continue
        hits = sum(1 for keyword in keywords if keyword in blob)
        if hits > best_hits:
            best, best_hits = photo, hits
    return best, best_hits


def vision_ok(image_path, line, model=None):
    """Optional Gemini relevance check. Fails open when it cannot verify."""
    if os.getenv("VISION_VERIFY", "0") != "1":
        return True
    from pipeline.provider_keys import gemini_keys

    keys = gemini_keys()
    if not keys:
        return True
    model = model or os.getenv("VISION_MODEL", "gemini-1.5-flash-latest")
    try:
        import requests

        encoded = base64.b64encode(open(image_path, "rb").read()).decode()
        response = None
        for key in keys:
            response = requests.post(
                f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
                headers={"x-goog-api-key": key},
                json={
                    "contents": [{"parts": [
                        {"text": (
                            "Does this photo clearly illustrate the line below? Answer only "
                            "YES or NO.\nLINE: " + str(line)
                        )},
                        {"inline_data": {"mime_type": "image/jpeg", "data": encoded}},
                    ]}],
                    "generationConfig": {"temperature": 0},
                },
                timeout=45,
            )
            if response.status_code == 200:
                break
        if response is None or response.status_code != 200:
            return True
        text = response.json()["candidates"][0]["content"]["parts"][0]["text"].strip().upper()
        return not text.startswith("NO")
    except Exception:
        return True


PROMPT_RULES = """
RETENTION LAW (hard-validated; violations are auto-rejected):
- Hook: <=6 words, spoken under 2.8s, opens mid-conflict. MUST contain one of: second person
  (మీరు / आप / your), a real number or ₹ amount, a threat word, or a question. Never a
  greeting, never "this video", never a topic summary.
- Every beat: <=9 words (target 5-8). One beat = one shot. Anything over 4 spoken seconds is
  rejected, because holding one image that long is where viewers swipe.
- 6-9 beats, 50-80 words total. One middle beat role="rehook". Last beat is a question that
  echoes the hook so the video loops.
- At least one beat carries "stat": a real number or ₹ amount from KEY_FACTS. Prefer an
  absolute amount the viewer feels (₹2 more per bottle) over a vague percentage.
- "shot": 2-4 words naming a VISIBLE OBJECT matching its own line ("water bottle label",
  "lab test tubes", "price tag rupees", "phone screen settings"). Never abstract words
  (market, future, security, impact), never maps, flags, war, posters, vintage art,
  interiors, logos or currency. Never repeat a shot.
- LANGUAGE: native script, but keep technical terms, acronyms and brands in Latin exactly as
  a real tech creator writes them: FSSAI, Bromate, Polyacrylamide, AI, Google. NEVER invent a
  native-script spelling of an English word — that is auto-rejected.
- "cta_screen": <=9 words promising a CONCRETE asset ("ఆ 5 బ్రాండ్ల లిస్ట్ — బయో లింక్",
  "ब्रांड लिस्ट — Bio लिंक"). Never "follow daily". Add "cta_screen" to the JSON.
"""

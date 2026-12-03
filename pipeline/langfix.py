"""Language integrity: repair transliterations, judge nativeness, and verify audio."""
import difflib
import json
import os
import pathlib
import re


STRIP = ".,!?।…\"'“”‘’():;-–—"
SEED = [
    "FSSAI", "Bromate", "Polyacrylamide", "AI", "Google", "Amazon",
    "Microsoft", "OpenAI", "WhatsApp", "Instagram", "YouTube", "Facebook",
    "Nvidia", "Apple", "Samsung", "Tesla", "RBI", "SEBI", "TRAI", "UPI",
    "Aadhaar", "GPU", "CPU", "API", "Bisleri", "Aquafina", "Kinley",
]
KEEP = {
    "మీరు", "మీ", "మీకు", "నీ", "నీకు", "నీరు", "ధర", "ధరలు",
    "పెరుగుతుంది", "అసలు", "కానీ", "ఇప్పుడు", "చూడండి", "జాగ్రత్త",
    "తెలుసా", "ఎందుకు", "ఏమిటి", "విషం", "డబ్బు", "కంపెనీ",
    "आप", "आपका", "आपकी", "आपके", "आपको", "आपने", "आपसे", "आपका", "तुम",
    "पानी", "कीमत", "बढ़", "असली", "लेकिन",
    "अभी", "देखो", "सावधान", "पता", "क्यों", "क्या", "पैसा", "कंपनी",
    "नहीं", "है", "और", "यह", "वो", "हो", "हैं", "था", "थी", "थे",
    "में", "से", "को", "का", "की", "के", "पर", "भी", "कुछ", "सब",
    "మీరు", "మీ", "మీకు", "మీది", "మీలో", "మీరే",
}

TE_C = dict(zip(
    "కఖగఘఙచఛజఝఞటఠడఢణతథదధనపఫబభమయరలవళశషసహఱ",
    ["ka", "kha", "ga", "gha", "na", "ca", "cha", "ja", "jha", "na",
     "ta", "tha", "da", "dha", "na", "ta", "tha", "da", "dha", "na",
     "pa", "pha", "ba", "bha", "ma", "ya", "ra", "la", "va", "la",
     "sha", "sha", "sa", "ha", "ra"],
))
TE_M = {
    "ా": "a", "ి": "i", "ీ": "i", "ు": "u", "ూ": "u", "ృ": "r",
    "ె": "e", "ే": "e", "ై": "ai", "ొ": "o", "ో": "o", "ౌ": "au",
    "ం": "m", "ః": "h",
}
TE_V = "\u0c4d"

DV_C = dict(zip(
    "कखगघङचछजझञटठडढणतथदधनपफबभमयरलवळशषसह",
    ["ka", "kha", "ga", "gha", "na", "ca", "cha", "ja", "jha", "na",
     "ta", "tha", "da", "dha", "na", "ta", "tha", "da", "dha", "na",
     "pa", "pha", "ba", "bha", "ma", "ya", "ra", "la", "va", "la",
     "sha", "sha", "sa", "ha"],
))
DV_M = {
    "ा": "a", "ि": "i", "ी": "i", "ु": "u", "ू": "u", "ृ": "r",
    "े": "e", "ै": "ai", "ो": "o", "ौ": "au", "ं": "m", "ः": "h", "ँ": "n",
}
DV_V = "\u094d"


def to_latin(token, lang):
    consonants, matras, virama = (
        (TE_C, TE_M, TE_V) if lang == "te" else (DV_C, DV_M, DV_V)
    )
    output = []
    index = 0
    while index < len(token):
        char = token[index]
        if char in consonants:
            base = consonants[char]
            next_char = token[index + 1] if index + 1 < len(token) else ""
            if next_char == virama:
                output.append(base[:-1])
                index += 2
                continue
            if next_char in matras:
                output.append(base[:-1] + matras[next_char])
                index += 2
                continue
            output.append(base)
            index += 1
            continue
        output.append(matras.get(char, ""))
        index += 1
    return "".join(output)


MIN_SKELETON = 3


def _ratio(a, b):
    return difflib.SequenceMatcher(None, a, b).ratio()


def _skeleton(text):
    return re.sub(r"[^a-z]", "", re.sub(r"[aeiou]", "", text.lower()))


def glossary(story):
    text = str(story.get("title", "")) + " " + str(story.get("body", ""))
    terms = set(SEED)
    terms.update(re.findall(r"\b[A-Z][A-Za-z0-9]{2,}\b", text))
    terms.update(re.findall(r"\b[A-Z]{2,6}\b", text))
    return sorted(term for term in terms if len(term) >= 3)


# A repair needs either a near-exact consonant skeleton or a strong direct match.
# A loose fuzzy score is not evidence: it maps correct native loanwords onto
# unrelated English words, which is what the 2026-12-04 run shipped:
#   स्टार्टअप (startup)  -> Starship  (skeleton 0.73)
#   స్టైల్   (style)    -> Pastel    (skeleton 0.86)
#   होल्डिंग्स (holdings) -> Looms     (skeleton 0.67)
# Genuine transliterations of a brand or name keep the same consonants in the same
# order, so their skeleton ratio is 1.00 (अस्ट्रोबेस/Astrobase, ग्रीड/Greed,
# మీనాక్షి/Meenakshi). The false ones land between 0.67 and 0.86, which is the gap
# this threshold sits in.
SKELETON_EXACT = 0.95
DIRECT_STRONG = 0.85


def repair_line(line, lang, terms):
    if lang not in ("te", "hi"):
        return line, []
    output = []
    fixes = []
    for raw in str(line).split():
        token = raw.strip(STRIP)
        if (not token or token in KEEP or re.search(r"[A-Za-z0-9]", token)
                or len(token) < 4):
            output.append(raw)
            continue
        latin = to_latin(token, lang)
        # A two-consonant skeleton is not evidence of anything: stripping vowels makes
        # "pake" and "Peak" identical. Only compare skeletons once they are long
        # enough to be distinctive, which is what this branch exists to catch.
        if len(_skeleton(latin)) < MIN_SKELETON or len(token) < 4:
            output.append(raw)
            continue
        best = None
        best_score = 0.0
        best_direct = 0.0
        best_skel = 0.0
        latin_skel = _skeleton(latin)
        for term in terms:
            direct = _ratio(latin.lower(), term.lower())
            term_skel = _skeleton(term)
            skel = 0.0
            if len(latin_skel) >= MIN_SKELETON and len(term_skel) >= MIN_SKELETON:
                skel = _ratio(latin_skel, term_skel)
            score = max(direct, skel)
            if score > best_score:
                best, best_score = term, score
                best_direct, best_skel = direct, skel
        if best and (best_skel >= SKELETON_EXACT or best_direct >= DIRECT_STRONG):
            output.append(raw.replace(token, best))
            fixes.append((token, best, round(best_score, 2)))
        else:
            output.append(raw)
    return " ".join(output), fixes


def repair_script(script, lang, story):
    terms = glossary(story)
    all_fixes = []
    for beat in script.get("beats", []):
        beat["line"], fixes = repair_line(beat.get("line", ""), lang, terms)
        all_fixes.extend(fixes)
    script["hook_text"], fixes = repair_line(script.get("hook_text", ""), lang, terms)
    all_fixes.extend(fixes)
    if all_fixes:
        script["script"] = " ".join(beat["line"] for beat in script["beats"])
        print(f"  langfix repaired {len(all_fixes)}: {all_fixes[:3]}", flush=True)
    return script


def judge(script, lang, model=None):
    """Native-speaker pass for Telugu and Hindi. Applies fixes only if retention gates pass."""
    if os.getenv("NATIVE_JUDGE", "0") != "1" or lang not in ("te", "hi"):
        return script
    from pipeline.provider_keys import gemini_keys

    keys = gemini_keys()
    if not keys:
        return script
    model = model or os.getenv("VISION_MODEL", "gemini-2.5-flash")
    lines = [beat["line"] for beat in script.get("beats", [])]
    name = "Telugu" if lang == "te" else "Hindi"
    prompt = (
        f"You are a native {name} speaker and Shorts editor. Below are spoken lines. "
        f"Find words that are NOT real {name} words or phrasing that sounds translated/robotic. "
        "Rewrite ONLY broken lines, keeping the same meaning and at most the same word count, "
        "and keep technical terms in Latin. "
        'Return JSON {"lines": [...same count...]}.\n\n'
        + json.dumps(lines, ensure_ascii=False)
    )
    try:
        import requests

        response = None
        for key in keys:
            response = requests.post(
                f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
                headers={"x-goog-api-key": key},
                json={
                    "contents": [{"parts": [{"text": prompt}]}],
                    "generationConfig": {
                        "responseMimeType": "application/json",
                        "temperature": 0.2,
                    },
                },
                timeout=60,
            )
            if response.status_code == 200:
                break
        if response.status_code != 200:
            return script
        payload = response.json()["candidates"][0]["content"]["parts"][0]["text"]
        new_lines = json.loads(payload).get("lines", [])
        if len(new_lines) != len(lines):
            return script
        candidate = json.loads(json.dumps(script))
        for beat, line in zip(candidate["beats"], new_lines):
            beat["line"] = str(line).strip()
        from pipeline import retention

        if retention.gates(candidate, lang) is None:
            candidate["script"] = " ".join(beat["line"] for beat in candidate["beats"])
            print("  native judge applied", flush=True)
            return candidate
        print("  native judge rejected by gates", flush=True)
    except Exception as error:
        print(f"  native judge skipped ({str(error)[:50]})", flush=True)
    return script


def _cer(actual, expected):
    actual = re.sub(r"\s+", " ", actual).strip()
    expected = re.sub(r"\s+", " ", expected).strip()
    if not actual or not expected:
        return 1.0
    previous = list(range(len(expected) + 1))
    for i, actual_char in enumerate(actual, 1):
        current = [i]
        for j, expected_char in enumerate(expected, 1):
            current.append(min(
                previous[j] + 1,
                current[j - 1] + 1,
                previous[j - 1] + (actual_char != expected_char),
            ))
        previous = current
    return previous[-1] / max(len(actual), len(expected))


def audio_gate(mp3, script_text, lang):
    """Optional Whisper round-trip for the final rendered voice."""
    if os.getenv("ASR_GATE", "0") != "1":
        return None, None
    from pipeline.provider_keys import groq_keys

    keys = groq_keys()
    if not keys:
        return None, None
    try:
        import requests

        response = None
        for model in ("whisper-large-v3-turbo", "whisper-large-v3"):
            for key_index, key in enumerate(keys):
                with open(mp3, "rb") as audio_file:
                    response = requests.post(
                        "https://api.groq.com/openai/v1/audio/transcriptions",
                        headers={"Authorization": f"Bearer {key}"},
                        files={"file": (pathlib.Path(mp3).name, audio_file, "audio/mpeg")},
                        data={"model": model, "language": lang, "response_format": "json"},
                        timeout=120,
                    )
                if response.status_code == 200:
                    heard = response.json().get("text", "")
                    cer = _cer(script_text, heard)
                    tag = "OK" if cer <= 0.22 else "BAD"
                    if key_index:
                        print("  Groq backup key succeeded", flush=True)
                    print(f"  audio CER {cer:.2f} [{tag}] via {model}", flush=True)
                    return cer, heard
                if key_index + 1 < len(keys):
                    print("  Groq ASR key failed, trying backup key...", flush=True)
        print(f"  ASR gate skipped ({response.status_code})", flush=True)
    except Exception as error:
        print(f"  ASR gate skipped ({str(error)[:50]})", flush=True)
    return None, None

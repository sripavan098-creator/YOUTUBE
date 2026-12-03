"""Two-stage script writing.

Stage 1 (propose_angles): cheap, English. Three distinct takes per story plus the facts
the source actually supports. The editor picks a take on Telegram.
Stage 2 (write_script): only for the picked take, once per channel. Writes natively in
the channel's language as timed BEATS (one spoken line + one stock-footage query each),
validates the result against retention rules, and retries with the exact failure reason.
"""
import json
import os
import random
import re
import pathlib
import time

import requests
from openai import APIStatusError, OpenAI

from pipeline import retention as R
from pipeline import langfix as L
from pipeline.provider_keys import gemini_keys, groq_keys

ROOT = pathlib.Path(__file__).resolve().parent.parent

# Script constraints are shared by the prompt, validator, and render retry.
HOOK_MAX_WORDS = R.MAX_HOOK_WORDS
HOOK_MAX_SECONDS = R.MAX_HOOK_SEC
HOOK_CARD_MIN_WORDS = 2
HOOK_CARD_MAX_WORDS = 5
BEAT_MIN_WORDS = 1
BEAT_MAX_WORDS = R.MAX_BEAT_WORDS
MIN_BEATS = R.BEATS_RANGE[0]
MAX_BEATS = R.BEATS_RANGE[1]
SCRIPT_MIN_WORDS = R.TOTAL_WORDS[0]
SCRIPT_MAX_WORDS = R.TOTAL_WORDS[1]
STORY_FORMATS = {"explainer", "list", "versus", "timeline"}

# ---------------------------------------------------------------- stage 1: angles

SYS_ANGLES = """You are the head of content for an Indian tech Shorts channel with 10M subscribers.
Your job: turn a dry tech story into 3 DISTINCT angles that make a viewer's thumb stop.

VIRAL HOOK FORMULA: The hook must do ONE of these things in its first sentence:
  A) Make the viewer scared they're LOSING something (money, job, privacy, speed)
  B) Make them feel they know a SECRET others don't
  C) Hit them with a NUMBER so specific it demands an explanation
  D) Ask a YES/NO question they don't know the answer to
  E) Flip a belief they've held for years
  F) Create FOMO with a real deadline

For the SOURCE story, propose 3 DISTINCT angles. Each must:
1. Use a DIFFERENT viral formula from the list above
2. Have a concrete hook_idea that works as a spoken first sentence under 10 words
3. Use only facts traceable to the SOURCE — never invent stakes, quotes or outcomes
4. Target an Indian viewer's daily life (UPI, Jio, WhatsApp, Android, job, money)

THUMBNAIL TEXT: Each angle's hook_idea should ALSO work as 2-5 words on a thumbnail.
Think: would this make someone stop scrolling if they saw it on a black background?

Strong examples:
  ✓ "Your Aadhaar was just accessed 4 times today" (stake, specific, personal)
  ✓ "This free app saved me ₹18,000 last month" (secret + number)
  ✓ "ChatGPT will kill THIS type of job by December" (countdown + threat)
  ✓ "India's biggest startup just went broke — here's the sign you missed" (contrarian)

Weak angles to avoid:
  ✗ "Big news in AI" — no personal stake
  ✗ Repeating the headline
  ✗ Manufactured danger not in the source
  ✗ Passive framing ("it has been announced that...")

Return STRICT JSON:
{"angles": [
  {"angle_id": "A",
   "take": "one line, <=14 words, the unique PERSONAL claim of this angle",
   "hook_idea": "the single most scroll-stopping FIRST SENTENCE in English — spoken, punchy, personal, <=10 words",
   "hook_archetype": "stake | secret | number | question | contrarian | countdown",
   "thumbnail_text": "2-5 bold words that work on a thumbnail for this angle",
   "key_facts": ["3-5 short facts that appear in the SOURCE. No outside facts."]},
  {"angle_id": "B", ...}, {"angle_id": "C", ...}
]}
If a TRENDING_SEARCH line is given, people in India are searching that term right now:
make at least one angle that uses it naturally. Never force it when it does not fit.
Facts must be traceable to the SOURCE text. If the source is thin, use fewer facts.
Return ONLY raw JSON. No markdown, no code fences."""

# ---------------------------------------------------------------- stage 2: script

SYS_WRITE = """You are a {lang_name} YouTuber who makes useful, engaging Shorts. Viewers decide quickly
whether to stay, so open with a specific, factual reason to care rather than manufactured
shock or urgency.

You THINK in {lang_name}. You never translate from English. You speak like a friend
explaining something genuinely interesting to another person.

Channel: "{brand}". Audience: {audience}.
Editorial identity: {editorial_identity}

STORY STRUCTURE:
Build one clear claim, support it with three distinct facts from the source, then explain
what those facts mean. The payoff must answer the question raised by the hook. Do not invent
stakes, force shock, or repeat the same point to fill time.

LANGUAGE (the most important rule):
{style}
Every line must be written ONLY in the native script. No Latin letters at all. Product and
company names are written the way people say them, in native script.

Return STRICT JSON:
{{
 "title": "<=60 chars, native script, a curiosity gap or a concrete stake, never a summary.
           If a TRENDING_SEARCH is given and fits, include it the way people type it.",
 "claim": "the video's single, concise, source-backed claim",
 "supporting_facts": ["three distinct concise facts from KEY_FACTS that support the claim"],
 "hook_text": "{hook_card_min_words}-{hook_card_max_words} native words shown huge on screen",
 "story_format": "explainer | list | versus | timeline",
 "cta_text": "a brief, topic-specific native-language question or invitation to share an experience",
 "cta_screen": "<=9 words, concrete asset plus channel follow reason",
 "beats": [{{"line": "one spoken sentence", "shot": "2-3 English words for a photo search",
            "role": "hook | fact | rehook | payoff | loop",
            "mood": "shock | urgent | excited | curious | calm | serious (how it is SPOKEN)",
            "slam": "optional: ONE word from the line, thrown huge on screen",
            "stat": "optional: a number or 2-word claim from the line to show as a big card, e.g. \u20b91,500"}}],
 "search_terms": ["6-8 phrases people really type into YouTube search for this topic: 3-4 in the native script, 3-4 in English"],
 "emphasis": ["up to 8 single words copied exactly from the lines that deserve color"],
 "description": "YouTube description — 5 lines in native script:\n   Line 1: hook + main keyword (most important for SEO, 100-120 chars)\n   Line 2: 2-3 supporting keywords naturally embedded in a sentence\n   Line 3: a direct question to drive comments\n   Line 4: source/credit line in English (URL)\n   Line 5: channel CTA + subscribe nudge in native script",
 "ig_caption": "Instagram caption — 5 parts separated by blank lines:\n   Part 1: hook line (same energy as the video hook, 1-2 sentences, native script)\n   Part 2: 2-3 short punchy lines giving the core value (native script)\n   Part 3: a direct question to drive comments (ends with ?)\n   Part 4: CTA line e.g. '👉 Link in bio' or '🔁 Share this'\n   Part 5: 5-8 hashtags — mix native-language and English, specific before generic",
 "hashtags": ["#shorts", "...5-7 tags, mix of broad and specific, native or English as people search"]
}}

HOOK (beats[0]) — this is where viewers decide to stay or scroll:
- {hook_max_words} words MAX. Spoken in under {hook_max_seconds} seconds. NEVER start with
  "today", "hello", "నమస్కారం", "नमस्कार", or any greeting.
- Use the HOOK ARCHETYPE below. The archetype describes what emotion to trigger.
- Speak directly TO the viewer: "మీరు", "আপনার", "आप" — make it their problem, not an event.
- The hook_text (shown huge on screen) MUST be different from the first spoken line —
  it's a 2-5 word PUNCH that the spoken line then expands.
- NEVER open with the brand name, channel name, or "this video".

EVIDENCE (middle beats, role="fact"):
- Give at least three DISTINCT facts. Each one adds something new — no rephrasing.
- Concrete over abstract: "₹47,000 crore lost" beats "a lot of money was lost".
- Short sentences — the viewer is watching, not reading.

RE-HOOK (one middle beat, role="rehook"):
- A sharp turn: a consequence, contradiction, or detail that reframes everything before it.
- Must be sourced. Its job is to prevent drop-off at the 20-30 second mark.
- Good: "కానీ ఇక్కడ ఒక twist ఉంది" → then the twist. Bad: manufactured drama.

PAYOFF (beats[-2], role="payoff"):
- Answers the hook's question directly. Delivers the practical takeaway.
- The viewer should feel they learned something they can use or share.

LOOP-GAP (beats[-1], role="loop"):
- A specific, open question that CANNOT be answered without experience or opinion.
- Good: "మీకు ఇలాంటి experience వచ్చిందా?" Bad: "What do you think about AI?"
- This is the comment-bait beat — a good loop question doubles engagement rate.

HOOK ARCHETYPE for this video: {archetype}

DIRECTION (this drives voice, sound and screen, so use it deliberately):
- role: beats[0]="hook", one middle beat="rehook", beats[-2]="payoff", beats[-1]="loop",
  the rest "fact".
- mood: use "urgent" only for a real deadline; otherwise choose a delivery that fits the
  facts. The payoff is "serious" or "calm"; do not force shock into every story.
- slam: on at most 3 beats (never the hook), the single most powerful word. stat: on at
  most 2 beats, only a real number or a 2-word claim that is in the source.
- Never say "subscribe" or "follow" inside the lines; the screen handles that.

STYLE:
- {min_beats} to {max_beats} beats, each {beat_min_words} to {beat_max_words} words.
  Total {script_min_words}-{script_max_words} words. Short, clear sentences.
- Every beat gives NEW information or a new emotion. No filler, no recap.
- Use ONLY facts from KEY_FACTS and SOURCE. Never invent numbers, quotes or dates.
- 'shot' is a PHOTO search: 2-4 words naming a CONCRETE, VISIBLE, PHOTOGRAPHABLE subject
  that matches the line. Good examples: "smartphone in hand", "indian street night",
  "server room blue", "stock market screen", "student laptop india", "rupee notes closeup",
  "finance minister speaking at podium", "upi payment screen".
  Never use abstract or mental-state adjectives/verbs (thinking, worried, planning,
  concerned, confused, hopeful, surprised, discussing, analyzing, meeting) — these
  cannot be photographed, and image search returns stock filler.
  NEVER use abstract nouns (concept, idea, future, technology, innovation, market, economy,
  growth, digital, security, strategy, policy, vision, transformation, disruption, trend).
  NEVER use brand names, logos, maps, flags, or currency symbols.
  Add "india" when a local feel helps. Never repeat a shot query.

Return ONLY raw JSON. No markdown, no code fences."""

SYS_WRITE = SYS_WRITE + R.PROMPT_RULES

LANG_NAME = {"hi": "Hindi (Devanagari)", "te": "Telugu (Telugu script)", "en": "English"}

LANG_STYLE = {
    "te": """భాష నియమాలు (Language Rules — Telugu):
You are a Telugu content creator from Andhra Pradesh who has been making YouTube videos
for 5 years. You THINK in Telugu. You do NOT translate.

VOICE: Sound like you're naturally explaining something useful or surprising to a friend.
Use real Andhra Telugu rhythm; do not make every story sound alarming.

WHAT REAL TELUGU SOUNDS LIKE:
✓ "అరే, మీకు తెలుసా ఏమైందో?"  (casual opening, not "నమస్కారం" or "ఈ రోజు మనం")
✓ "ఇప్పుడే చూశాను, నమ్మలేకపోయాను"  (excited personal tone)
✓ "అది చాలా పెద్ద తప్పు అవుతుంది"  (warning, not robotic)
✓ Short exclamations: "అరే!", "చూడండి!", "జాగ్రత్త!", "ఏంటి సంగతి?"

FORBIDDEN (these make it sound translated or robotic):
✗ Long compound sentences joined by కానీ/మరియు without pause
✗ "ఈ వీడియోలో మనం చూస్తాం" — never say what the video is about
✗ Starting sentences with "అయినప్పటికీ", "అందువల్ల", "అందుకే" (too formal/textbook)
✗ Repeating the same sentence structure beat after beat
✗ Using "సదస్సు", "ప్రకటన", "సేవలు" — use "మీటింగ్", "న్యూస్", "పని" instead

RHYTHM PATTERN (follow this loosely):
Hook (clear, 5-6 short words) → Fact 1 (medium, concrete) → Fact 2 (medium) →
RE-HOOK (slow down, pause word + fast restart) → Payoff (slow, serious) → Loop (question, conversational)

NATIVE WORD PREFERENCES:
డబ్బు (not ధనం), ఉద్యోగం (not వృత్తి), ఉచితంగా (not రుసుము లేకుండా),
జాగ్రత్త (not హెచ్చరిక), తెలుసా (not అవగాహన కలిగి ఉన్నారా)
""",
    "hi": """भाषा नियम (Language Rules — Hindi):
आप एक Hindi content creator हैं जो 5 साल से YouTube Shorts बना रहे हैं।
आप Hindi में सोचते हैं। आप translate नहीं करते।

VOICE: जैसे आप अपने दोस्त को कोई दिलचस्प या काम की बात बता रहे हों — natural और साफ़।

असली HINDI कैसी लगती है:
✓ "अरे यार, ये देखो क्या हो गया!" (casual, real)
✓ "बस अभी-अभी पता चला, believe नहीं हो रहा" (excited)
✓ "ये गलती मत करना, वरना..."  (warning, not robotic)
✓ Short exclamations: "सुनो!", "ध्यान दो!", "रुको!", "सच बताऊं?"

FORBIDDEN (इससे robotic या translated लगता है):
✗ "इस वीडियो में हम देखेंगे" — never explain the video
✗ Long formal sentences with "तथापि", "अतः", "इसलिए"
✗ Same sentence structure for every beat
✗ "नमस्कार दोस्तों" — never greet
✗ Passive voice: "किया जाएगा", "बताया गया" — use active: "करेंगे", "बताया"

RHYTHM PATTERN:
Hook (साफ़, 5-6 छोटे शब्द) → Fact 1 (normal speed, concrete) → Fact 2 →
RE-HOOK (थोड़ा slow, turn) → Payoff (slow, serious) → Loop (question, friendly)

NATIVE WORD PREFERENCES:
पैसा (not धन), नौकरी (not रोजगार), मुफ़्त (not निःशुल्क),
सावधान (not चेतावनी), जानते हो? (not क्या आप जानते हैं?)
""",
    "en": "Write plain, punchy spoken English.",
}


HOOK_ARCHETYPES = {
    # Each archetype drives the first beat (hook) AND the hook_text (the 2-5 word card shown huge).
    # The viewer's finger is on the scroll button during beat 0 — make them flinch.
    "stake": (
        "Threaten something the viewer owns right now: money, phone, job, data, account. "
        "One concrete consequence, present tense. 'Your UPI is being drained' beats 'UPI is unsafe'. "
        "hook_text = the threatened thing in 2-3 words."
    ),
    "secret": (
        "Promise a hidden fact that changes something they already do. Frame it as: "
        "'the thing nobody tells you about X'. Must be specific — 'this one setting' "
        "is weaker than 'the hidden setting in Settings > Privacy that blocks tracking'. "
        "hook_text = 3-4 words that tease the secret."
    ),
    "number": (
        "Lead with one number so specific and large (or small) that viewers stop. "
        "Real source number only — never invent. Follow immediately with why that number affects them. "
        "hook_text = the number + 1 word unit (e.g. '₹47 Crore', '73%', '11 Seconds')."
    ),
    "question": (
        "Ask a question the viewer cannot answer yet and desperately wants to. "
        "Must be a yes/no or a 'which one' — not a 'what is X' — because curiosity needs a gap. "
        "Bad: 'What is AI?' Good: 'ఈ ఒక్క AI App మీ salary double చేయగలదా?' "
        "hook_text = the question compressed to 4-5 words."
    ),
    "contrarian": (
        "State the exact opposite of a common belief in one line, then prove it with the source. "
        "The claim MUST be in the source — do not manufacture it. "
        "'Everyone says X but actually Y' pattern. "
        "hook_text = the contrarian claim in 3-4 words."
    ),
    "countdown": (
        "Real deadline, real consequence. Something ends, changes price, or becomes unavailable. "
        "Must be sourced — never invent urgency. "
        "'This offer ends today' is weak; 'Free plan disappears March 15 — migrate now' is strong. "
        "hook_text = the deadline in 3-4 words (e.g. 'ఇవ్వాళే Last Day')."
    ),
}


def _extract_json(text):
    t = (text or "").strip()
    if t.startswith("```"):
        t = re.sub(r"^```[a-zA-Z]*\s*", "", t)
        t = re.sub(r"\s*```\s*$", "", t)
    start, end = t.find("{"), t.rfind("}")
    if start == -1 or end == -1:
        raise ValueError("no valid JSON object in model output")
    return json.loads(t[start:end + 1])


_RETRY_STATUS = {429, 500, 502, 503, 504}


def _status_of(exc):
    """HTTP status from either a requests or an OpenAI SDK error."""
    resp = getattr(exc, "response", None)
    status = getattr(resp, "status_code", None)
    if status is None:
        status = getattr(exc, "status_code", None)
    return status


def _with_retry(fn, attempts=3, base=2.0, retry_429=True):
    """Retry transient provider failures with exponential backoff.

    Gemini returns 503 "high demand" often enough that a single attempt drops a
    channel to the next provider for the whole run.
    """
    retryable = (requests.HTTPError, APIStatusError)
    for i in range(attempts):
        try:
            return fn()
        except retryable as e:
            status = _status_of(e)
            if status not in _RETRY_STATUS or i == attempts - 1:
                raise
            if status == 429 and not retry_429:
                raise
            wait = base * (2 ** i)
            print(f"    {status} from provider, retrying in {wait:.0f}s...", flush=True)
            time.sleep(wait)


def _groq(system, prompt, model, temperature=0.7):
    kwargs = {}
    if "gpt-oss" in model:
        kwargs["extra_body"] = {"reasoning_effort": "medium"}
    keys = groq_keys()
    if not keys:
        raise RuntimeError("GROQ_API_KEY is not configured")

    last_error = None
    for index, key in enumerate(keys):
        try:
            c = OpenAI(api_key=key, base_url="https://api.groq.com/openai/v1", timeout=60)
            result = _with_retry(lambda: c.chat.completions.create(
                model=model, temperature=temperature, max_tokens=4000,
                messages=[{"role": "system", "content": system},
                          {"role": "user", "content": prompt}], **kwargs
            ).choices[0].message.content)
            if index:
                print("  Groq backup key succeeded", flush=True)
            return result
        except (requests.HTTPError, APIStatusError) as error:
            last_error = error
            if index + 1 < len(keys):
                print(f"  Groq primary key failed ({_status_of(error) or 'error'}), "
                      "trying backup key...", flush=True)
                continue
            raise
    raise last_error


def _gemini(system, prompt, model, temperature=0.7, timeout=60):
    # A 404 means this key cannot see that model name, not that the key is dead, so
    # fall through the known-good names before giving up on the key. Without this the
    # script path burned every retry on one retired name and every story failed.
    from pipeline.api_resilience import _gemini_model_chain

    def call(name):
        r = requests.post(
            f"https://generativelanguage.googleapis.com/v1beta/models/{name}:generateContent",
            headers={"x-goog-api-key": key},
            json={"contents": [{"parts": [{"text": system + "\n\n" + prompt}]}],
                  "generationConfig": {"responseMimeType": "application/json",
                                       "temperature": temperature}},
            timeout=timeout)
        r.raise_for_status()
        return r.json()["candidates"][0]["content"]["parts"][0]["text"]

    keys = gemini_keys()
    if not keys:
        raise RuntimeError("GEMINI_API_KEY is not configured")
    last_error = None
    for index, key in enumerate(keys):
        for name in _gemini_model_chain(model):
            try:
                try:
                    result = _with_retry(lambda n=name: call(n), retry_429=False)
                except requests.HTTPError as error:
                    code = _status_of(error)
                    if code == 404:
                        print(f"  Gemini model {name} unavailable for this key (404), "
                              "trying next name", flush=True)
                        last_error = error
                        continue
                    if code == 429:
                        # A 429 is account-wide, not per model name, so retrying here
                        # and then again in the flowfix wrapper and then again for the
                        # backup key turned one exhausted key into twelve requests.
                        # Let the outer throttle own the pacing.
                        last_error = error
                        break
                    raise
                if index or name != model:
                    print(f"  Gemini ok via {name}"
                          + (" (backup key)" if index else ""), flush=True)
                return result
            except requests.HTTPError as error:
                last_error = error
                break
    raise last_error or RuntimeError("no Gemini model available for this key")


def _providers(cfg):
    """Return (name, fn, model) triples in the order they should be tried.

    Every configured provider is a candidate; each one receives the model name
    that provider understands (Groq/Gemini names for the first two, provider
    defaults elsewhere).
    """
    from pipeline.api_resilience import active_providers

    primary = cfg["model_primary"]
    secondary = cfg.get("model_fallback") or primary
    tertiary = cfg.get("model_fallback2")

    candidates = [
        ("groq", _groq, primary),
        ("gemini", _gemini, secondary),
    ]
    # config.yaml sets both fallbacks to the same model, which used to mean the same
    # Gemini call was attempted twice in a row. Only add a distinct name.
    if tertiary and tertiary != secondary:
        candidates.append(("gemini", _gemini, tertiary))
    seen = {"groq", "gemini"}
    for name, fn in active_providers():
        if name in seen:
            continue
        seen.add(name)
        candidates.append((name, fn, primary))
    return _available_first(candidates)


def _available_first(candidates):
    """Put providers that are not currently paused at the front.

    Groq sits first in config and used to be tried on every single story even after
    flowfix recorded a TPD pause, so each story paid the full Groq backoff before
    reaching a provider with headroom. The log for one 4-story run spent about 15
    minutes per story doing exactly that.
    """
    from pipeline.flowfix import GROQ

    def paused(name):
        if name != "groq":
            return False
        return time.time() < getattr(GROQ, "dead_until", 0)

    return sorted(candidates, key=lambda candidate: paused(candidate[0]))


def _dump(tag, text):
    try:
        d = ROOT / "out" / "debug"
        d.mkdir(parents=True, exist_ok=True)
        (d / f"{tag}.txt").write_text(text or "", encoding="utf-8")
    except Exception:
        pass


def _slug(s):
    return re.sub(r"[^a-z0-9]+", "_", s.lower())[:40]


# ---------------------------------------------------------------- validation

def _check_angles(angles):
    if not isinstance(angles, list) or len(angles) < 2:
        return "need at least 2 angles"
    seen = set()
    for i, a in enumerate(angles):
        if not isinstance(a, dict):
            return f"angle {i} is not an object"
        take = str(a.get("take", "")).strip().lower()
        if not take:
            return f"angle {i} has empty take"
        if take in seen:
            return f"angle {i} duplicate take"
        seen.add(take)
        if not str(a.get("hook_idea", "")).strip():
            return f"angle {i} missing hook_idea"
        if not isinstance(a.get("key_facts"), list) or not a["key_facts"]:
            return f"angle {i} missing key_facts"
    return None


def check_script(d, lang=None):
    """Retention rules. Returns None if usable, else the exact reason."""
    if not isinstance(d, dict):
        return "not an object"
    beats = d.get("beats")
    if not isinstance(beats, list) or not (MIN_BEATS <= len(beats) <= MAX_BEATS):
        return (f"need {MIN_BEATS}-{MAX_BEATS} beats, got "
                f"{len(beats) if isinstance(beats, list) else 'none'}")

    # Language-aware thresholds: Telugu is agglutinative — fewer words per beat
    beat_min = R._TE_BEAT_MIN_WORDS if lang == "te" else BEAT_MIN_WORDS
    total_min, total_max = R._TE_TOTAL_WORDS if lang == "te" else (SCRIPT_MIN_WORDS, SCRIPT_MAX_WORDS)

    lines = []
    shots = set()
    for i, b in enumerate(beats):
        if not isinstance(b, dict) or not str(b.get("line", "")).strip():
            return f"beat {i} has no line"
        n = len(b["line"].split())
        if n < beat_min or n > BEAT_MAX_WORDS:
            return (f"beat {i} has {n} words (need {beat_min}-{BEAT_MAX_WORDS}): "
                    f"'{b['line']}' — {'expand this into a fuller sentence' if n < beat_min else 'shorten this'}")
        shot = str(b.get("shot", "")).strip().lower()
        if not shot:
            return f"beat {i} has no shot"
        if shot in shots:
            return f"beat {i} repeats shot '{shot}'"
        shots.add(shot)
        lines.append(b["line"])
    hook_words = len(lines[0].split())
    if hook_words > HOOK_MAX_WORDS:
        return (f"hook is {hook_words} words (need <={HOOK_MAX_WORDS}, "
                f"it must be spoken in {HOOK_MAX_SECONDS} s)")
    total = sum(len(l.split()) for l in lines)
    if not (total_min <= total <= total_max):
        gap = total_min - total if total < total_min else total - total_max
        direction = f"add ~{gap} more words by expanding each beat line" if total < total_min else f"cut ~{gap} words"
        return f"script is {total} words (need {total_min}-{total_max}): {direction}"
    if not any("?" in l for l in lines[-2:]):
        return "no closing question in the last two beats"
    if not str(d.get("title", "")).strip():
        return "missing title"
    if len(str(d["title"])) > 100:
        return "title too long"
    if not str(d.get("claim", "")).strip():
        return "missing central claim"
    supporting_facts = d.get("supporting_facts")
    if not isinstance(supporting_facts, list) or len(supporting_facts) != 3 or any(
        not str(fact).strip() for fact in supporting_facts
    ):
        return "need exactly 3 source-backed supporting_facts"
    if not str(d.get("hook_text", "")).strip():
        return "missing hook_text"
    hook_card_words = len(str(d["hook_text"]).split())
    if not (HOOK_CARD_MIN_WORDS <= hook_card_words <= HOOK_CARD_MAX_WORDS):
        return (f"hook_text has {hook_card_words} words (need "
                f"{HOOK_CARD_MIN_WORDS}-{HOOK_CARD_MAX_WORDS})")
    if d.get("story_format") not in STORY_FORMATS:
        return "story_format must be explainer, list, versus, or timeline"
    if not str(d.get("cta_text", "")).strip():
        return "missing topic-specific cta_text"
    retention_reason = R.gates(d, lang)
    if retention_reason:
        return retention_reason
    if not d.get("hashtags"):
        return "missing hashtags"
    return None


# ---------------------------------------------------------------- public API

def _story_prompt(story):
    return f"TITLE: {story['title']}\nSOURCE_URL: {story['url']}\nSOURCE:\n{story['body']}"


def propose_angles(story, cfg):
    prompt = _story_prompt(story)
    if story.get("trend_hits"):
        prompt += "\nTRENDING_SEARCH: " + ", ".join(story["trend_hits"][:3])
    errors = []
    slug = _slug(story["title"])
    from pipeline.api_resilience import _cb_failure, _cb_ok, _cb_success

    for name, fn, model in _providers(cfg):
        # write_script consulted the breaker but this path did not, so every story
        # re-paid a full Groq TPD backoff before reaching a healthy provider.
        if not _cb_ok(name):
            print(f"  ⚡ {name}: circuit open — skipping", flush=True)
            errors.append(f"{name}: circuit open")
            continue
        raw = ""
        try:
            print(f"  angles via {name} ({model})...", flush=True)
            raw = fn(SYS_ANGLES, prompt, model, 0.8)
            angles = _extract_json(raw).get("angles", [])
            reason = _check_angles(angles)
            if reason is None:
                _cb_success(name)
                angles = angles[:3]
                for i, a in enumerate(angles):
                    a["angle_id"] = chr(65 + i)
                return angles
            _dump(f"{slug}_angles_{model.replace('/', '-')}", raw)
            errors.append(f"{name}: {reason}")
        except Exception as e:
            if raw:
                _dump(f"{slug}_angles_{model.replace('/', '-')}", raw)
            errors.append(f"{name}: {e}")
            _cb_failure(name, e)
    raise RuntimeError("angle generation failed -> " + " | ".join(errors))


def write_script(story, angle, lcfg, cfg, note="", archetype="stake"):
    """Write the picked angle natively for one channel. Retries feed the exact failure
    back to the model so the second attempt fixes the specific rule that was broken."""
    # If the angle proposer identified a better archetype, use it
    effective_archetype = angle.get("hook_archetype") or archetype
    if effective_archetype not in HOOK_ARCHETYPES:
        effective_archetype = archetype
    archetype = effective_archetype

    system = SYS_WRITE.format(lang_name=LANG_NAME.get(lcfg["lang"], lcfg["lang"]),
                              style=LANG_STYLE.get(lcfg["lang"], ""),
                              brand=lcfg["brand"], audience=lcfg["audience"].replace("_", " "),
                              editorial_identity=lcfg.get("editorial_identity", lcfg["audience"]),
                              archetype=f"{archetype}: {HOOK_ARCHETYPES.get(archetype, '')}",
                              hook_max_words=HOOK_MAX_WORDS,
                              hook_max_seconds=HOOK_MAX_SECONDS,
                              hook_card_min_words=HOOK_CARD_MIN_WORDS,
                              hook_card_max_words=HOOK_CARD_MAX_WORDS,
                              min_beats=MIN_BEATS, max_beats=MAX_BEATS,
                              beat_min_words=BEAT_MIN_WORDS, beat_max_words=BEAT_MAX_WORDS,
                              script_min_words=SCRIPT_MIN_WORDS,
                              script_max_words=SCRIPT_MAX_WORDS)
    base = (_story_prompt(story) +
            f"\n\nANGLE: {angle['take']}\nHOOK_IDEA (translate the energy, not the words): "
            f"{angle.get('hook_idea', '')}\nKEY_FACTS:\n" +
            "\n".join(f"- {f}" for f in angle.get("key_facts", [])))
    if story.get("trend_hits"):
        base += ("\nTRENDING_SEARCH (people in India are searching this right now; use it in the "
                 "title and early in the script only if it truly fits): "
                 + ", ".join(story["trend_hits"][:3]))
    if note:
        base += "\n\nEDITOR NOTE: " + note
    errors = []
    slug = _slug(story["title"]) + "_" + lcfg["lang"]
    from pipeline.api_resilience import _cb_failure, _cb_ok, _cb_success

    for name, fn, model in _providers(cfg):
        # The circuit breaker was only wired into api_resilience.llm(), which this path
        # does not use. A provider that is rate-limited therefore paid the full backoff
        # on every single script for the whole run instead of being skipped.
        if not _cb_ok(name):
            print(f"  ⚡ {name}: circuit open — skipping", flush=True)
            errors.append(f"{name}: circuit open")
            continue
        feedback = ""
        seen_reasons = []
        for attempt in range(3):
            raw = ""
            try:
                print(f"  script [{lcfg['lang']}] via {name} ({model}) "
                      f"try {attempt + 1}...", flush=True)
                raw = fn(system, base + feedback, model, 0.75)
                data = _extract_json(raw)
                reason = check_script(data, lcfg.get("lang"))
                if reason is None:
                    _cb_success(name)
                    data = _finish(data, lcfg)
                    data["archetype"] = archetype
                    if cfg.get("polish", True):
                        data = _polish(data, system, base, fn, model, lcfg)
                    data = L.repair_script(data, lcfg.get("lang"), story)
                    data = L.judge(data, lcfg.get("lang"))
                    retention_reason = R.gates(data, lcfg.get("lang"))
                    if retention_reason:
                        print(f"  post-language gate rejected: {retention_reason}", flush=True)
                        _dump(f"{slug}_{model.replace('/', '-')}_langfix", raw)
                        if attempt:
                            # A model that fails the gate twice is not converging. The
                            # remaining providers each get their own full attempt, which
                            # is both cheaper and more likely to succeed than a third
                            # pass with the same model.
                            errors.append(f"{name}#{attempt + 1}: {retention_reason}")
                            break
                        feedback = (
                            "\n\nYOUR LANGFIX/JUDGE OUTPUT WAS REJECTED: "
                            f"{retention_reason}. Fix exactly that and return the full JSON."
                        )
                        continue
                    retention_score, retention_notes = R.score(data, lcfg.get("lang"))
                    print(
                        f"  retention {retention_score}/100 [{R.verdict(retention_score)}]"
                        + (f" :: {', '.join(retention_notes)}" if retention_notes else ""),
                        flush=True,
                    )
                    return data
                _dump(f"{slug}_{model.replace('/', '-')}_{attempt}", raw)
                errors.append(f"{name}#{attempt + 1}: {reason}")
                # A model that returns the same violation twice is not converging;
                # a third identical attempt just spends another request. The next
                # provider is a better bet than the same one again.
                if reason in seen_reasons:
                    print(f"  {name} repeated the same rejection, moving on", flush=True)
                    break
                seen_reasons.append(reason)
                feedback = (f"\n\nYOUR PREVIOUS ANSWER WAS REJECTED: {reason}. "
                            f"Fix exactly that and return the full JSON again.")
            except Exception as e:
                if raw:
                    _dump(f"{slug}_{model.replace('/', '-')}_{attempt}", raw)
                errors.append(f"{name}#{attempt + 1}: {e}")
                _cb_failure(name, e)
                break
    raise RuntimeError("script writing failed -> " + " | ".join(errors))


ROLES = {"hook", "fact", "rehook", "payoff", "loop"}
MOODS = {"shock", "urgent", "excited", "curious", "calm", "serious"}
_STRIP = ".,!?।…\"'""''():;-"


def _direct(d):
    """Make the director fields safe whatever the model returned: valid roles and moods,
    slam words that really are in their line, short stats, never more than the budget."""
    beats = d["beats"]
    n = len(beats)
    for i, b in enumerate(beats):
        role = str(b.get("role", "")).strip().lower()
        if i == 0:
            role = "hook"
        elif i == n - 1:
            role = "loop"
        elif i == n - 2:
            role = "payoff"
        elif role not in ROLES or role in ("hook", "loop", "payoff"):
            role = "fact"
        b["role"] = role
        mood = str(b.get("mood", "")).strip().lower()
        b["mood"] = mood if mood in MOODS else ""
    if not any(b["role"] == "rehook" for b in beats) and n >= 5:
        beats[n // 2]["role"] = "rehook"  # the turn the retention curve needs
    slams, stats = 0, 0
    for i, b in enumerate(beats):
        words = [w.strip(_STRIP) for w in b["line"].split()]
        sl = str(b.get("slam") or "").strip().strip(_STRIP)
        if i == 0 or sl not in words or slams >= 3:
            b.pop("slam", None)
        else:
            b["slam"] = sl
            slams += 1
        st = str(b.get("stat") or "").strip()
        if i == 0 or not st or len(st) > 12 or stats >= 2:
            b.pop("stat", None)
        else:
            # Replace $ with ₹ for Indian-language content — dollar signs look wrong
            st = st.replace("$", "₹")
            b["stat"] = st
            stats += 1


def _seo_tags(d, lcfg):
    """YouTube tags: the model's real search phrases first, then hashtag words, deduplicated
    and kept inside the 500-character tag budget."""
    out, seen, total = [], set(), 0
    cands = [str(t).strip() for t in d.get("search_terms", []) if isinstance(t, str)]
    cands += [t.lstrip("#") for t in d.get("hashtags", [])]
    cands += ["shorts", "tech news", "telugu" if lcfg["lang"] == "te" else "hindi"]
    for t in cands:
        k = t.lower()
        if not t or k in seen or len(t) > 60:
            continue
        if total + len(t) + 1 > 480:
            break
        seen.add(k)
        out.append(t)
        total += len(t) + 1
    return out


def _finish(d, lcfg):
    """Derive the fields the rest of the pipeline reads."""
    for b in d["beats"]:
        b["line"] = b["line"].strip()
        if b["line"][-1] not in ".?!।…":
            b["line"] += "."  # terminal punctuation gives the TTS a natural pause per beat
    lines = [b["line"] for b in d["beats"]]
    d["script"] = " ".join(lines)
    d["shots"] = [b["shot"].strip() for b in d["beats"]]
    # Split on whitespace, not \w: Python's \w breaks Devanagari/Telugu words at vowel signs.
    strip = ".,!?।…\"'""''():;-"
    words = set(w.strip(strip) for l in lines for w in l.split())
    d["emphasis"] = [w.strip(strip) for w in d.get("emphasis", [])
                     if isinstance(w, str) and w.strip(strip) in words][:8]
    tags = []
    for t in d.get("hashtags", []):
        t = str(t).strip()
        if t and not t.startswith("#"):
            t = "#" + t.replace(" ", "")
        if t and t not in tags:
            tags.append(t)
    if "#shorts" not in [t.lower() for t in tags]:
        tags.insert(0, "#shorts")
    d["hashtags"] = tags[:8]
    _direct(d)
    d["tags"] = _seo_tags(d, lcfg)
    if d.get("story_format") not in STORY_FORMATS:
        d["story_format"] = "explainer"
    d.setdefault("cta_text", lcfg.get("cta", ""))
    d.setdefault("cta_screen", d["cta_text"])

    # Research: append 2-3 niche hashtags INSIDE the YT title — they're clickable
    # and boost discovery. Keep base title ≤60 chars; hashtags go after a space.
    base_title = str(d.get("title", "")).strip()
    yt_hashtags = lcfg.get("yt_hashtags", "")  # e.g. "#HindiTech #AITools"
    if yt_hashtags and len(base_title) + 1 + len(yt_hashtags) <= 100:
        d["title_with_hashtags"] = f"{base_title} {yt_hashtags}"
    else:
        d["title_with_hashtags"] = base_title

    # ── YouTube description: SEO-rich 5-line template ───────────────────────
    # Only build our own if the model gave something too short
    model_desc = str(d.get("description", "")).strip()
    if len(model_desc) < 80:
        hook_line_desc = str(d.get("hook_text", "") or d["title"]).strip()
        kw_line = " | ".join(str(t).strip() for t in d.get("search_terms", [])[:3] if t)
        closing_q_desc = next((str(b.get("line", "")).strip() for b in reversed(beats)
                                if "?" in b.get("line", "")), "")
        bio_link = lcfg.get("bio_link", "")
        cta_desc = str(d.get("cta_screen", "") or lcfg.get("cta", "")).strip()
        desc_parts = [hook_line_desc]
        if kw_line:
            desc_parts.append(kw_line)
        if closing_q_desc:
            desc_parts.append(closing_q_desc)
        if bio_link:
            desc_parts.append(f"More: {bio_link}")
        if cta_desc:
            desc_parts.append(cta_desc)
        d["description"] = "\n".join(desc_parts)
    else:
        d["description"] = model_desc

    # ── Instagram caption: viral 5-part structure ────────────────────────────
    # Only build our own if the model gave something weak
    model_ig = str(d.get("ig_caption", "")).strip()
    ig_hashtags_cfg = lcfg.get("ig_hashtags", "")
    all_hashtags = " ".join(d["hashtags"][:5])
    if ig_hashtags_cfg:
        all_hashtags = ig_hashtags_cfg + " " + all_hashtags

    if len(model_ig) < 60:
        hook_ig = str(d.get("hook_text", "") or d["title"]).strip()
        # Pick 2 short fact lines from the middle beats
        fact_lines = [str(b["line"]).strip() for b in beats[1:4]
                      if b.get("role") in ("fact", "rehook")][:2]
        closing_q_ig = next((str(b.get("line", "")).strip() for b in reversed(beats)
                              if "?" in b.get("line", "")), "")
        ig_parts = [hook_ig, ""]
        if fact_lines:
            ig_parts += fact_lines + [""]
        if closing_q_ig:
            ig_parts += [closing_q_ig, ""]
        ig_parts += [f"👉 {str(d.get('cta_screen','Follow us')).strip()}", "", all_hashtags]
        d["ig_caption"] = "\n".join(ig_parts)
    else:
        # Ensure hashtags are appended even if the model skipped them
        if all_hashtags and all_hashtags not in model_ig:
            d["ig_caption"] = model_ig + "\n\n" + all_hashtags
    return d


SYS_POLISH = """You are a careful editor for {lang_name} Shorts. Below is a draft script as
JSON. Improve ONLY the wording of the "line" fields for clarity and natural delivery.
Keep: claim, supporting_facts, the same number of beats, the same facts,
roles/moods/shots/slam/stat fields, story_format, cta_text, native script only
(no Latin letters), hook <= {hook_max_words} words, and a closing question. Do not add facts.
Return the FULL JSON again with the same keys. ONLY raw JSON."""


def _polish(d, system, base, fn, model, lcfg):
    """One critic pass. If its output breaks any rule we keep the original: polishing may
    only ever improve a script, never lose one."""
    try:
        slim = {k: d[k] for k in ("title", "claim", "supporting_facts", "hook_text",
                                  "beats", "emphasis", "description",
                                  "ig_caption", "hashtags", "search_terms", "story_format",
                                  "cta_text", "cta_screen") if k in d}
        raw = fn(SYS_POLISH.format(lang_name=LANG_NAME.get(lcfg["lang"], lcfg["lang"]),
                                   hook_max_words=HOOK_MAX_WORDS),
                 json.dumps(slim, ensure_ascii=False), model, 0.5)
        cand = _extract_json(raw)
        if check_script(cand, lcfg.get("lang")) is None and len(cand["beats"]) == len(d["beats"]):
            cand = _finish(cand, lcfg)
            cand["archetype"] = d.get("archetype")
            print("  polish pass applied")
            return cand
        print("  polish pass rejected by validator, keeping original")
    except Exception as e:
        print(f"  polish pass failed ({str(e)[:60]}), keeping original")
    return d


def pick_layout(used_recently, layouts, preferred=None):
    """Prefer a layout that fits the story, without repeating recent treatments.

    'versus' is only used when the LLM explicitly chose it as story_format —
    never assigned at random, because it renders a vertical divider line that
    looks broken on non-comparison stories.
    """
    # Never randomly assign versus; only honour it when the LLM explicitly chose it
    safe_layouts = [l for l in layouts if l != "versus"]
    available = [l for l in safe_layouts if l not in used_recently[-3:]]
    if preferred == "versus":
        # Only honour versus when it's the preferred format
        return "versus"
    if preferred in available:
        return preferred
    return random.choice(available or safe_layouts or layouts)


# === GULU TITLES ===
from pipeline import titles as _T

_gulu_prev_write = write_script
def write_script(story, angle, lcfg, cfg, note="", archetype="stake"):
    d = _gulu_prev_write(story, angle, lcfg, cfg, note=note, archetype=archetype)
    d, rep = _T.harden(
        d, lcfg.get("lang", "en"),
        brand=lcfg.get("brand", ""), handle=lcfg.get("handle", ""),
        link=cfg.get("bio_link", "") or lcfg.get("bio_link", ""),
        source_url=story.get("url", ""),
    )
    print("  titles hardened: " + str(d["title_len"]) + " chars, fold " + str(d["fold_len"])
          + (" | " + ", ".join(rep) if rep else ""), flush=True)
    return d

# === FLOWFIX ===
from pipeline import flowfix as _FF
_FF.wrap(__import__(__name__, fromlist=["x"]))

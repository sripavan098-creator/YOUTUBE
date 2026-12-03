"""Rate-limit circuit breakers + deterministic beat normalisation."""
import math, os, re, time

from pipeline import retention as R

MAX_BEATS = 9
MAX_WORDS = 9
# The spoken hook beat and the on-screen hook card have different limits. Trimming
# the card to the spoken limit (6) left it one word over its own gate (5), so the
# normaliser produced a script that could never pass. Keep each at its real gate.
MAX_HOOK = R.MAX_HOOK_WORDS
MAX_HOOK_CARD = 5

FILLER = {
    "hi": ["बहुत", "ही", "भी", "तो", "बस", "कुछ", "और", "यही", "वही", "अब", "ज़रा", "सच", "असल"],
    "te": ["చాలా", "కూడా", "అయితే", "కొంచెం", "మరి", "ఇదే", "అదే", "నిజంగా", "అసలు"],
    "en": ["very", "really", "just", "actually", "basically", "quite", "totally", "now"],
}
KEEP_RE = re.compile(r"[0-9₹%?]|మీ|నీ|మీరు|आप|तुम|your|you", re.I)


DEFAULT_HASHTAGS = {
    "hi": ["#shorts", "#technews", "#technology", "#hindi", "#tech"],
    "te": ["#shorts", "#technews", "#technology", "#telugu", "#tech"],
    "en": ["#shorts", "#technews", "#technology", "#tech"],
}


def _is_tpd(msg):
    m = msg.lower()
    return "tokens per day" in m or "tpd" in m or "per day" in m


def _retry_secs(msg, default=0.0):
    m = re.search(r"try again in\s+(?:(\d+)h)?(?:(\d+)m)?([\d.]+)s", msg, re.I)
    if m:
        h = int(m.group(1) or 0); mi = int(m.group(2) or 0); s = float(m.group(3) or 0)
        return h * 3600 + mi * 60 + s
    m = re.search(r"retry in\s+([\d.]+)s", msg, re.I)
    if m:
        return float(m.group(1))
    m = re.search(r'retryDelay"?\s*:\s*"?(\d+)', msg)
    if m:
        return float(m.group(1))
    return default


def _trim(words, limit, lang):
    """Drop filler first, never numbers or second-person words."""
    if len(words) <= limit:
        return words, 0
    fill = set(FILLER.get(lang, []))
    out = list(words)
    i = len(out) - 1
    while len(out) > limit and i >= 0:
        w = out[i].strip(".,!?।…\"'“”‘’():;-–—")
        if w in fill and not KEEP_RE.search(w):
            out.pop(i)
        i -= 1
    dropped = len(words) - len(out)
    if len(out) > limit:
        prot = [w for w in out if KEEP_RE.search(w)]
        keep = out[:limit]
        for w in prot:
            if w not in keep:
                keep[-1] = w
        dropped += len(out) - len(keep)
        out = keep
    return out, dropped


# Words that cannot end a spoken chunk: a conjunction or postposition left dangling
# ("... important thing BUT STILL") is the tell-tale fragment of a machine split.
_DANGLING = {
    "te": {"కానీ", "మరియు", "ఇంకా", "అయితే", "లేదా", "తర్వాత", "అందుకే",
           "ఎందుకంటే", "కాబట్టి", "లో", "కు", "కి", "నుంచి", "పై", "తో", "గురించి"},
    "hi": {"लेकिन", "और", "पर", "फिर", "या", "तो", "कि", "क्योंकि", "इसलिए",
           "में", "से", "को", "पर", "तक", "का", "की", "के", "लिए"},
}
_SENTENCE_END = (".", "!", "?", "।", ",")
_PUNCT = ".,!?;:\u0964\u2018\u2019\u201c\u201d\"'()[]-\u2013\u2014"


def _split_index(words, lang):
    """Pick the most natural place to break a long beat, near the middle.

    Splitting at ceil(n/2) cuts mid-clause and produces the choppy two-word
    fragments that make a script sound robotic. Prefer a sentence end, then a
    comma, then the position just before a conjunction, and never leave a
    conjunction dangling at the end of the first chunk.
    """
    n = len(words)
    if n < 2:
        return n
    mid = n // 2

    def usable(i):
        return 1 <= i <= n - 1

    def ends_sentence(i):
        return usable(i) and words[i - 1][-1:] in _SENTENCE_END

    for i in range(mid, 0, -1):
        if ends_sentence(i):
            return i
    for i in range(mid, n):
        if ends_sentence(i):
            return i
    # No punctuation in the whole line (common: the model writes unpunctuated
    # native text), so a conjunction is the only usable boundary. Falling back to
    # the midpoint here is what produced fragments ending on "కానీ".

    dangling = _DANGLING.get(lang, set())

    def cuts_before_conjunction(i):
        # words[:i] ends at words[i-1], so words[i-1] must be a real word. Two
        # conjunctions in a row (కానీ ఇంకా) would otherwise still leave one dangling.
        return (usable(i) and words[i].strip(_PUNCT).lower() in dangling
                and words[i - 1].strip(_PUNCT).lower() not in dangling)

    for i in range(mid, 0, -1):
        if cuts_before_conjunction(i):
            return i
    for i in range(mid, n):
        if cuts_before_conjunction(i):
            return i

    best = mid
    while best > 1 and words[best - 1].strip(_PUNCT).lower() in dangling:
        best -= 1
    return best if best >= 1 else mid


def normalize(d, lang):
    """Split/trim beats so they can never fail a word-count rule. Mutates d."""
    beats = d.get("beats")
    if not isinstance(beats, list) or not beats:
        return []
    log = []
    shots = set()

    def uniq(base):
        base = str(base or "tech closeup").strip().lower()
        mods = ["closeup", "detail", "macro", "wide", "angle", "topview"]
        cand, i = base, 0
        while cand in shots:
            w = base.split()
            m = mods[i % len(mods)]
            cand = " ".join(w[:-1] + [m]) if len(w) >= 4 else base + " " + m
            i += 1
            if i > 12:
                cand = base + " s" + str(i)
        shots.add(cand)
        return cand

    out = []
    for bi, b in enumerate(beats):
        if not isinstance(b, dict):
            continue
        line = str(b.get("line", "")).strip()
        words = line.split()
        n = len(words)
        remaining = len(beats) - bi - 1
        room = MAX_BEATS - len(out) - remaining
        k = max(1, min(math.ceil(n / MAX_WORDS), room)) if n > MAX_WORDS else 1
        if k <= 1:
            nb = dict(b)
            nb["shot"] = uniq(b.get("shot"))
            out.append(nb)
            continue
        chunks = []
        rest = words
        for _ in range(k - 1):
            cut = _split_index(rest, lang)
            chunks.append(rest[:cut])
            rest = rest[cut:]
            if len(rest) <= 1:
                break
        chunks.append(rest)
        for ci, ch in enumerate(chunks):
            nb = dict(b)
            nb["line"] = " ".join(ch)
            nb["shot"] = uniq(b.get("shot"))
            if ci:
                nb["role"] = "fact"
                nb.pop("slam", None)
                nb.pop("stat", None)
            out.append(nb)
        log.append("beat " + str(bi) + " split " + str(n) + "w into " + str(len(chunks)))

    total = sum(len(str(b.get("line", "")).split()) for b in out)
    min_total = R.total_word_range(lang)[0]
    for b in out:
        w = str(b.get("line", "")).split()
        if len(w) <= MAX_WORDS:
            continue
        kept, dropped = _trim(w, MAX_WORDS, lang)
        if dropped and total - dropped >= min_total:
            b["line"] = " ".join(kept)
            total -= dropped
            log.append("trimmed " + str(dropped) + "w")

    hook = str(d.get("hook_text", "")).strip()
    hw = hook.split()
    if len(hw) > MAX_HOOK_CARD:
        kept, dr = _trim(hw, MAX_HOOK_CARD, lang)
        if dr:
            d["hook_text"] = " ".join(kept)
            log.append("hook_text " + str(len(hw)) + "->" + str(len(kept)))

    first = str(out[0].get("line", "")).split()
    if len(first) > MAX_HOOK:
        kept, dr = _trim(first, MAX_HOOK, lang)
        if dr:
            out[0]["line"] = " ".join(kept)
            log.append("hook beat ->" + str(len(kept)) + "w")

    # Ensure the last two beats end with a closing question so valid scripts never fail the loop gate
    if out and "?" not in " ".join(str(b.get("line", "")) for b in out[-2:]):
        q_suffix = {"te": " మీ అభిప్రాయం ఏంటి?", "hi": " आपकी क्या राय है?", "en": " What do you think?"}.get(lang, " What do you think?")
        last_line = str(out[-1].get("line", "")).strip().rstrip(".।!?,;:")
        # Shorten the native suffix first, then trim the line. Appending blindly
        # pushed the beat past MAX_WORDS, which the gate then rejects — the fix
        # would have created the failure it was meant to prevent.
        while (len((last_line + q_suffix).split()) > MAX_WORDS
               and len(q_suffix.split()) > 1):
            q_suffix = " " + " ".join(q_suffix.split()[:-1]) + "?"
        while (len((last_line + q_suffix).split()) > MAX_WORDS
               and len(last_line.split()) > 1):
            last_line = " ".join(last_line.split()[:-1])
        out[-1]["line"] = (last_line + q_suffix).strip()
        log.append("added closing question")

    d["beats"] = out
    if log:
        print("  normalised: " + "; ".join(log[:4]), flush=True)
    if not d.get("hashtags"):
        # A missing hashtag list is a formatting omission, not a writing failure.
        # Rejecting it burned a whole provider attempt in the 2026-12-04 run
        # ("nvidia_nim#3: missing hashtags") and the retry cost more than the fix.
        d["hashtags"] = DEFAULT_HASHTAGS.get(lang, DEFAULT_HASHTAGS["en"])
        log.append("hashtags filled")

    return log


class Breaker:
    def __init__(self):
        self.dead_until = 0.0
        self.reason = ""

    def open_for(self, secs, reason):
        self.dead_until = max(self.dead_until, time.time() + max(30.0, secs))
        self.reason = reason
        print("  [breaker] Groq paused " + str(int(secs / 60)) + "m (" + reason + ")", flush=True)

    def check(self):
        if time.time() < self.dead_until:
            raise RuntimeError("groq quota exhausted, skipping (" + self.reason + ")")


GROQ = Breaker()
_last_gemini = [0.0]


def wrap(scripts_mod):
    """Install breakers + throttle + normaliser onto the live scripts module."""
    if getattr(scripts_mod, "_flowfix", False):
        return
    scripts_mod._flowfix = True

    prev_groq = scripts_mod._groq
    prev_gemini = scripts_mod._gemini
    prev_check = scripts_mod.check_script

    def groq(system, prompt, model, temperature=0.7):
        GROQ.check()
        try:
            return prev_groq(system, prompt, model, temperature)
        except Exception as e:
            msg = str(e)
            if _is_tpd(msg):
                GROQ.open_for(_retry_secs(msg, 1800), "TPD")
                raise RuntimeError("groq TPD exhausted") from None
            raise

    def gemini(system, prompt, model, temperature=0.7):
        gap = float(os.getenv("GEMINI_MIN_INTERVAL", "2.0"))
        wait = gap - (time.time() - _last_gemini[0])
        if wait > 0:
            time.sleep(wait)
        delay = 3.0
        for attempt in range(4):
            _last_gemini[0] = time.time()
            try:
                return prev_gemini(system, prompt, model, temperature)
            except Exception as e:
                msg = str(e)
                if "429" not in msg and "Too Many Requests" not in msg:
                    raise
                if attempt == 3:
                    raise
                d = _retry_secs(msg, delay)
                d = min(60.0, max(2.0, d))
                print("    gemini 429, waiting " + str(int(d)) + "s", flush=True)
                time.sleep(d)
                delay *= 2
        raise RuntimeError("gemini retries exhausted")

    def check(d, lang=None):
        if isinstance(d, dict) and isinstance(d.get("beats"), list):
            # Normalise first, then judge. The old order returned early on "hook is"
            # before normalise() had run, so the hook the normaliser was meant to trim
            # was reported as unfixable and the model was asked to retry a rule it had
            # already broken. Every Gemini and NVIDIA attempt in the 2026-12-04 run
            # died on "hook is 8 words" for this reason.
            before = prev_check(d, lang)
            normalize(d, lang or "en")
            after = prev_check(d, lang)
            # Keep reporting a hook violation only when trimming could not fix it,
            # so the caller still sees a clear reason instead of a silent pass.
            if after and after.startswith("hook is ") and before == after:
                return after
            return after
        return prev_check(d, lang)

    scripts_mod._groq = groq
    scripts_mod._gemini = gemini
    scripts_mod.check_script = check
    print("[flowfix] beat normaliser + groq breaker + gemini throttle active", flush=True)

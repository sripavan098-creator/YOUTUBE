import datetime
import json
import pathlib
import time
from zoneinfo import ZoneInfo

from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload

ROOT = pathlib.Path(__file__).resolve().parent.parent
IST = ZoneInfo("Asia/Kolkata")

# ── Shorts-specific tags always appended to maximize Shorts feed discovery ───
_SHORTS_BOOST_TAGS = ["shorts", "youtubeshorts", "shortsvideo", "viralshorts", "trending"]

# ── Upload resilience ────────────────────────────────────────────────────────
# A resumable upload is a sequence of HTTP requests. chunksize=-1 puts the whole
# file in ONE request, so a single dropped connection loses the entire transfer
# and `.execute()` raises. Chunking makes progress durable: each accepted chunk
# moves the session forward, and a retry resumes from the last byte the server
# acknowledged instead of starting over.
_UPLOAD_CHUNK = 8 * 1024 * 1024      # 8 MiB — multiple of 256 KiB, as the API requires
_UPLOAD_ATTEMPTS = 8                 # whole-transfer retries (resume keeps progress)
_UPLOAD_BACKOFF_MAX = 120            # seconds

# Transient conditions worth retrying. Anything else (quota, auth, invalid
# metadata) fails identically on every attempt, so retrying only wastes time.
_RETRIABLE_STATUS = {408, 429, 500, 502, 503, 504}
_RETRIABLE_NAMES = (
    "ServerNotFoundError", "ConnectionResetError", "ConnectionAbortedError",
    "BrokenPipeError", "TimeoutError", "Timeout", "RemoteDisconnected",
    "IncompleteRead", "ProtocolError", "SSLError", "ResumableUploadError",
    "TransportError", "ServerNotFoundTransportError", "ResponseNotReady",
    "ReadTimeout", "ConnectTimeout", "ChunkedEncodingError",
)


def _upload_status(exc):
    """HTTP status carried by a googleapiclient/httplib2 error, or None."""
    resp = getattr(exc, "resp", None)
    if resp is not None:
        code = getattr(resp, "status", None)
        if code is None and isinstance(resp, dict):
            code = resp.get("status")
        if code:
            try:
                return int(code)
            except (TypeError, ValueError):
                pass
    return None


def _upload_retriable(exc):
    """True when retrying the same upload could plausibly succeed."""
    code = _upload_status(exc)
    if code is not None:
        return code in _RETRIABLE_STATUS
    if type(exc).__name__ in _RETRIABLE_NAMES:
        return True
    # Socket errors surface wrapped; inspect the whole chain.
    seen, cur = set(), exc
    while cur is not None and id(cur) not in seen:
        seen.add(id(cur))
        if isinstance(cur, (ConnectionError, TimeoutError, OSError)):
            return True
        cur = cur.__cause__ or cur.__context__
    return False


def _insert_resumable(request):
    """Drive a resumable insert to completion, resuming across transient failures.

    next_chunk() returns (status, response); None means the chunk was accepted.
    On a retriable failure the request object keeps its session URI, so the next
    attempt continues from the last acknowledged byte.
    """
    last_error = None
    for attempt in range(_UPLOAD_ATTEMPTS):
        try:
            while True:
                status, response = request.next_chunk()
                if response is not None:
                    return response
                if status is not None:
                    pct = int(getattr(status, "progress", lambda: 0)() * 100)
                    print(f"  [yt] upload {pct}%", flush=True)
        except Exception as exc:  # noqa: BLE001 — classified below
            last_error = exc
            if not _upload_retriable(exc) or attempt == _UPLOAD_ATTEMPTS - 1:
                raise
            wait = min(_UPLOAD_BACKOFF_MAX, 2 ** attempt)
            print(f"  [yt] upload interrupted ({type(exc).__name__}: {exc}) "
                  f"-> resume in {wait}s (attempt {attempt + 1}/{_UPLOAD_ATTEMPTS})",
                  flush=True)
            time.sleep(wait)
    raise last_error if last_error else RuntimeError("upload failed")


def _first_comment_yt(lang: str) -> str:
    """Seed comment that the YT algorithm reads in the first hour.

    A question drives replies (comment velocity = ranking signal).
    Posted immediately after upload while the video is still private
    so it's ready the moment the video goes public.
    """
    questions = {
        "te": (
            "మీకు ఇది useful గా అనిపించిందా? 👇 comment చేయండి!\n"
            "🔔 Bell icon నొక్కండి — రోజూ fresh tech news!\n"
            "#TeluguTech #Shorts"
        ),
        "hi": (
            "क्या यह आपके लिए useful था? 👇 comment करें!\n"
            "🔔 Bell icon दबाएं — हर दिन fresh tech news!\n"
            "#HindiTech #Shorts"
        ),
    }
    return questions.get(lang, questions["hi"])


def _credentials(channel):
    tok = json.loads((ROOT / "tokens" / f"yt_{channel}.json").read_text(encoding="utf-8"))
    return Credentials(
        None, refresh_token=tok["refresh_token"], client_id=tok["client_id"],
        client_secret=tok["client_secret"], token_uri="https://oauth2.googleapis.com/token",
        scopes=tok.get("scopes"))


def _service(channel):
    creds = _credentials(channel)
    return build("youtube", "v3", credentials=creds, cache_discovery=False)


def _analytics_service(channel):
    creds = _credentials(channel)
    return build("youtubeAnalytics", "v2", credentials=creds, cache_discovery=False)


def _slot(lcfg, step_min, index):
    """Pick the posting slot for this video.

    4-slot schedule (IST):
      index % 4 == 0  → yt_start   (08:30 morning commute)
      index % 4 == 1  → yt_start_2 (13:00 lunch)
      index % 4 == 2  → yt_start_3 (18:00 post-work)
      index % 4 == 3  → yt_start_4 (21:00 prime time)

    Falls back to 2-slot if yt_start_3/4 not configured, and to 1-slot
    if only yt_start is set — always safe.
    """
    now = datetime.datetime.now(IST)
    slot_keys = ["yt_start", "yt_start_2", "yt_start_3", "yt_start_4"]
    # Build list of configured slots
    slots = [lcfg.get(k) for k in slot_keys]
    slots = [s for s in slots if s]  # drop None / unconfigured

    n = len(slots)                    # 1, 2, or 4
    slot_key = slots[index % n]
    days_ahead = index // n

    h, m = map(int, slot_key.split(":"))
    slot = now.replace(hour=h, minute=m, second=0, microsecond=0)
    slot += datetime.timedelta(days=days_ahead, minutes=step_min * days_ahead)
    while slot < now + datetime.timedelta(minutes=20):
        slot += datetime.timedelta(days=1)
    return slot


def upload(channel, lcfg, step_min, index, script, video, source_url, public_ok=False,
           thumbnail=None):
    """Upload one Short.

    While the Cloud project is unaudited, `public_ok` stays False: the video is
    created private with no publishAt, because the API cannot publish it. Once the
    audit passes, pass True and the same call schedules it for its slot.

    thumbnail: local path to a 1280×720 JPEG to set as the video thumbnail.
               When supplied the thumbnail is uploaded immediately after the video.
    """
    yt = _service(channel)
    slot = _slot(lcfg, step_min, index)

    status = {"privacyStatus": "private", "selfDeclaredMadeForKids": False}
    if public_ok:
        status["publishAt"] = slot.astimezone(datetime.timezone.utc).strftime(
            "%Y-%m-%dT%H:%M:%SZ")

    # ── Build a rich description for SEO ─────────────────────────────────────
    # Use the model's 5-line description; fall back to a constructed one.
    model_desc = str(script.get("description") or "").strip()
    if len(model_desc) >= 80:
        desc_body = model_desc
    else:
        # Construct from fields: hook + keywords + closing question + source + CTA
        hook = str(script.get("hook_text") or script.get("title", "")).strip()
        kw_line = " | ".join(str(t) for t in script.get("search_terms", [])[:4] if t)
        closing_q = ""
        for b in reversed(script.get("beats", [])):
            if "?" in str(b.get("line", "")):
                closing_q = str(b["line"]).strip()
                break
        cta = str(script.get("cta_screen") or lcfg.get("cta", "")).strip()
        parts = [hook]
        if kw_line:
            parts.append(kw_line)
        if closing_q:
            parts.append(closing_q)
        parts.append(f"Source: {source_url}")
        if cta:
            parts.append(cta)
        desc_body = "\n".join(parts)

    # Tags: model's search phrases + hashtag words + Shorts boost tags (deduplicated)
    base_tags = script.get("tags") or [h.lstrip("#") for h in script["hashtags"]][:15]
    seen_tags = {t.lower() for t in base_tags}
    tags = list(base_tags)
    for bt in _SHORTS_BOOST_TAGS:
        if bt not in seen_tags:
            tags.append(bt)
            seen_tags.add(bt)
    # Add channel-specific tags from config
    for ct in lcfg.get("extra_tags", []):
        if ct.lower() not in seen_tags:
            tags.append(ct)
            seen_tags.add(ct.lower())
    tags = tags[:30]  # YT allows up to 500 chars, ~30 short tags fits safely
    kw = ", ".join(script.get("search_terms", [])[:6])
    # Use title_with_hashtags if available (2-3 niche hashtags appended inside the title)
    upload_title = script.get("title_with_hashtags") or script["title"]

    full_description = (
        f"{desc_body}\n\n"
        + (f"{kw}\n\n" if kw else "")
        + f"Source: {source_url}\n\n"
        + " ".join(script["hashtags"])
    )
    # Deduplicate the source line if it's already in desc_body
    if f"Source: {source_url}" in desc_body:
        full_description = (
            f"{desc_body}\n\n"
            + (f"{kw}\n\n" if kw else "")
            + " ".join(script["hashtags"])
        )

    body = {
        "snippet": {
            "title": upload_title[:100],
            "description": full_description[:5000],
            "tags": tags,
            "categoryId": "28",
            "defaultLanguage": lcfg["lang"],
            "defaultAudioLanguage": lcfg["lang"],
        },
        "status": status,
    }

    media = MediaFileUpload(video, chunksize=_UPLOAD_CHUNK, resumable=True,
                            mimetype="video/mp4")
    request = yt.videos().insert(part="snippet,status", body=body, media_body=media)
    resp = _insert_resumable(request)
    video_id = resp["id"]

    # ── Upload custom thumbnail ───────────────────────────────────────────────
    # Thumbnails require the channel to have a verified phone number on YouTube.
    # If that's not done yet this call returns 403; it will silently skip.
    if thumbnail and pathlib.Path(thumbnail).is_file():
        try:
            thumb_media = MediaFileUpload(thumbnail, mimetype="image/jpeg")
            yt.thumbnails().set(videoId=video_id, media_body=thumb_media).execute()
            print(f"  [yt] thumbnail uploaded for {video_id}", flush=True)
        except Exception as e:
            print(f"  [yt] WARNING: thumbnail upload failed (need verified phone?): {e}",
                  flush=True)

    # ── Seed first comment immediately (engagement signal in hour-1) ──────────
    # YouTube's algorithm checks comment velocity in the first hour after publish.
    # Even on a private video, posting now means the comment is ready the moment
    # the video goes public — no delay, full engagement boost.
    try:
        time.sleep(3)  # brief pause so the video resource is fully indexed
        first_comment = _first_comment_yt(lcfg.get("lang", "hi"))
        yt.commentThreads().insert(
            part="snippet",
            body={
                "snippet": {
                    "videoId": video_id,
                    "topLevelComment": {
                        "snippet": {"textOriginal": first_comment}
                    }
                }
            }
        ).execute()
        print(f"  [yt] first comment seeded for {video_id}", flush=True)
    except Exception as e:
        # Non-fatal — comments may be disabled or API quota exceeded. The usual
        # cause is a token minted before youtube.force-ssl was in SCOPES: the API
        # answers 403 "insufficient permissions", which reads like a channel
        # problem but only needs a re-auth. Say so, and say how.
        text = str(e)
        if "403" in text or "insufficient permissions" in text.lower():
            print("  [yt] first comment needs the youtube.force-ssl scope.\n"
                  f"       Re-authorise this channel: python -m pipeline.auth {channel}\n"
                  "       (details: python -m pipeline.doctor)", flush=True)
        else:
            print(f"  [yt] first comment skipped: {e}", flush=True)

    return video_id, slot.isoformat(), status["privacyStatus"]


def publish_now(channel, video_id, slot=None):
    """Flip an already-uploaded private video to public (or schedule it).

    Uses videos.update, which needs the `youtube` or `youtube.force-ssl` scope.
    """
    yt = _service(channel)
    status = {"privacyStatus": "public"}
    if slot:
        status["privacyStatus"] = "private"
        status["publishAt"] = slot
    yt.videos().update(part="status", body={"id": video_id, "status": status}).execute()
    return status

import datetime
import pathlib
import sqlite3
import json

ROOT = pathlib.Path(__file__).resolve().parent.parent
DB = sqlite3.connect(ROOT / "engine.db", check_same_thread=False)

# `stories` is keyed per channel: the same source URL may be covered by both
# channels under different angles, so uniqueness is (channel, url), not url alone.
DB.executescript("""
CREATE TABLE IF NOT EXISTS stories(
    id INTEGER PRIMARY KEY,
    channel TEXT NOT NULL,
    day TEXT, url TEXT, title TEXT, body TEXT,
    layout TEXT, angle_id TEXT, video_path TEXT,
    yt_video_id TEXT, privacy TEXT DEFAULT 'private',
    status TEXT DEFAULT 'new',
    ig_caption TEXT,
    resume_angle TEXT,
    resume_script TEXT,
    UNIQUE(channel, url));
CREATE TABLE IF NOT EXISTS igq(
    id INTEGER PRIMARY KEY,
    story_id INT, channel TEXT, path TEXT, caption TEXT,
    publish_at TEXT, status TEXT DEFAULT 'pending');
CREATE TABLE IF NOT EXISTS longform(
    id INTEGER PRIMARY KEY,
    channel TEXT NOT NULL, day TEXT, yt_video_id TEXT, video_path TEXT,
    UNIQUE(channel, day));
-- A render that exists on disk but has no yt_video_id. Uploads are the flakiest
-- step in the pipeline (network, quota, auth), and re-rendering to recover is
-- expensive, so the video is parked here and retried until it lands.
CREATE TABLE IF NOT EXISTS uploadq(
    id INTEGER PRIMARY KEY,
    story_id INT, channel TEXT NOT NULL, video_path TEXT NOT NULL,
    meta_path TEXT, thumbnail_path TEXT, source_url TEXT,
    attempts INT DEFAULT 0, last_error TEXT,
    next_try TEXT, created TEXT, status TEXT DEFAULT 'pending',
    UNIQUE(story_id, channel));
""")


def seen(channel, url):
    """Skip a story only if this channel already produced it; 'failed' rows retry."""
    row = DB.execute("SELECT status FROM stories WHERE channel=? AND url=?",
                     (channel, url)).fetchone()
    return row is not None and row[0] != "failed"


def add_story(day, channel, url, title, body):
    DB.execute("INSERT OR IGNORE INTO stories(day,channel,url,title,body) VALUES(?,?,?,?,?)",
               (day, channel, url, title, body))
    DB.commit()
    return DB.execute("SELECT id FROM stories WHERE channel=? AND url=?",
                      (channel, url)).fetchone()[0]


def set_status(sid, st):
    DB.execute("UPDATE stories SET status=? WHERE id=?", (st, sid))
    DB.commit()


# Databases created by v2 lack the caption column; add it in place.
try:
    DB.execute("ALTER TABLE stories ADD COLUMN ig_caption TEXT")
    DB.commit()
except Exception:
    pass
for _column in ("resume_angle", "resume_script"):
    try:
        DB.execute(f"ALTER TABLE stories ADD COLUMN {_column} TEXT")
        DB.commit()
    except sqlite3.OperationalError as _error:
        if "duplicate column name" not in str(_error).lower():
            raise


def set_caption(sid, caption):
    DB.execute("UPDATE stories SET ig_caption=? WHERE id=?", (caption, sid))
    DB.commit()


def set_resume_data(sid, angle=None, script=None):
    """Persist production inputs so failed stories can resume without re-angling."""
    updates = []
    values = []
    if angle is not None:
        updates.append("resume_angle=?")
        values.append(json.dumps(angle, ensure_ascii=False))
    if script is not None:
        updates.append("resume_script=?")
        values.append(json.dumps(script, ensure_ascii=False))
    if not updates:
        return
    values.append(sid)
    DB.execute(
        f"UPDATE stories SET {', '.join(updates)} WHERE id=?",
        values,
    )
    DB.commit()


def resume_data(sid):
    row = DB.execute(
        "SELECT resume_angle, resume_script FROM stories WHERE id=?", (sid,)
    ).fetchone()
    if row is None:
        raise LookupError(f"story {sid} not found")
    return tuple(json.loads(value) if value else None for value in row)


def set_produced(sid, layout, angle_id, video_path, yt_video_id, privacy):
    DB.execute("UPDATE stories SET layout=?, angle_id=?, video_path=?, yt_video_id=?, privacy=? "
               "WHERE id=?", (layout, angle_id, video_path, yt_video_id, privacy, sid))
    DB.commit()


def queue_upload(story_id, channel, video_path, meta_path=None, thumbnail_path=None,
                 source_url=None, error=None):
    """Park a rendered-but-unuploaded video so a later pass can retry it."""
    now = datetime.datetime.now().isoformat(timespec="seconds")
    DB.execute(
        "INSERT INTO uploadq(story_id,channel,video_path,meta_path,thumbnail_path,"
        "source_url,attempts,last_error,next_try,created,status) "
        "VALUES(?,?,?,?,?,?,1,?,?,?,'pending') "
        "ON CONFLICT(story_id,channel) DO UPDATE SET "
        "video_path=excluded.video_path, meta_path=excluded.meta_path, "
        "thumbnail_path=excluded.thumbnail_path, source_url=excluded.source_url, "
        "attempts=uploadq.attempts+1, last_error=excluded.last_error, "
        "next_try=excluded.next_try, status='pending'",
        (story_id, channel, str(video_path), meta_path and str(meta_path),
         thumbnail_path and str(thumbnail_path), source_url,
         (str(error)[:500] if error else None), now, now))
    DB.commit()


def upload_queue_due(limit=10):
    """Pending uploads whose backoff has elapsed, oldest first."""
    now = datetime.datetime.now().isoformat(timespec="seconds")
    return DB.execute(
        "SELECT id,story_id,channel,video_path,meta_path,thumbnail_path,source_url,attempts "
        "FROM uploadq WHERE status='pending' AND (next_try IS NULL OR next_try<=?) "
        "ORDER BY id LIMIT ?", (now, limit)).fetchall()


def upload_queue_done(qid, video_id=None):
    DB.execute("UPDATE uploadq SET status='done', last_error=NULL WHERE id=?", (qid,))
    DB.commit()


def upload_queue_retry(qid, error, delay_min=15, max_attempts=12):
    """Reschedule a failed upload with linear backoff; give up after max_attempts."""
    row = DB.execute("SELECT attempts FROM uploadq WHERE id=?", (qid,)).fetchone()
    attempts = (row[0] if row else 0) + 1
    if attempts >= max_attempts:
        DB.execute("UPDATE uploadq SET status='dead', attempts=?, last_error=? WHERE id=?",
                   (attempts, str(error)[:500], qid))
    else:
        nxt = (datetime.datetime.now()
               + datetime.timedelta(minutes=delay_min * attempts)
               ).isoformat(timespec="seconds")
        DB.execute("UPDATE uploadq SET attempts=?, last_error=?, next_try=? WHERE id=?",
                   (attempts, str(error)[:500], nxt, qid))
    DB.commit()


def upload_queue_size():
    row = DB.execute("SELECT COUNT(*) FROM uploadq WHERE status='pending'").fetchone()
    return row[0] if row else 0


def recent_layouts(channel, n=3):
    rows = DB.execute(
        "SELECT layout FROM stories WHERE channel=? AND layout IS NOT NULL "
        "ORDER BY id DESC LIMIT ?", (channel, n)).fetchall()
    return [r[0] for r in rows]


def week_stories(since, channel):
    return DB.execute(
        "SELECT id,day,title FROM stories WHERE channel=? AND day>=? AND status='done' "
        "ORDER BY day DESC", (channel, since)).fetchall()


def private_backlog():
    return DB.execute(
        "SELECT id,channel,url,title,video_path FROM stories "
        "WHERE yt_video_id IS NOT NULL AND privacy='private'").fetchall()


def queue_ig(sid, channel, path, cap, at):
    DB.execute("INSERT INTO igq(story_id,channel,path,caption,publish_at) VALUES(?,?,?,?,?)",
               (sid, channel, path, cap, at))
    DB.commit()


def due_ig(now_iso):
    return DB.execute(
        "SELECT id,story_id,channel,path,caption FROM igq "
        "WHERE status='pending' AND publish_at<=?", (now_iso,)).fetchall()


def mark_ig(row_id, st):
    DB.execute("UPDATE igq SET status=? WHERE id=?", (st, row_id))
    DB.commit()


def add_longform(channel, day, yt_video_id, video_path):
    DB.execute("INSERT OR REPLACE INTO longform(channel,day,yt_video_id,video_path) "
               "VALUES(?,?,?,?)", (channel, day, yt_video_id, video_path))
    DB.commit()


def count_longform(channel, since):
    return DB.execute("SELECT COUNT(*) FROM longform WHERE channel=? AND day>=?",
                      (channel, since)).fetchone()[0]


def built_longform_today(channel, day):
    """Guards against a daemon restart uploading a second long-form the same day."""
    return DB.execute("SELECT 1 FROM longform WHERE channel=? AND day=?",
                      (channel, day)).fetchone() is not None


def set_privacy(sid, privacy):
    DB.execute("UPDATE stories SET privacy=? WHERE id=?", (privacy, sid))
    DB.commit()


# ---------------------------------------------------------------- v4: learning + dedupe
DB.execute("CREATE TABLE IF NOT EXISTS perf(sid INTEGER PRIMARY KEY, channel TEXT, archetype TEXT, "
           "layout TEXT, views INT DEFAULT 0, likes INT DEFAULT 0, comments INT DEFAULT 0, "
           "checked_at TEXT, engaged_views INT, average_view_percentage REAL, "
           "average_view_duration REAL, subscribers_gained INT)")
_perf_columns = {row[1] for row in DB.execute("PRAGMA table_info(perf)")}
for _name, _type in (
    ("engaged_views", "INT"),
    ("average_view_percentage", "REAL"),
    ("average_view_duration", "REAL"),
    ("subscribers_gained", "INT"),
):
    if _name not in _perf_columns:
        DB.execute(f"ALTER TABLE perf ADD COLUMN {_name} {_type}")
try:
    DB.execute("ALTER TABLE stories ADD COLUMN archetype TEXT")
except Exception:
    pass
DB.commit()


def set_archetype(sid, archetype):
    DB.execute("UPDATE stories SET archetype=? WHERE id=?", (archetype, sid))
    DB.commit()


def recent_titles(channel, days=14):
    """Source titles this channel produced lately, to keep it from repeating a topic."""
    import datetime
    since = (datetime.date.today() - datetime.timedelta(days=days)).isoformat()
    return [r[0] for r in DB.execute(
        "SELECT title FROM stories WHERE channel=? AND day>=? AND status IN ('done','new')",
        (channel, since)).fetchall()]


def uploaded_stories(min_age_days=1):
    import datetime
    until = (datetime.date.today() - datetime.timedelta(days=min_age_days)).isoformat()
    return DB.execute(
        "SELECT id, channel, yt_video_id, archetype, layout, day FROM stories "
        "WHERE yt_video_id IS NOT NULL AND day<=? AND status='done'", (until,)).fetchall()


def save_perf(sid, channel, archetype, layout, views, likes, comments, engaged_views=None,
              average_view_percentage=None, average_view_duration=None,
              subscribers_gained=None):
    import datetime
    DB.execute(
        "INSERT INTO perf(sid,channel,archetype,layout,views,likes,comments,"
        "checked_at,engaged_views,average_view_percentage,average_view_duration,"
        "subscribers_gained) VALUES(?,?,?,?,?,?,?,?,?,?,?,?) "
        "ON CONFLICT(sid) DO UPDATE SET channel=excluded.channel,"
        "archetype=excluded.archetype,layout=excluded.layout,views=excluded.views,"
        "likes=excluded.likes,comments=excluded.comments,checked_at=excluded.checked_at,"
        "engaged_views=COALESCE(excluded.engaged_views,perf.engaged_views),"
        "average_view_percentage=COALESCE(excluded.average_view_percentage,"
        "perf.average_view_percentage),"
        "average_view_duration=COALESCE(excluded.average_view_duration,"
        "perf.average_view_duration),"
        "subscribers_gained=COALESCE(excluded.subscribers_gained,perf.subscribers_gained)",
        (sid, channel, archetype, layout, views, likes, comments,
         datetime.datetime.now().isoformat(timespec="seconds"), engaged_views,
         average_view_percentage, average_view_duration, subscribers_gained))
    DB.commit()


def perf_rows(channel):
    return DB.execute(
        "SELECT archetype, layout, views, likes, comments, engaged_views, "
        "average_view_percentage, average_view_duration, subscribers_gained "
        "FROM perf WHERE channel=?",
        (channel,)).fetchall()

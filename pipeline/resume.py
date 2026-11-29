"""Resume failed story production using persisted angles and scripts.

    python -m pipeline.resume --only te
    python -m pipeline.resume --only te --limit 1
"""
import argparse
import datetime
import json
import pathlib

from pipeline import audio, db, langfix, main as M, motion, publish_yt, render, scripts
from pipeline import visuals, voice

ROOT = pathlib.Path(__file__).resolve().parent.parent


def _saved_work(sid, story, channel, lcfg):
    angle, script = db.resume_data(sid)
    if angle is None:
        angles = scripts.propose_angles(story, M.CFG)
        if not angles:
            raise RuntimeError("angle generation returned no angles")
        angle = angles[0]
        db.set_resume_data(sid, angle=angle)

    archetype = script.get("archetype") if script else None
    if script is None:
        archetype = M.learn.pick_archetype(
            channel, M._recent_archetypes(channel)
        )
        script = scripts.write_script(
            story, angle, lcfg, M.CFG, archetype=archetype
        )
        script["archetype"] = archetype
        db.set_resume_data(sid, script=script)
    return angle, script, archetype


def resume_story(row):
    sid, day, url, title, body, yt_video_id, video_path, privacy, layout, angle_id = row
    channel = db.DB.execute(
        "SELECT channel FROM stories WHERE id=?", (sid,)
    ).fetchone()[0]
    lcfg = M.CFG["channels"][channel]
    story = {"url": url, "title": title, "body": body}
    print(f"\n--- resuming story {sid}/{channel}: {title[:60]}", flush=True)

    angle, script, archetype = _saved_work(sid, story, channel, lcfg)
    (ROOT / "out").mkdir(exist_ok=True)
    video = pathlib.Path(video_path) if video_path else ROOT / "out" / f"{sid}_{channel}.mp4"
    thumbnail = ROOT / "out" / f"{sid}_{channel}_thumb.jpg"

    if not video.is_file():
        raw_mp3 = ROOT / "out" / f"{sid}_{channel}.raw.mp3"
        mp3 = ROOT / "out" / f"{sid}_{channel}.mp3"
        words_json = ROOT / "out" / f"{sid}_{channel}.json"
        words, beats, duration = voice.synth_beats(
            script["beats"], lcfg, ROOT / "out" / f"vo_{sid}_{channel}", raw_mp3
        )
        words_json.write_text(
            json.dumps(words, ensure_ascii=False, allow_nan=False), encoding="utf-8"
        )
        starts = [start for start, _ in beats]
        cues = audio.default_cues(
            starts, [beat["role"] for beat in script["beats"]]
        )
        for beat, (start, _) in zip(script["beats"], beats):
            if beat.get("slam") or beat.get("stat"):
                cues.append((start + 0.2, "pop"))
        duration = audio.finish(
            raw_mp3, mp3, starts, duration,
            sfx=M.CFG.get("sfx", True),
            music_volume=M.CFG.get("music_volume", 0.16),
            cues=cues,
        )
        enhanced = ROOT / "out" / f"{sid}_{channel}.enhanced.mp3"
        final_mp3 = motion.enhance_audio(
            mp3, starts, enhanced,
            music_dir=str(ROOT / "assets" / "music"),
        )
        if final_mp3 != mp3:
            mp3 = pathlib.Path(final_mp3)
        langfix.audio_gate(str(mp3), script["script"], lcfg["lang"])

        recent = db.recent_layouts(channel)
        layout = layout or scripts.pick_layout(
            recent, M.CFG["layouts"], preferred=script.get("story_format")
        )
        shots = visuals.fetch_shots(
            script["shots"], ROOT / "out" / f"shots_{sid}_{channel}"
        )
        video, thumbnail, _ = render.render(
            sid, channel, lcfg, script, str(mp3), str(words_json),
            duration, shots, layout, beats=beats,
        )
        video = pathlib.Path(video)

    metadata = {
        "title": script["title"],
        "description": script.get("description", ""),
        "hashtags": script.get("hashtags", []),
        "tags": script.get("tags", []),
        "search_terms": script.get("search_terms", []),
        "archetype": archetype,
    }
    (ROOT / "out" / f"{sid}_{channel}.meta.json").write_text(
        json.dumps(metadata, ensure_ascii=False, allow_nan=False), encoding="utf-8"
    )

    marker = ROOT / "out" / f"{sid}_{channel}.uploaded.json"
    if marker.is_file():
        uploaded = json.loads(marker.read_text(encoding="utf-8"))
        yt_video_id = uploaded.get("id") or yt_video_id
        privacy = uploaded.get("privacy") or privacy or "private"
    elif not yt_video_id:
        try:
            yt_video_id, slot, privacy = publish_yt.upload(
                channel, lcfg, M.CFG["yt_step_min"], 0,
                M._clean_dict(script), str(video), url,
                M.CFG.get("yt_public_after_audit", False),
                thumbnail=str(thumbnail) if (thumbnail and pathlib.Path(thumbnail).is_file()) else None,
            )
            marker.write_text(
                json.dumps({"id": yt_video_id, "privacy": privacy}),
                encoding="utf-8",
            )
            print(f"  YT {yt_video_id} {privacy} {slot}", flush=True)
        except Exception as error:
            privacy = privacy or "private"
            print(f"  YT upload failed: {error} (render kept in out/)", flush=True)

    db.set_archetype(sid, archetype)
    db.set_produced(
        sid, layout, angle.get("angle_id") or angle_id,
        str(video), yt_video_id, privacy or "private",
    )
    db.set_caption(sid, script.get("ig_caption") or f"#shorts #{channel}")
    db.set_status(sid, "done")
    print(f"  resumed story {sid}/{channel}", flush=True)


def _queue_instagram(sid, channel, video, caption):
    existing = db.DB.execute(
        "SELECT 1 FROM igq WHERE story_id=? AND channel=? "
        "AND status IN ('pending', 'done')",
        (sid, channel),
    ).fetchone()
    if existing:
        return

    today = datetime.date.today().isoformat()
    slots = M._ig_slots(today, M.CFG.get("ig_daily", 3))
    occupied = {
        row[0] for row in db.DB.execute(
            "SELECT publish_at FROM igq WHERE publish_at LIKE ? "
            "AND status IN ('pending', 'done')",
            (today + "%",),
        ).fetchall()
    }
    slot = next((candidate for candidate in slots if candidate not in occupied), None)
    if slot is None:
        print(f"  IG queue full for {today}; story {sid} not queued", flush=True)
        return
    db.queue_ig(sid, channel, str(video), caption, slot)
    print(f"  IG queued for {slot}", flush=True)


def main(argv=None):
    parser = argparse.ArgumentParser(description="Resume failed video production.")
    parser.add_argument("--only", choices=tuple(M.CFG["channels"]), default="te")
    parser.add_argument("--limit", type=int, default=0)
    args = parser.parse_args(argv)
    if args.limit < 0:
        parser.error("--limit must be zero or a positive integer")

    channel = args.only
    rows = db.DB.execute(
        "SELECT id, day, url, title, body, yt_video_id, video_path, privacy, "
        "layout, angle_id FROM stories WHERE channel=? AND status='failed' "
        "ORDER BY id DESC",
        (channel,),
    ).fetchall()
    if args.limit:
        rows = rows[:args.limit]
    if not rows:
        print(f"nothing unfinished for {channel}")
        return

    print(f"resuming {len(rows)} failed stories for {channel}", flush=True)
    for row in rows:
        try:
            resume_story(row)
            completed = db.DB.execute(
                "SELECT video_path, ig_caption FROM stories WHERE id=?",
                (row[0],),
            ).fetchone()
            if completed and completed[0]:
                _queue_instagram(
                    row[0], channel, completed[0],
                    completed[1] or f"#shorts #{channel}",
                )
        except Exception as error:
            db.set_status(row[0], "failed")
            print(f"  story {row[0]} still failing: {error}", flush=True)


if __name__ == "__main__":
    main()

from pipeline.ffmpeg import ffmpeg_bin as _ffmpeg_bin, ffmpeg_available

FF = _ffmpeg_bin()

import json
import math
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile

from pipeline import motion

ROOT = pathlib.Path(__file__).resolve().parent.parent
REMOTION = ROOT / "remotion"

# Editorial layout label -> (Remotion composition, width, height).
# GuluShort is the only composition the pipeline actually renders today; the
# Short* layouts are registered but not driven by this map. Long-form uses
# GuluLong, which is GuluShort at 16:9.
COMPOSITIONS = {
    "list": ("GuluShort", 1080, 1920),
    "explainer": ("GuluShort", 1080, 1920),
    "versus": ("GuluShort", 1080, 1920),
    "timeline": ("GuluShort", 1080, 1920),
    "long": ("GuluLong", 1920, 1080),
    "longform": ("GuluLong", 1920, 1080),
}
DEFAULT_COMPOSITION = ("GuluShort", 1080, 1920)

FPS = 30
TAIL = 0.6          # must match calculateMetadata in remotion/src/Root.tsx
FALLBACK_CUT = 4.0  # seconds per scene when no beat timings are supplied (long-form)
RENDER_CHUNK_FRAMES = 150


def npx_bin():
    exe = shutil.which("npx.cmd") if sys.platform == "win32" else shutil.which("npx")
    return exe or ("npx.cmd" if sys.platform == "win32" else "npx")


def _scenes(shot_paths, beats, duration):
    """Pair every cut with a media file (None = poster). Beats come from voice.synth_beats;
    without them (long-form) cut on a fixed rhythm and cycle through the footage."""
    total = duration + TAIL
    had_beats = bool(beats)
    if not beats:
        n = max(1, int(total // FALLBACK_CUT))
        step = total / n
        beats = [(i * step, (i + 1) * step) for i in range(n)]
    real = [p for p in shot_paths if p]
    out = []
    for i, (s, e) in enumerate(beats):
        if had_beats and i < len(shot_paths):
            src = shot_paths[i]
        else:
            src = real[i % len(real)] if real else None
        out.append((src, s, e))
    out[-1] = (out[-1][0], out[-1][1], total)  # the last scene runs through the tail
    return out


def _slam_time(word, words, s, e):
    """When the slammed word is actually spoken inside its beat."""
    strip = ".,!?।…\"'“”‘’():;-"
    key = word.strip(strip)
    for w in words:
        if s - 0.05 <= w["start"] < e and w["text"].strip(strip) == key:
            return w["start"]
    return None


def _prep_clip(src, dst, seconds, width=1080, height=1920):
    """Normalise a clip to exactly one scene: `width`x`height`, 30fps, silent, looped or
    trimmed to length. Rendering identical, pre-cut clips keeps Remotion fast and means a
    short stock clip can never freeze on its last frame."""
    subprocess.run(
        [FF, "-v", "error", "-y", "-stream_loop", "-1", "-i", str(src),
         "-t", f"{seconds + motion.SCENE_TAIL_SECONDS:.2f}", "-an",
         "-vf", (f"scale={width}:{height}:force_original_aspect_ratio=increase,"
                 f"crop={width}:{height},fps={FPS}"),
         "-c:v", "libx264", "-preset", "veryfast", "-crf", "21", "-pix_fmt", "yuv420p", "-movflags", "+faststart",
         str(dst)], check=True)


def _decodable_visual(src):
    path = pathlib.Path(src)
    if not path.is_file() or path.stat().st_size == 0:
        return False
    try:
        result = subprocess.run(
            [FF, "-v", "error", "-i", str(path), "-map", "0:v:0",
             "-frames:v", "1", "-f", "null", "-"],
            capture_output=True, text=True, timeout=30,
        )
    except subprocess.TimeoutExpired:
        return False
    return result.returncode == 0


def _is_valid_video(path):
    result = subprocess.run(
        [
            "ffprobe", "-v", "error", "-select_streams", "v:0",
            "-show_entries", "format=duration",
            "-of", "default=noprint_wrappers=1:nokey=1", str(path),
        ],
        capture_output=True, text=True, timeout=30,
    )
    if result.returncode != 0:
        return False
    try:
        duration = float(result.stdout.strip())
    except ValueError:
        return False
    return math.isfinite(duration) and duration > 0.1


def _prepare_video(src, dst, seconds, width=1080, height=1920):
    dst = pathlib.Path(dst)
    if dst.exists():
        if _is_valid_video(dst):
            return dst
        dst.unlink()

    if not _is_valid_video(src):
        return None

    try:
        _prep_clip(src, dst, seconds, width=width, height=height)
    except subprocess.CalledProcessError as error:
        print(f"  video transcode failed for {src}: {error}", flush=True)

    if dst.is_file() and _is_valid_video(dst):
        return dst
    dst.unlink(missing_ok=True)

    source = pathlib.Path(src)
    fallback = dst.with_name(f"{dst.stem}_source{source.suffix.lower()}")
    shutil.copy2(source, fallback)
    if _is_valid_video(fallback):
        return fallback
    fallback.unlink(missing_ok=True)
    return None


def _prepare_still(src, dst, seconds, motion_enabled, aggressive=False, reverse=False,
                   width=1080, height=1920):
    dst = pathlib.Path(dst)
    if dst.exists() and not _is_valid_video(dst):
        dst.unlink()
    if motion_enabled:
        made = pathlib.Path(motion.still_to_clip(
            src, dst, seconds, aggressive=aggressive, reverse=reverse,
            width=width, height=height,
        ))
        if made.suffix.lower() == ".mp4":
            if _is_valid_video(made):
                return made, "video"
            made.unlink(missing_ok=True)
        dst.unlink(missing_ok=True)
    else:
        made = dst.with_suffix(pathlib.Path(src).suffix.lower())
        shutil.copy2(src, made)

    if made.is_file() and _decodable_visual(made):
        return made, "image"

    fallback = dst.with_suffix(pathlib.Path(src).suffix.lower())
    if fallback != made:
        shutil.copy2(src, fallback)
        if _decodable_visual(fallback):
            return fallback, "image"
        fallback.unlink(missing_ok=True)
    return None, None


def _poster_scene(sc, index, meta, use_meta, script):
    sc.update(
        src="",
        kind="poster",
        posterText=meta[index].get("line", "") if use_meta else script.get("title", ""),
        posterKeyword=meta[index].get("shot", "") if use_meta else "",
    )


def _frame_ranges(total_frames, chunk_frames=RENDER_CHUNK_FRAMES):
    return [
        (start, min(start + chunk_frames, total_frames) - 1)
        for start in range(0, total_frames, chunk_frames)
    ]


def _render_command(comp, output, props, frame_range=None):
    command = [
        npx_bin(), "remotion", "render", comp, str(output), f"--props={props}",
        "--codec=h264", "--crf=20", "--concurrency=1",
        "--offthreadvideo-cache-size-in-bytes=16777216", "--offthreadvideo-video-threads=1",
        "--overwrite", "--log=error",
    ]
    if frame_range:
        command.extend(["--frames", f"{frame_range[0]}-{frame_range[1]}"])
    return command


def _render_chunks(comp, output, props, audio, total_frames):
    props_path = pathlib.Path(props)
    props_json = props_path.read_text(encoding="utf-8")
    assets_dir = props_path.parent
    with tempfile.TemporaryDirectory(prefix="render_chunks_") as tmp:
        temp = pathlib.Path(tmp)
        remotion_tmp = temp / "remotion_tmp"
        remotion_tmp.mkdir()
        remotion_env = os.environ.copy()
        for key in ("TMPDIR", "TMP", "TEMP"):
            remotion_env[key] = str(remotion_tmp)
        assets_backup = temp / "assets"
        shutil.copytree(assets_dir, assets_backup)
        chunks = []
        for index, frame_range in enumerate(_frame_ranges(total_frames)):
            assets_dir.mkdir(parents=True, exist_ok=True)
            for asset in assets_backup.iterdir():
                if asset.is_file():
                    shutil.copy2(asset, assets_dir / asset.name)
            chunk = temp / f"chunk_{index:03d}.mp4"
            chunk_props = temp / f"props_{index:03d}.json"
            chunk_props.write_text(props_json, encoding="utf-8")
            subprocess.run(
                _render_command(comp, chunk, chunk_props, frame_range),
                cwd=str(REMOTION), check=True, env=remotion_env,
            )
            if not chunk.exists() or chunk.stat().st_size == 0:
                raise RuntimeError(f"Remotion produced no frames for {frame_range}")
            video_only = temp / f"video_{index:03d}.mp4"
            subprocess.run(
                [FF, "-v", "error", "-y", "-i", str(chunk),
                 "-map", "0:v:0", "-c:v", "copy", "-an", str(video_only)],
                check=True,
            )
            chunks.append(video_only)

        concat_list = temp / "concat.txt"
        concat_list.write_text(
            "".join(f"file '{chunk.as_posix()}'\n" for chunk in chunks),
            encoding="utf-8",
        )
        stitched = temp / "stitched.mp4"
        subprocess.run(
            [FF, "-v", "error", "-y", "-f", "concat", "-safe", "0",
             "-i", str(concat_list), "-c", "copy", str(stitched)],
            check=True,
        )
        subprocess.run(
            [FF, "-v", "error", "-y", "-i", str(stitched), "-i", str(audio),
             "-map", "0:v:0", "-map", "1:a:0", "-c:v", "copy", "-c:a", "aac",
             "-b:a", "192k", "-movflags", "+faststart", str(temp / "final.mp4")],
            check=True,
        )
        shutil.move(str(temp / "final.mp4"), str(output))


def render(sid, channel, lcfg, script, mp3, words_json, duration, shot_paths, layout,
           beats=None, composition=None):
    """Render one video.

    `layout` is the editorial treatment label (list/explainer/versus/timeline)
    used by the scheduler and the learning loop — it is NOT a composition id.
    `composition` selects the Remotion composition when the caller wants a
    format other than the vertical default, e.g. "longform" for 16:9.
    """
    comp, width, height = COMPOSITIONS.get(
        composition or layout, DEFAULT_COMPOSITION)
    pub = REMOTION / "public" / "a" / str(sid) / channel
    if pub.exists():
        shutil.rmtree(pub)
    pub.mkdir(parents=True, exist_ok=True)
    shutil.copy(mp3, pub / "v.mp3")

    words = json.loads(pathlib.Path(words_json).read_text(encoding="utf-8"))
    meta = script.get("beats") or []
    use_meta = bool(beats) and len(meta) == len(beats)
    scenes = []
    for i, (src, s, e) in enumerate(_scenes(shot_paths, beats, duration)):
        sc = {"start": round(s, 3), "end": round(e, 3)}
        if src and not _decodable_visual(src):
            print(f"  unusable visual for scene {i}; using poster", flush=True)
            src = None
        if not src:
            _poster_scene(sc, i, meta, use_meta, script)
        elif str(src).lower().endswith((".mp4", ".mov", ".webm")):
            prepared = _prepare_video(src, pub / f"s{i}.mp4", e - s,
                                      width=width, height=height)
            if prepared:
                sc.update(
                    src=f"a/{sid}/{channel}/{prepared.name}",
                    kind="video",
                )
            else:
                _poster_scene(sc, i, meta, use_meta, script)
        else:
            made, kind = _prepare_still(
                src, pub / f"s{i}.mp4", e - s,
                motion_enabled=os.getenv("MOTION_STILLS", "1") == "1",
                aggressive=(i == 0),
                reverse=(i % 2 == 1),
                width=width, height=height,
            )
            if made:
                sc.update(src=f"a/{sid}/{channel}/{made.name}", kind=kind)
            else:
                _poster_scene(sc, i, meta, use_meta, script)
        if use_meta:
            b = meta[i]
            sc["role"] = b.get("role") or ("hook" if i == 0 else "fact")
            sc["shake"] = sc["role"] in ("rehook", "payoff") or bool(b.get("shake"))
            if i and b.get("slam"):
                sc["slam"] = b["slam"]
                at = _slam_time(b["slam"], words, s, e)
                if at is not None:
                    sc["slamAt"] = round(at, 3)
            if i and b.get("stat"):
                sc["stat"] = str(b["stat"])
        scenes.append(sc)

    for i, scene in enumerate(scenes):
        if scene["kind"] != "video":
            continue
        scene_path = pub / pathlib.Path(scene["src"]).name
        if not _is_valid_video(scene_path):
            scene_path.unlink(missing_ok=True)
            _poster_scene(scene, i, meta, use_meta, script)

    props = {
        "lang": lcfg["lang"],
        "brandName": lcfg["brand"],
        "color": lcfg["color"],
        "accent": lcfg["accent"],
        "headline": script["title"],
        "hook": script.get("hook_text") or script["title"],
        "emphasis": script.get("emphasis", []),
        "cta": script.get("cta_screen") or script.get("cta_text") or lcfg["cta"],
        "audio": f"a/{sid}/{channel}/v.mp3",
        "audioDuration": duration,
        "words": words,
        "nudge": lcfg.get("nudge", ""),
        "scenes": scenes,
        "shots": [s["src"] for s in scenes if s["src"]],
    }
    props["width"] = width
    props["height"] = height
    props["handle"] = lcfg.get("handle", "")
    props["mascot"] = {"size": 96, "opacity": 0.9, "show": True, "cap": True}
    props["endCard"] = True
    def _clean_json(v):
        if isinstance(v, float) and (math.isnan(v) or math.isinf(v)):
            return 0
        if isinstance(v, dict):
            return {k: _clean_json(val) for k, val in v.items()}
        if isinstance(v, list):
            return [_clean_json(val) for val in v]
        return v

    props_file = pub / "props.json"
    props_file.write_text(json.dumps(_clean_json(props), ensure_ascii=False, allow_nan=False), encoding="utf-8")

    out = ROOT / "out" / f"{sid}_{channel}.mp4"
    out.parent.mkdir(parents=True, exist_ok=True)

    total_frames = math.ceil((duration + TAIL) * FPS)
    if total_frames > RENDER_CHUNK_FRAMES:
        _render_chunks(comp, out, props_file, pub / "v.mp3", total_frames)
    else:
        subprocess.run(
            _render_command(comp, out, props_file),
            cwd=str(REMOTION), check=True,
        )
    if not out.exists() or out.stat().st_size == 0:
        raise RuntimeError(f"render produced no output for {sid}/{channel}")

    # ── Thumbnails: designed card via thumbnail.py (falls back to ffmpeg) ───
    try:
        from pipeline.thumbnail import make_thumbnails
        yt_thumb, ig_cover = make_thumbnails(sid, channel, lcfg, script, str(out))
    except Exception as e:
        print(f"  [thumb] thumbnail.py error ({e}), falling back to ffmpeg", flush=True)
        yt_thumb, ig_cover = None, None

    # Hard ffmpeg fallback if everything else failed
    if not yt_thumb:
        thumb_path = ROOT / "out" / f"{sid}_{channel}_thumb.jpg"
        try:
            subprocess.run(
                [FF, "-v", "error", "-y", "-ss", "0.5", "-i", str(out),
                 "-frames:v", "1", "-q:v", "2",
                 "-vf", "scale=1280:720:force_original_aspect_ratio=decrease,"
                        "pad=1280:720:(ow-iw)/2:(oh-ih)/2:color=black",
                 str(thumb_path)],
                check=True, timeout=30,
            )
            yt_thumb = str(thumb_path)
        except Exception as e:
            print(f"  [thumb] WARNING: ffmpeg fallback also failed: {e}", flush=True)

    return str(out), yt_thumb, ig_cover

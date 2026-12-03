"""Single source of truth for the ffmpeg executable.

Bare "ffmpeg" fails on any machine without it installed. The imageio-ffmpeg
wheel ships a static build, so the pipeline stays runnable without apt.
"""
import shutil

_cached = None


def ffmpeg_bin() -> str:
    global _cached
    if _cached:
        return _cached
    exe = shutil.which("ffmpeg")
    if not exe:
        try:
            import imageio_ffmpeg
            exe = imageio_ffmpeg.get_ffmpeg_exe()
        except Exception:
            exe = "ffmpeg"
    _cached = exe
    return exe


def ffmpeg_available() -> bool:
    """True when a usable binary was resolved (a real path, not the fallback)."""
    exe = ffmpeg_bin()
    return exe != "ffmpeg" or shutil.which("ffmpeg") is not None

import pathlib
import re
import unittest

from pipeline import ffmpeg


class FfmpegResolutionTests(unittest.TestCase):
    def test_bin_is_a_usable_executable(self):
        exe = ffmpeg.ffmpeg_bin()
        self.assertTrue(pathlib.Path(exe).is_file(), f"not a file: {exe}")
        self.assertTrue(exe.endswith("ffmpeg") or "ffmpeg" in pathlib.Path(exe).name)

    def test_result_is_cached(self):
        self.assertIs(ffmpeg.ffmpeg_bin(), ffmpeg.ffmpeg_bin())

    def test_no_module_calls_bare_ffmpeg(self):
        # Bare "ffmpeg" only works when it happens to be on PATH; the helper
        # falls back to the imageio-ffmpeg wheel. Every subprocess call must
        # go through it.
        root = pathlib.Path(__file__).resolve().parents[1] / "pipeline"
        offenders = []
        for path in root.glob("*.py"):
            if path.name == "ffmpeg.py":
                continue
            for lineno, line in enumerate(path.read_text().splitlines(), 1):
                if re.search(r'\[\s*"ffmpeg"\s*,', line):
                    offenders.append(f"{path.name}:{lineno}")
        self.assertEqual(offenders, [])


if __name__ == "__main__":
    unittest.main()

import pathlib
import tempfile
import unittest
from unittest.mock import Mock, patch

from pipeline import render


class RenderVisualTests(unittest.TestCase):
    def test_prepared_clips_put_mp4_index_at_front(self):
        with patch.object(render.subprocess, "run") as run:
            render._prep_clip("source.mp4", "scene.mp4", 2.0)

        command = run.call_args.args[0]
        self.assertIn("-movflags", command)
        self.assertIn("+faststart", command)

    def test_is_valid_video_requires_successful_probe_and_duration(self):
        with patch.object(
            render.subprocess, "run",
            return_value=Mock(returncode=0, stdout="0.5\n"),
        ) as run:
            self.assertTrue(render._is_valid_video("clip.mp4"))
        self.assertEqual(
            run.call_args.args[0],
            [
                "ffprobe", "-v", "error", "-select_streams", "v:0",
                "-show_entries", "format=duration",
                "-of", "default=noprint_wrappers=1:nokey=1", "clip.mp4",
            ],
        )

        for result in (
            Mock(returncode=1, stdout="1.0"),
            Mock(returncode=0, stdout="0.1"),
            Mock(returncode=0, stdout="N/A"),
        ):
            with self.subTest(result=result), patch.object(
                render.subprocess, "run", return_value=result,
            ):
                self.assertFalse(render._is_valid_video("clip.mp4"))

    def test_invalid_transcode_is_removed_and_valid_source_is_used(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            source = pathlib.Path(temp_dir) / "source.mp4"
            output = pathlib.Path(temp_dir) / "s0.mp4"
            source.write_bytes(b"source")
            output.write_bytes(b"corrupt")

            def valid(path):
                return pathlib.Path(path).name in {"source.mp4", "s0_source.mp4"}

            with patch.object(render, "_is_valid_video", side_effect=valid), patch.object(
                render, "_prep_clip",
                side_effect=lambda src, dst, seconds, **_: pathlib.Path(dst).write_bytes(
                    b"corrupt"
                ),
            ):
                prepared = render._prepare_video(source, output, 2.0)

            self.assertEqual(prepared, pathlib.Path(temp_dir) / "s0_source.mp4")
            self.assertFalse(output.exists())
            self.assertEqual(prepared.read_bytes(), b"source")

    def test_invalid_still_transcode_falls_back_to_image(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            source = pathlib.Path(temp_dir) / "source.jpg"
            source.write_bytes(b"image")
            output = pathlib.Path(temp_dir) / "s0.mp4"

            def transcode(src, dst, seconds, **kwargs):
                pathlib.Path(dst).write_bytes(b"corrupt")
                return dst

            with patch.object(render.motion, "still_to_clip", side_effect=transcode), \
                    patch.object(render, "_is_valid_video", return_value=False), \
                    patch.object(render, "_decodable_visual", return_value=True):
                prepared, kind = render._prepare_still(
                    source, output, 2.0, motion_enabled=True
                )

            self.assertEqual(kind, "image")
            self.assertEqual(prepared.suffix, ".jpg")
            self.assertFalse(output.exists())
            self.assertTrue(prepared.is_file())

    def test_missing_visual_is_not_decodable(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            missing = pathlib.Path(temp_dir) / "missing.jpg"
            with patch.object(render.subprocess, "run") as run:
                self.assertFalse(render._decodable_visual(missing))
            run.assert_not_called()

    def test_visual_must_decode_a_frame(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            image = pathlib.Path(temp_dir) / "image.jpg"
            image.write_bytes(b"image")
            with patch.object(render.subprocess, "run", return_value=Mock(returncode=0)) as run:
                self.assertTrue(render._decodable_visual(image))
                self.assertIn("-frames:v", run.call_args.args[0])

            with patch.object(render.subprocess, "run", return_value=Mock(returncode=1)):
                self.assertFalse(render._decodable_visual(image))

    def test_frame_ranges_cover_the_video_without_overlap(self):
        self.assertEqual(
            render._frame_ranges(401, chunk_frames=180),
            [(0, 179), (180, 359), (360, 400)],
        )

    def test_default_render_chunks_are_limited_to_five_seconds(self):
        self.assertEqual(
            render._frame_ranges(301),
            [(0, 149), (150, 299), (300, 300)],
        )

    def test_each_render_chunk_gets_a_fresh_props_file(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = pathlib.Path(temp_dir)
            props = root / "props.json"
            props.write_text('{"headline": "test"}', encoding="utf-8")
            scene_clip = root / "s1.mp4"
            scene_clip.write_bytes(b"clip")
            output = root / "final.mp4"
            audio = root / "audio.mp3"
            props_paths = []
            scene_clip_present = []
            remotion_temp_dirs = []

            def run(command, **kwargs):
                if command[1:3] == ["remotion", "render"]:
                    env = kwargs["env"]
                    remotion_tmp = pathlib.Path(env["TMPDIR"])
                    self.assertTrue(remotion_tmp.is_dir())
                    self.assertEqual(env["TMP"], str(remotion_tmp))
                    self.assertEqual(env["TEMP"], str(remotion_tmp))
                    remotion_temp_dirs.append(remotion_tmp)
                    scene_clip_present.append(scene_clip.is_file())
                    props_arg = next(arg for arg in command if arg.startswith("--props="))
                    props_path = pathlib.Path(props_arg.removeprefix("--props="))
                    self.assertTrue(props_path.is_file())
                    self.assertEqual(
                        props_path.read_text(encoding="utf-8"),
                        '{"headline": "test"}',
                    )
                    props_paths.append(props_path)
                    props_path.unlink()
                    scene_clip.unlink()
                    pathlib.Path(command[4]).write_bytes(b"rendered")
                else:
                    pathlib.Path(command[-1]).write_bytes(b"rendered")

            with patch.object(render.subprocess, "run", side_effect=run):
                render._render_chunks("GuluShort", output, props, audio, 151)

            self.assertEqual(len(props_paths), 2)
            self.assertNotEqual(props_paths[0], props_paths[1])
            self.assertEqual(scene_clip_present, [True, True])
            self.assertTrue(output.is_file())
            self.assertTrue(all(not path.exists() for path in remotion_temp_dirs))


if __name__ == "__main__":
    unittest.main()

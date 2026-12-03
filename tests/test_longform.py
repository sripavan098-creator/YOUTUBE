import pathlib
import re
import unittest

from pipeline import render


class CompositionResolutionTests(unittest.TestCase):
    def test_shorts_layouts_stay_vertical(self):
        for layout in ("list", "explainer", "versus", "timeline"):
            with self.subTest(layout=layout):
                comp, width, height = render.COMPOSITIONS[layout]
                self.assertEqual(comp, "GuluShort")
                self.assertEqual((width, height), (1080, 1920))

    def test_longform_is_sixteen_by_nine(self):
        for alias in ("long", "longform"):
            with self.subTest(alias=alias):
                comp, width, height = render.COMPOSITIONS[alias]
                self.assertEqual(comp, "GuluLong")
                self.assertEqual((width, height), (1920, 1080))
                self.assertGreater(width, height)

    def test_unknown_composition_falls_back_to_vertical(self):
        self.assertEqual(render.DEFAULT_COMPOSITION, ("GuluShort", 1080, 1920))

    def test_every_layout_in_config_has_a_composition(self):
        import yaml
        cfg = yaml.safe_load(
            (pathlib.Path(__file__).resolve().parents[1] / "config.yaml").read_text())
        for layout in cfg["layouts"]:
            with self.subTest(layout=layout):
                self.assertIn(layout, render.COMPOSITIONS)

    def test_longform_passes_a_composition_and_unpacks_three_values(self):
        # render() returns (video, yt_thumb, ig_cover); longform must unpack all
        # three and must ask for the long-form composition explicitly.
        src = (pathlib.Path(__file__).resolve().parents[1]
               / "pipeline" / "longform.py").read_text()
        assign = re.search(r"([A-Za-z_, ]+?) =\s*render\.render\(", src)
        self.assertIsNotNone(assign)
        names = [n.strip() for n in assign.group(1).split(",") if n.strip()]
        self.assertEqual(len(names), 3, f"render() returns 3 values, got {names}")
        self.assertIn('composition="longform"', src)


class WeeklyCadenceTests(unittest.TestCase):
    def test_longform_is_scheduled_exactly_once_per_week(self):
        src = (pathlib.Path(__file__).resolve().parents[1]
               / "pipeline" / "main.py").read_text()
        calls = re.findall(r"schedule\.every\(\)\.(\w+)\.at\([^)]*\)\.do\(longform\.build_all\)", src)
        self.assertEqual(len(calls), 1, f"longform scheduled {calls}")
        self.assertEqual(calls[0], "monday")

    def test_config_caps_longform_at_one_per_week(self):
        import yaml
        cfg = yaml.safe_load(
            (pathlib.Path(__file__).resolve().parents[1] / "config.yaml").read_text())
        self.assertEqual(cfg["longform_per_week"], 1)


if __name__ == "__main__":
    unittest.main()

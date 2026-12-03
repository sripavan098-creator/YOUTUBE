"""The two channels must not publish the same story on the same day.

Sharing a story across channels is what makes a network read as one operation
republishing content, which YouTube's reused-content policy penalises. These tests
pin the two things that allowed it: the per-batch quota and the story pool size.
"""
import sys
import unittest

sys.argv = [sys.argv[0]]

from pipeline import main as M


def _story(index, fits_south=True):
    return {
        "url": f"https://example.com/{index}",
        "title": f"Story {index}",
        "fits_south": fits_south,
        "fits_india": True,
        "channel_scores": {"hi": 5, "te": 5},
        "score": 5,
    }


def _pairs(count, fits_south=True):
    return [(_story(i, fits_south), []) for i in range(count)]


class PerBatchTests(unittest.TestCase):
    def setUp(self):
        self._saved = dict(M.CFG)

    def tearDown(self):
        M.CFG.clear()
        M.CFG.update(self._saved)

    def test_daily_total_is_split_across_batches(self):
        M.CFG["stories_per_channel"] = 8
        M.CFG["shorts_per_day"] = 4
        self.assertEqual(M._per_batch(), 2)

    def test_single_batch_keeps_the_whole_daily_total(self):
        M.CFG["stories_per_channel"] = 4
        M.CFG["shorts_per_day"] = 1
        self.assertEqual(M._per_batch(), 4)

    def test_never_returns_zero(self):
        M.CFG["stories_per_channel"] = 1
        M.CFG["shorts_per_day"] = 4
        self.assertEqual(M._per_batch(), 1)


class AssignmentTests(unittest.TestCase):
    def setUp(self):
        self._saved = dict(M.CFG)
        M.CFG["stories_per_channel"] = 8
        M.CFG["shorts_per_day"] = 4
        self.channels = {
            "hi": {"audience": "india"},
            "te": {"audience": "south_india"},
        }

    def tearDown(self):
        M.CFG.clear()
        M.CFG.update(self._saved)

    def test_channels_get_disjoint_stories_when_the_pool_allows(self):
        assigned = M._assign(_pairs(12), self.channels)
        hi = {s["url"] for s, _ in assigned["hi"]}
        te = {s["url"] for s, _ in assigned["te"]}
        self.assertEqual(hi & te, set(), "channels shared a story")

    def test_every_channel_still_gets_its_quota(self):
        assigned = M._assign(_pairs(12), self.channels)
        for channel in self.channels:
            self.assertEqual(len(assigned[channel]), M._per_batch())

    def test_short_pool_shares_rather_than_leaving_a_channel_empty(self):
        assigned = M._assign(_pairs(2), self.channels)
        for channel in self.channels:
            self.assertEqual(len(assigned[channel]), M._per_batch())

    def test_scarce_south_fit_still_fills_the_telugu_channel(self):
        pairs = [(_story(i, fits_south=i < 2), []) for i in range(12)]
        assigned = M._assign(pairs, self.channels)
        self.assertEqual(len(assigned["te"]), M._per_batch())

    def test_no_story_is_assigned_twice_to_the_same_channel(self):
        assigned = M._assign(_pairs(2), self.channels)
        for channel in self.channels:
            urls = [s["url"] for s, _ in assigned[channel]]
            self.assertEqual(len(urls), len(set(urls)))

    def test_pool_covers_every_channel_exclusively(self):
        pool = max(1, M._per_batch()) * len(self.channels) * M.ANGLE_POOL_HEADROOM
        assigned = M._assign(_pairs(pool), self.channels)
        hi = {s["url"] for s, _ in assigned["hi"]}
        te = {s["url"] for s, _ in assigned["te"]}
        self.assertEqual(hi & te, set())


class UploadVolumeTests(unittest.TestCase):
    def test_daily_volume_stays_within_the_upload_quota(self):
        saved = dict(M.CFG)
        try:
            M.CFG["stories_per_channel"] = 8
            M.CFG["shorts_per_day"] = 4
            channels = {"hi": {"audience": "india"}, "te": {"audience": "south_india"}}
            per_channel = M._per_batch() * M.CFG["shorts_per_day"]
            total = per_channel * len(channels)
            self.assertLessEqual(total, 100, f"{total} uploads/day exceeds the quota")
        finally:
            M.CFG.clear()
            M.CFG.update(saved)


if __name__ == "__main__":
    unittest.main()

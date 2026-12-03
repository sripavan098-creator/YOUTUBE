import json
import sqlite3
import unittest
from unittest.mock import patch

from pipeline import db, resume, scripts


class ResumeTests(unittest.TestCase):
    def test_resume_data_round_trips_unicode_json(self):
        connection = sqlite3.connect(":memory:")
        connection.execute(
            "CREATE TABLE stories (id INTEGER PRIMARY KEY, resume_angle TEXT, "
            "resume_script TEXT)"
        )
        connection.execute("INSERT INTO stories (id) VALUES (1)")
        with patch.object(db, "DB", connection):
            db.set_resume_data(
                1,
                angle={"take": "Telugu ఎంపిక"},
                script={"title": "వీడియో", "beats": []},
            )
            result = db.resume_data(1)

        self.assertEqual(result[0]["take"], "Telugu ఎంపిక")
        self.assertEqual(result[1]["title"], "వీడియో")
        self.assertEqual(json.loads(connection.execute(
            "SELECT resume_angle FROM stories WHERE id=1"
        ).fetchone()[0])["take"], "Telugu ఎంపిక")
        connection.close()

    def test_saved_angle_and_script_skip_model_calls(self):
        angle = {"angle_id": "A", "take": "saved angle"}
        script = {"title": "saved script", "archetype": "question"}
        with patch.object(db, "resume_data", return_value=(angle, script)), \
                patch.object(scripts, "propose_angles") as propose, \
                patch.object(scripts, "write_script") as write:
            result = resume._saved_work(
                1, {"title": "story"}, "te", {"lang": "te"}
            )

        self.assertEqual(result, (angle, script, "question"))
        propose.assert_not_called()
        write.assert_not_called()


if __name__ == "__main__":
    unittest.main()

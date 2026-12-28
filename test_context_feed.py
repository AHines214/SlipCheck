import sqlite3
import unittest
from unittest.mock import patch

import context_feed as feed


class ContextTests(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        self.db.execute("CREATE TABLE box(lg,day,club,pid,pf,fta)")
        self.addCleanup(feed.officials.cache_clear)

    def test_prepublication_and_unavailable(self):
        with patch.object(feed, "snapshots", return_value=({}, {})):
            data = feed.lookup(self.db,"2026-12-01","DET","CLE","1","Player A","2026-12-01T10:00Z")
            self.assertTrue(all(v == 0 for v in data.values()))
            with self.assertRaises(ValueError):
                feed.lookup(self.db,"2026-12-01","DET","CLE","1","Player A","2026-12-01")

    def test_strict_cutoff(self):
        crew = {("2026-12-01","CLE","DET"):(["1","2","3"],"2026-12-15T00:00Z")}
        reports = {("2026-12-01","DET","CLE"):[
            ("2026-12-01T16:00:00+00:00",{"johndoe":"Out"},"late"),
            ("2026-12-01T12:00:00+00:00",{"johndoe":"Questionable"},"early")]}
        with patch.object(feed,"snapshots",return_value=(crew,reports)):
            params=(self.db,"2026-12-01","DET","CLE","4","John Doe")
            self.assertFalse(feed.lookup(*params,"2026-12-01T13:30Z")["ref_known"])
            result=feed.evidence(*params,"2026-12-01T16:00Z")
            self.assertEqual(result["features"]["injury_self_questionable"],1)
            self.assertEqual(result["features"]["injury_self_out"],0)
            self.assertEqual(result["features"]["ref_known"],1)
            self.assertEqual(result["sources"][0]["url"],"early")
            self.assertTrue(result["sources"][1]["archival_proxy"])

    def test_no_game_day_outcomes(self):
        crew = {("2026-10-31","DET","CLE"):(["a","b","c"],"2026-12-15T00:00Z")}
        with patch.object(feed,"snapshots",return_value=(crew,{})):
            self.db.execute("INSERT INTO box VALUES('NBA','2026-10-31','DET','p',8,42)")
            self.db.execute("INSERT INTO box VALUES('NBA','2026-10-31','CLE','q',1,1)")
            f=feed.lookup(self.db,"2026-10-31","DET","CLE","p","P","2026-10-31T13:30Z")
            self.assertEqual(f["ref_known"],1)
            self.assertEqual(f["ref_foul_delta"],0)
            self.assertEqual(f["ref_player_foul_delta"],0)

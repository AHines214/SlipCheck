import sqlite3
import unittest
import app
import model


class SampleTests(unittest.TestCase):
    def test_cutoff(self):
        with sqlite3.connect(":memory:") as db:
            db.execute("create table box(lg,pid,day,name,pos)")
            for day in (1,2,3):
                db.execute("insert into box values('NBA',7,?,?,?)",
                           (f"2026-01-0{day}",f"name{day}",f"pos{day}"))
            self.assertEqual(app.player_snapshot(db,"NBA",7,"2026-01-02"),("name1","pos1"))
            self.assertIsNone(app.player_snapshot(db,"NBA",7,"2026-01-01"))

    def test_sample(self):
        rows=[(f"2026-01-{day:02}", "DAL", "BOS", 24, day) for day in range(12,0,-1)]
        data=model.sample_summary(rows,[1]*12,"2026-01-15")
        self.assertEqual(data["effective_games"],12)
        self.assertEqual(data["gap_days"],3)
        self.assertEqual(data["recent"],list(range(12,2,-1)))
        self.assertLess(model.sample_summary(rows,[1]+[.01]*11,"2026-01-15")["effective_games"],2)

import datetime as dt
import sqlite3
import unittest
from unittest.mock import patch
import forecast_lab as f


class BenchTests(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        self.db.executescript(f.SCHEMA+"""
        CREATE TABLE box(lg,day,pid,club,opponent,pts,load);
        CREATE TABLE results(league,day,away,home,away_pts,home_pts);
        CREATE TABLE schedule(lg,day,away,home,start);
        INSERT INTO schedule VALUES('NBA','2026-01-01','DAL','CLE','2026-01-01T18:00Z');
        INSERT INTO results VALUES('NBA','2026-01-01','DAL','CLE',100,90);
        INSERT INTO box VALUES('NBA','2026-01-01','p','CLE','DAL',23,30);
        """)
        self.db.execute("INSERT INTO lab_models VALUES('NBA','pts',?,'{}',0,'waiting')",(f.VERSION,))
        self.db.execute("""INSERT INTO lab_forecasts VALUES('NBA','pts','2026-01-01','p','Demo',
            'CLE','DAL','2026-01-01T18:00Z','2026-01-01T12:00Z',20.5,.5,.65,?,?, '{}',NULL,NULL,NULL)""",
            (f.VERSION,f.baseline_id("NBA")))

    def test_final_and_immutable(self):
        f.settle(self.db,f.stamp("2026-01-01T19:00Z"))
        self.assertIsNone(self.db.execute("SELECT settled FROM lab_forecasts").fetchone()[0])
        f.settle(self.db,f.stamp("2026-01-02T12:00Z"))
        self.db.execute("UPDATE box SET pts=1")
        f.settle(self.db,f.stamp("2026-01-03T12:00Z"))
        self.assertEqual(self.db.execute("SELECT actual,outcome FROM lab_forecasts").fetchone(),(23,1))

    def test_no_show(self):
        self.db.execute("DELETE FROM box")
        f.settle(self.db,f.stamp("2026-01-10T12:00Z"))
        self.assertEqual(self.db.execute("SELECT outcome, settled IS NOT NULL FROM lab_forecasts").fetchone(),(None,1))

    def test_reschedule_after_issuance(self):
        self.db.execute("UPDATE schedule SET start='2026-01-01T10:00Z'")
        f.settle(self.db,f.stamp("2026-01-03T12:00Z"))
        self.assertIsNone(self.db.execute("SELECT outcome FROM lab_forecasts").fetchone()[0])

    def test_gate(self):
        rows=[(day,.5,.8,1) for day in range(20) for _ in range(10)]
        self.assertFalse(f.gate(rows[:199])[0])
        self.assertTrue(f.gate(rows)[0])
        self.assertFalse(f.gate(rows[:100]+[(d,p,.2,y) for d,p,q,y in rows[100:]])[0])

    def test_promotion_and_rollback(self):
        args=(self.db,"NBA","pts","2026-01-01","p","DAL","CLE",20.5,"over")
        with patch.object(f,"utc",return_value=f.stamp("2026-01-01T16:00Z")):
            self.assertIsNone(f.promoted(*args))
            self.db.execute("UPDATE lab_models SET active=1")
            self.assertAlmostEqual(f.promoted(*args),.65)
            self.assertIsNone(f.promoted(*args[:-1],"under"))
            self.assertIsNone(f.promoted(*args[:-2],19.5,"over"))
            with patch.dict("os.environ",SLIPCHECK_BASELINE_ONLY="1"):
                self.assertIsNone(f.promoted(*args))
            f.decide(self.db,f.utc())
            self.assertIsNone(f.promoted(*args))

    def test_feature_values(self):
        rows=[("2026-01-01","CLE",7,20,9)]*12
        line,x=f.vector(rows,{"DAL":[.2]},"2026-01-03","CLE","DAL",True,{"a":30,"b":10},{"a":30})
        self.assertEqual(line,7.5)
        self.assertEqual(x[4:8],[2,1,.2,.25])

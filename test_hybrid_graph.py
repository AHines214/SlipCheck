import math
import sqlite3
import unittest

from hybrid_graph import build, NAMES


class GraphTests(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        self.db.executescript("""
            CREATE TABLE schedule(lg, day, away, home);
            CREATE TABLE box(lg, day, club, opponent, pid, pts, load);
        """)
        for n in range(1, 12):
            date = f"2026-01-{n:02d}"
            self.db.execute("INSERT INTO schedule VALUES('NBA',?,'A','B')",(date,))
            for club,opp,pid in [('A','B','a'),('A','B','b'),('B','A','c')]:
                # Teammate b overperforms on day 9 then leaves the rotation.
                if pid=='b' and n>9:
                    continue
                self.db.execute("INSERT INTO box VALUES('NBA',?,?,?,?,?,30)",
                                (date, club, opp, pid, 15 if pid=='b' and n==9 else 10))

    def test_no_current_or_future_box_leakage(self):
        before = build(self.db,'NBA','pts','2026-01-12')
        self.db.execute("DELETE FROM box WHERE day>='2026-01-10'")
        after = build(self.db,'NBA','pts','2026-01-11')
        self.assertEqual(after,{k:v for k,v in before.items() if k[0]<'2026-01-11'})
        self.assertIn(('2026-01-10','b'), after)
        self.assertNotIn(('2026-01-11','b'), before)
        self.assertNotIn(('2026-01-01','a'), before)

    def test_messages(self):
        result = build(self.db,'NBA','pts','2026-01-12')
        source = dict(zip(NAMES,result['2026-01-10','a']))
        self.assertEqual(source['graph_peer_form'],3.)
        self.assertEqual(source['graph_familiarity'],1.)
        self.assertGreater(source['graph_opp_role'],0.)
        self.assertGreater(source['graph_opp_players'],0.)
        self.assertEqual(source['graph_head_to_head'],0.)
        self.assertGreater(result['2026-01-10','b'][-1],0.)
        self.assertGreater(result['2026-01-11','a'][3],0.)
        self.assertTrue(all(math.isfinite(x) for row in result.values() for x in row))

    def test_safety(self):
        with self.assertRaises(ValueError):
            build(self.db,'NBA','recyd','2026-01-12')
        with self.assertRaises(ValueError):
            build(self.db,'NBA','pts; DROP TABLE box','2026-01-12')


if __name__ == '__main__':
    unittest.main()

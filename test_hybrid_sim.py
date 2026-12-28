import unittest
from collections import deque
import hybrid_sim as sim


class SimulationTests(unittest.TestCase):
    def setUp(self):
        self.h = deque((f"2026-04-{i+1:02}", "DAL", 14+i%8, 30+i%7,
                        9+i%9, 1) for i in range(20))

    def test_transition_rows_and_paths(self):
        for z in (-3, 0, 3):
            t = sim._transitions(4, 2, 20, z)
            for row in t:
                self.assertAlmostEqual(sum(row), 1.)
                self.assertGreaterEqual(min(row), 0.)
            self.assertEqual(t[2], (0., 0., 1.))
            self.assertAlmostEqual(sum(p for v, p in sim._volume(t)), 1.)
            self.assertEqual(sim._volume(((1., 0., 0.),)*3), [(1., 1.)])

    def test_conversion(self):
        self.assertAlmostEqual(sim._three_tail(1, 0, 2, 4), 1/3)
        self.assertAlmostEqual(sim._three_tail(3, 1, 1, 1), .5)
        self.assertEqual(sim._three_tail(0, 0, 1, 1), 0.)

    def test_monotonic_and_deterministic(self):
        for league, stat in (("NBA","pts"),("NBA","ast"),("NBA","reb"),
                             ("NBA","triples"),("NFL","recyd")):
            h = [(d,c,v%5,m,u) for d,c,v,m,u,s in self.h] if stat=="triples" else self.h
            p = [sim.simulate(h, x+.5, league, stat, {}, 11) for x in range(31)]
            self.assertTrue(all(0 < v < 1 for v in p))
            self.assertEqual(p, sorted(p, reverse=True))
            self.assertGreater(p[0], p[-1])
            self.assertEqual(p[3], sim.simulate(h, 3.5, league, stat, None, 99))

    def test_context(self):
        p = lambda ctx: sim.simulate(self.h, 17.5, "NBA", "pts", ctx, 1)
        self.assertEqual(p(None), p({"ref_foul_z":None, "injury_out":0}))
        self.assertNotEqual(p({}), p({"ref_foul_z":2}))
        self.assertNotEqual(p({}), p({"injury_out":2}))
        self.assertEqual(sim.simulate(self.h,17.5,"NFL","recyd",{},1),
                         sim.simulate(self.h,17.5,"NFL","recyd",{"ref_foul_z":2},1))

    def test_validation(self):
        for bad in ([], reversed(self.h), [self.h[0]]*20):
            with self.assertRaises(ValueError):
                sim.simulate(bad,17.5,"NBA","pts",None,1)

"""Standard library smoke checks for research output and scope."""
import json
import unittest
from pathlib import Path

class AblationTest(unittest.TestCase):
    def test_paired_report(self):
        path=Path(__file__).with_name("hybrid_report.json")
        report=json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(report["overall"]["n"],report["NBA"]["n"]+report["recyd"]["n"])
        self.assertEqual(report["NBA"]["n"],sum(report[k]["n"] for k in ("pts","reb","ast","triples")))
        for section in report.values():
            metrics=section["metrics"]
            self.assertGreater(section["n"],0)
            for k,v in metrics.items():
                self.assertLessEqual(v["ci"][0],v["ci"][1])
                if "brier" in v:
                    self.assertTrue(0<=v["brier"]<=1)
                    self.assertAlmostEqual(v["brier"]-metrics["reference"]["brier"],v["delta"],5)
            self.assertAlmostEqual(metrics["joint_vs_none"]["delta"],
                metrics["full"]["brier"]-metrics["no_context"]["brier"],5)
        self.assertEqual(report["recyd"]["metrics"]["full"],report["recyd"]["metrics"]["no_refs"])

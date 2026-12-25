"""Run with python -B -m unittest -v test_cost. No AWS credentials required."""
import csv
import json
import subprocess
import sys
import unittest
from decimal import Decimal
from pathlib import Path

from cost import DEFAULTS, estimate, usd


ROOT = Path(__file__).resolve().parent


class CostTests(unittest.TestCase):
    def setUp(self):
        self.cfg = json.loads(DEFAULTS.read_text(encoding="utf-8"), parse_float=Decimal)
        self.cases = self.cfg["scenarios"]

    def test_examples(self):
        expected = {
            "executive": ("250", "10.00"),
            "analyst": ("8512.5", "350.50"),
            "batch": ("9900", "396.00"),
        }
        for key, (units, total) in expected.items():
            with self.subTest(key=key):
                result = estimate(self.cfg, self.cases[key])
                self.assertEqual(result[0], Decimal(units))
                self.assertEqual(usd(result[-1]), total)

    def test_trial_applies_only_to_work(self):
        self.assertEqual(estimate(self.cfg, self.cases["executive"], 3750)[-1], 0)
        self.assertEqual(usd(estimate(self.cfg, self.cases["analyst"], 3750)[-1]), "200.50")
        idle = dict(self.cases["analyst"], answers=0, searches=0)
        self.assertEqual(estimate(self.cfg, idle, 3750)[-1], 10)

    def test_no_minimum_block_or_early_rounding(self):
        case = dict(self.cases["executive"], answers=0, other_units="100.25")
        self.assertEqual(usd(estimate(self.cfg, case, "0.25")[-1]), "4.00")
        self.assertEqual(usd(estimate(self.cfg, case)[-1]), "4.01")

    def test_one_extra_search_per_analyst_answer(self):
        case = dict(self.cases["analyst"], searches=10800)
        self.assertEqual(usd(estimate(self.cfg, case)[-1]), "391.00")

    def test_bad_values(self):
        for value in [-1, "NaN", "inf", "one", 0.1, True]:
            with self.subTest(value=value), self.assertRaises(ValueError):
                estimate(self.cfg, dict(self.cases["analyst"], answers=value))
        with self.assertRaises(ValueError):
            estimate(self.cfg, self.cases["batch"], 3751)
        with self.assertRaises(ValueError):
            estimate(self.cfg, dict(self.cases["batch"], other_unit=1))
        self.cfg["sample_work"]["answers"]["calls"] = 0
        with self.assertRaises(ValueError):
            estimate(self.cfg, self.cases["analyst"])

    def test_cli(self):
        command = [sys.executable, "-B", str(ROOT / "cost.py")]
        out = subprocess.check_output(command + ["analyst", "--accepted", "5000"], text=True)
        self.assertIn("USD per accepted result = 0.0701", out)
        for args in [["--trial-units", "3750"], ["batch", "--accepted", "0"], ["unknown"]]:
            with self.subTest(args=args):
                self.assertEqual(subprocess.run(command + args, capture_output=True).returncode, 2)


class TemplateTests(unittest.TestCase):
    def test_rubric_is_unscored(self):
        with (ROOT / "rubric.csv").open(newline="", encoding="utf-8") as f:
            rows = list(csv.DictReader(f))
        self.assertEqual(len({r["case_id"] for r in rows}), 11)
        for row in rows:
            self.assertNotIn(None, row)
            self.assertNotIn(None, row.values())
            self.assertEqual(row["score_0_or_1"], "")

    def test_search_scope(self):
        policy = json.loads((ROOT / "iam-search-only.json").read_text(encoding="utf-8"))
        statement, = policy["Statement"]
        self.assertEqual(statement["Action"], "context:SearchAgentContext")
        self.assertRegex(statement["Resource"], r"^arn:aws:context:eu-west-1:\d{12}:agent-context/ac-[a-z0-9]+$")
        mcp = json.loads((ROOT / "mcp.json").read_text(encoding="utf-8"))
        server = mcp["mcpServers"]["context-ireland"]
        args = server["args"]
        self.assertEqual(args[1], "https://context-mcp.eu-west-1.api.aws/mcp")
        self.assertEqual(args[args.index("--service") + 1], "context-mcp")
        self.assertEqual(args[args.index("--region") + 1], server["env"]["AWS_REGION"])


if __name__ == "__main__":
    unittest.main()

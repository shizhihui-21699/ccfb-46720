"""CLI 入口测试。"""

import io
import json
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from coal_settlement.cli import main

EXAMPLES = Path(__file__).resolve().parent.parent / "examples"
CONTRACT = EXAMPLES / "contract_default.json"
BATCH1 = EXAMPLES / "batch_01_agree.json"
BATCH3 = EXAMPLES / "batch_03_dispute.json"


class TestCli(unittest.TestCase):
    def test_settle_json(self):
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = main(["settle", "-c", str(CONTRACT), "-b", str(BATCH1), "-f", "json"])
        self.assertEqual(rc, 0)
        payload = json.loads(buf.getvalue())
        self.assertEqual(payload["status"], "SETTLED")
        self.assertAlmostEqual(
            payload["totals"]["payable_amount_yuan"], 202768.84, delta=0.05
        )

    def test_settle_markdown_contains_statement(self):
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = main(["settle", "-c", str(CONTRACT), "-b", str(BATCH1), "-f", "markdown"])
        self.assertEqual(rc, 0)
        text = buf.getvalue()
        self.assertIn("入厂煤结算单", text)
        self.assertIn("争议裁定", text)
        self.assertIn("202,768.84", text)

    def test_settle_pending_scenario_text(self):
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = main(["settle", "-c", str(CONTRACT), "-b", str(BATCH3), "-f", "text"])
        self.assertEqual(rc, 0)
        self.assertIn("待留存样复检", buf.getvalue())

    def test_demo_runs_all_scenarios(self):
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = main(["demo", "--format", "text"])
        self.assertEqual(rc, 0)
        out = buf.getvalue()
        self.assertIn("场景一", out)
        self.assertIn("场景四", out)
        self.assertIn("197,820.00", out)

    def test_missing_file_returns_1(self):
        rc = main(["settle", "-b", "/nonexistent/batch.json"])
        self.assertEqual(rc, 1)


if __name__ == "__main__":
    unittest.main()

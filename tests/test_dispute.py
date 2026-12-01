"""争议裁定引擎测试。"""

import unittest

from coal_settlement.dispute import reconcile
from coal_settlement.models import Decision


class TestReconcile(unittest.TestCase):
    def test_within_tolerance_averages(self):
        adj = reconcile(
            parameter="q", name="热值", unit="kJ/kg",
            lab_value=20574.1, supplier_value=20714.2, tolerance=300.0,
        )
        self.assertEqual(adj.decision, Decision.AVERAGED.value)
        self.assertAlmostEqual(adj.final_value, (20574.1 + 20714.2) / 2, places=6)

    def test_boundary_equality_uses_average(self):
        # 差值恰好等于允许误差 → 视为一致（<=）
        adj = reconcile(
            parameter="m", name="全水", unit="%",
            lab_value=11.0, supplier_value=11.6, tolerance=0.6,
        )
        self.assertEqual(adj.decision, Decision.AVERAGED.value)
        self.assertAlmostEqual(adj.final_value, 11.3, places=6)

    def test_exceed_without_retest_requires_retest(self):
        adj = reconcile(
            parameter="q", name="热值", unit="kJ/kg",
            lab_value=20533.9, supplier_value=19743.9, tolerance=300.0,
        )
        self.assertEqual(adj.decision, Decision.RETEST_REQUIRED.value)
        self.assertIsNone(adj.final_value)
        self.assertIn("留存样复检", adj.rule)

    def test_exceed_with_retest_retest_governs(self):
        adj = reconcile(
            parameter="q", name="热值", unit="kJ/kg",
            lab_value=20533.9, supplier_value=19743.9, tolerance=300.0,
            retest_value=20274.5,
        )
        self.assertEqual(adj.decision, Decision.RETEST_GOVERNS.value)
        self.assertEqual(adj.final_value, 20274.5)
        self.assertEqual(adj.retest_value, 20274.5)
        self.assertIn("以复检结果", adj.rule)

    def test_retest_ignored_when_within_tolerance(self):
        # 即使给了复检值，只要双方在允许差内，仍按规则取平均
        adj = reconcile(
            parameter="s", name="硫", unit="%",
            lab_value=0.65, supplier_value=0.67, tolerance=0.10,
            retest_value=0.99,
        )
        self.assertEqual(adj.decision, Decision.AVERAGED.value)
        self.assertAlmostEqual(adj.final_value, 0.66, places=6)


if __name__ == "__main__":
    unittest.main()

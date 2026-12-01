"""扣吨 / 热值计价 / 硫分扣价纯计算测试。"""

import unittest

from coal_settlement.models import ContractTerms, ValidationError
from coal_settlement.pricing import (
    price_heat,
    resolve_net_tons,
    settle_moisture_weight,
    settle_sulfur,
)


def contract(**overrides) -> ContractTerms:
    base = dict(
        contract_no="T-1",
        benchmark_q_kcal=5000.0,
        benchmark_price_yuan_per_ton=680.0,
    )
    base.update(overrides)
    return ContractTerms(**base)


class TestWeight(unittest.TestCase):
    def test_net_from_gross_tare(self):
        gross, tare, net = resolve_net_tons(320.5, 18.5, None)
        self.assertEqual((gross, tare, net), (320.5, 18.5, 302.0))

    def test_net_direct_takes_precedence(self):
        gross, tare, net = resolve_net_tons(None, None, 300.0)
        self.assertEqual(net, 300.0)
        self.assertEqual(gross, 300.0)  # 无皮重信息时毛重按净重回填展示

    def test_missing_weight_raises(self):
        with self.assertRaises(ValidationError):
            resolve_net_tons(None, None, None)

    def test_negative_net_raises(self):
        with self.assertRaises(ValidationError):
            resolve_net_tons(100.0, 120.0, None)

    def test_excess_water_deduction_handcalc(self):
        # 净重 337t，结算全水 13.75%，上限 12% → 超 1.75pp
        w = settle_moisture_weight(337.0, 13.75, contract(), 356.8, 19.8)
        self.assertAlmostEqual(w.excess_moisture_pp, 1.75, places=2)
        self.assertAlmostEqual(w.moisture_deducted_tons, 337 * 0.0175, delta=0.002)
        self.assertAlmostEqual(w.settled_weight_tons, 337 - 337 * 0.0175, delta=0.002)

    def test_no_moisture_excess_no_deduction(self):
        w = settle_moisture_weight(302.0, 11.2, contract(), 320.5, 18.5)
        self.assertEqual(w.moisture_deducted_tons, 0.0)
        self.assertEqual(w.settled_weight_tons, 302.0)

    def test_dry_equivalent_mode(self):
        c = contract(moisture_deduction_mode="dry_equivalent", moisture_limit_pct=12.0)
        w = settle_moisture_weight(100.0, 14.0, c, 110.0, 10.0)
        # 100 * (100-14)/(100-12) = 97.727...
        self.assertAlmostEqual(w.settled_weight_tons, 100 * 86 / 88, delta=0.002)
        self.assertGreater(w.moisture_deducted_tons, 0)

    def test_dry_equivalent_no_excess_unchanged(self):
        c = contract(moisture_deduction_mode="dry_equivalent")
        w = settle_moisture_weight(100.0, 10.0, c, 110.0, 10.0)
        self.assertEqual(w.settled_weight_tons, 100.0)


class TestHeatPricing(unittest.TestCase):
    def test_proportional_at_benchmark(self):
        h = price_heat(5000 * 4.1816, contract())  # 恰好 5000 kcal
        self.assertAlmostEqual(h.final_qnet_ar_kcal, 5000.0, delta=0.1)
        self.assertEqual(h.unit_price_yuan_per_ton, 680.0)
        self.assertEqual(h.adjustment_yuan_per_ton, 0.0)

    def test_proportional_below_benchmark(self):
        h = price_heat(4000 * 4.1816, contract())
        self.assertEqual(h.unit_price_yuan_per_ton, 544.0)  # 680*4000/5000
        self.assertEqual(h.adjustment_yuan_per_ton, -136.0)
        self.assertFalse(h.reject)  # 4000 恰为拒收线，判定用严格小于

    def test_reject_line_strict_below(self):
        h = price_heat(3900 * 4.1816, contract())
        self.assertTrue(h.reject)

    def test_cap_applied(self):
        c = contract(heat_price_cap_kcal=5200.0)
        h = price_heat(5500 * 4.1816, c)
        self.assertTrue(h.cap_applied)
        self.assertEqual(h.pricing_q_kcal, 5200.0)
        self.assertEqual(h.unit_price_yuan_per_ton, 707.2)  # 680*5200/5000

    def test_floor_applied(self):
        c = contract(heat_price_floor_kcal=4500.0)
        h = price_heat(4200 * 4.1816, c)
        self.assertTrue(h.floor_applied)
        self.assertEqual(h.pricing_q_kcal, 4500.0)
        self.assertEqual(h.unit_price_yuan_per_ton, 612.0)

    def test_per_100kcal_mode(self):
        c = contract(heat_pricing_mode="per_100kcal",
                     price_delta_per_100kcal_yuan=13.0)
        h = price_heat(4800 * 4.1816, c)
        # 680 + (4800-5000)/100*13 = 654
        self.assertEqual(h.unit_price_yuan_per_ton, 654.0)

    def test_per_100kcal_requires_rate(self):
        c = contract(heat_pricing_mode="per_100kcal")
        with self.assertRaises(ValidationError):
            price_heat(5000 * 4.1816, c)


class TestSulfurPenalty(unittest.TestCase):
    def test_no_excess_no_penalty(self):
        s = settle_sulfur(0.66, 302.0, contract())
        self.assertEqual(s.penalty_per_ton_yuan, 0.0)
        self.assertEqual(s.penalty_amount_yuan, 0.0)
        self.assertFalse(s.reject)

    def test_linear_penalty_handcalc(self):
        # St=0.93%，上限 0.80%，每 0.1pp 扣 8 元
        s = settle_sulfur(0.93, 331.103, contract())
        self.assertAlmostEqual(s.excess_pp, 0.13, places=2)
        self.assertEqual(s.penalty_per_ton_yuan, 10.4)
        self.assertAlmostEqual(s.penalty_amount_yuan, 10.4 * 331.103, delta=0.01)

    def test_reject_above_line(self):
        s = settle_sulfur(1.60, 300.0, contract())
        self.assertTrue(s.reject)

    def test_custom_rate_and_limit(self):
        c = contract(sulfur_limit_pct=1.0, sulfur_penalty_yuan_per_0_1pct=5.0,
                     sulfur_reject_above_pct=None)
        s = settle_sulfur(1.20, 100.0, c)
        # 超 0.2pp → 2 档 × 5 = 10 元/t → 1000 元
        self.assertEqual(s.penalty_per_ton_yuan, 10.0)
        self.assertEqual(s.penalty_amount_yuan, 1000.0)
        self.assertFalse(s.reject)


if __name__ == "__main__":
    unittest.main()

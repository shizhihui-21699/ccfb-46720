"""国标折算公式与允许差口径测试。"""

import unittest

from coal_settlement.standards import (
    KJ_PER_KCAL_COAL,
    constituent_ad_to_ar,
    kjkg_to_kcal,
    kcal_to_kjkg,
    moisture_reproducibility_pct,
    qnet_ad_from_qgr,
    qnet_ad_to_ar,
    sulfur_reproducibility_pct,
)


class TestConversion(unittest.TestCase):
    def test_qnet_ar_identity_when_mt_equals_mad(self):
        # Mt == Mad 时折算应退化为原空干基值（公式自检）
        q = 21000.0
        self.assertAlmostEqual(qnet_ad_to_ar(q, 1.5, 1.5), q, places=6)

    def test_qnet_ar_known_hand_computed(self):
        # 示例批次 01 化验室：Qnet,ad=23150, Mad=1.2, 结算 Mt=11.2
        # (23150 + 23*1.2) * (100-11.2)/(100-1.2) - 23*11.2
        expected = (23150.0 + 23.0 * 1.2) * (88.8 / 98.8) - 23.0 * 11.2
        self.assertAlmostEqual(qnet_ad_to_ar(23150.0, 1.2, 11.2), expected, places=6)
        self.assertAlmostEqual(qnet_ad_to_ar(23150.0, 1.2, 11.2), 20574.1, delta=0.1)

    def test_higher_moisture_lowers_ar_heat(self):
        q_dry = qnet_ad_to_ar(22000.0, 1.0, 5.0)
        q_wet = qnet_ad_to_ar(22000.0, 1.0, 15.0)
        self.assertLess(q_wet, q_dry)

    def test_qnet_ad_from_qgr(self):
        # Qnet,ad = Qgr,ad - 206 Had - 23 Mad
        self.assertAlmostEqual(
            qnet_ad_from_qgr(24000.0, 4.0, 1.5),
            24000 - 206 * 4.0 - 23 * 1.5,
            places=6,
        )

    def test_sulfur_ad_to_ar(self):
        # St,ar = St,ad * (100-Mt)/(100-Mad)
        self.assertAlmostEqual(
            constituent_ad_to_ar(0.72, 1.2, 11.2),
            0.72 * 88.8 / 98.8,
            places=6,
        )
        self.assertAlmostEqual(constituent_ad_to_ar(0.72, 1.2, 11.2), 0.6472, delta=1e-3)

    def test_kcal_conversion_coal_convention(self):
        self.assertEqual(KJ_PER_KCAL_COAL, 4.1816)
        self.assertAlmostEqual(kcal_to_kjkg(5000.0), 20908.0, places=6)
        self.assertAlmostEqual(kjkg_to_kcal(20908.0), 5000.0, places=6)
        # 自定义换算系数
        self.assertAlmostEqual(
            kjkg_to_kcal(20934.0, kcal_to_kj=4.1868), 5000.0, places=4
        )


class TestTolerances(unittest.TestCase):
    def test_moisture_tolerance_bands(self):
        self.assertEqual(moisture_reproducibility_pct(9.99), 0.5)
        self.assertEqual(moisture_reproducibility_pct(10.0), 0.6)
        self.assertEqual(moisture_reproducibility_pct(13.75), 0.6)

    def test_sulfur_tolerance_bands(self):
        self.assertEqual(sulfur_reproducibility_pct(0.55), 0.10)
        self.assertEqual(sulfur_reproducibility_pct(0.99), 0.10)
        self.assertEqual(sulfur_reproducibility_pct(1.0), 0.20)
        self.assertEqual(sulfur_reproducibility_pct(4.0), 0.20)
        self.assertEqual(sulfur_reproducibility_pct(4.01), 0.30)


if __name__ == "__main__":
    unittest.main()

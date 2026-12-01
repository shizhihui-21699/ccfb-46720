"""端到端结算服务测试（基于 examples/ 场景文件 + 构造批次）。"""

import json
import unittest
from pathlib import Path

from coal_settlement.models import (
    Batch,
    ContractTerms,
    QualityMeasurement,
    Report,
    SettlementStatus,
    ValidationError,
)
from coal_settlement.serialization import (
    batch_from_dict,
    contract_from_dict,
    load_json,
)
from coal_settlement.service import SettlementService

EXAMPLES = Path(__file__).resolve().parent.parent / "examples"


def load_contract() -> ContractTerms:
    return contract_from_dict(load_json(EXAMPLES / "contract_default.json"))


def load_batch(name: str, contract: ContractTerms | None = None) -> Batch:
    return batch_from_dict(load_json(EXAMPLES / name), contract=contract or load_contract())


def make_report(party: str, **m) -> Report:
    return Report(party=party, measurement=QualityMeasurement(**m))


def make_batch(contract: ContractTerms | None = None, *,
               lab: QualityMeasurement | None = None,
               supplier: QualityMeasurement | None = None,
               retest: QualityMeasurement | None = None,
               net: float = 300.0) -> Batch:
    c = contract or ContractTerms(
        contract_no="T-1", benchmark_price_yuan_per_ton=680.0
    )
    lab = lab or QualityMeasurement(mad_pct=1.0, mt_pct=11.0, qnet_ad_kjkg=23000.0,
                                   st_ad_pct=0.6)
    supplier = supplier or QualityMeasurement(mad_pct=1.1, mt_pct=11.2,
                                              qnet_ad_kjkg=23050.0, st_ad_pct=0.62)
    return Batch(
        batch_no="TEST-1",
        contract=c,
        lab_report=make_report("plant_lab", **_qm_kwargs(lab)),
        supplier_report=make_report("supplier", **_qm_kwargs(supplier)),
        retest_report=make_report("retest", **_qm_kwargs(retest)) if retest else None,
        net_received_tons=net,
    )


def _qm_kwargs(m: QualityMeasurement) -> dict:
    return {
        "mad_pct": m.mad_pct, "mt_pct": m.mt_pct,
        "qnet_ad_kjkg": m.qnet_ad_kjkg, "qgr_ad_kjkg": m.qgr_ad_kjkg,
        "had_pct": m.had_pct, "qnet_ar_kjkg": m.qnet_ar_kjkg,
        "st_ad_pct": m.st_ad_pct, "st_ar_pct": m.st_ar_pct,
        "ash_ad_pct": m.ash_ad_pct, "note": m.note,
    }


class TestExampleScenarios(unittest.TestCase):
    def setUp(self):
        self.svc = SettlementService()
        self.contract = load_contract()

    def test_scenario1_average_no_penalty(self):
        r = self.svc.settle(load_batch("batch_01_agree.json", self.contract))
        self.assertEqual(r.status, SettlementStatus.SETTLED.value)
        self.assertEqual(r.final_mt_pct, 11.2)
        self.assertAlmostEqual(r.final_qnet_ar_kcal, 4936.9, delta=0.2)
        self.assertEqual(r.final_st_ar_pct, 0.66)
        self.assertTrue(all(a.decision == "within_tolerance_averaged" for a in r.adjudications))
        self.assertEqual(r.weight.moisture_deducted_tons, 0.0)
        self.assertEqual(r.sulfur.penalty_amount_yuan, 0.0)
        # 302 t × 671.42 元/t = 202,768.84
        self.assertAlmostEqual(r.totals.payable_amount_yuan, 202768.84, delta=0.05)
        self.assertIsNotNone(r.totals)

    def test_scenario2_moisture_and_sulfur_deductions(self):
        r = self.svc.settle(load_batch("batch_02_penalties.json", self.contract))
        self.assertEqual(r.status, SettlementStatus.SETTLED.value)
        self.assertEqual(r.final_mt_pct, 13.75)
        self.assertAlmostEqual(r.weight.moisture_deducted_tons, 5.8975, delta=0.002)
        self.assertAlmostEqual(r.weight.settled_weight_tons, 331.1025, delta=0.002)
        self.assertGreater(r.sulfur.penalty_amount_yuan, 3000)
        # 与 CLI 演示输出一致：应付 205,614.96
        self.assertAlmostEqual(r.totals.payable_amount_yuan, 205614.96, delta=0.1)
        self.assertTrue(any("全水超标" in w for w in r.warnings))
        self.assertTrue(any("硫分超标" in w for w in r.warnings))

    def test_scenario3_dispute_needs_retest(self):
        r = self.svc.settle(load_batch("batch_03_dispute.json", self.contract))
        self.assertEqual(r.status, SettlementStatus.NEEDS_RETEST.value)
        q_adj = next(a for a in r.adjudications if a.parameter == "qnet_ar_kjkg")
        self.assertEqual(q_adj.decision, "retest_required")
        self.assertIsNone(q_adj.final_value)
        self.assertIsNone(r.totals)
        self.assertTrue(any("留存样复检" in reason for reason in r.reasons))
        # 全水与硫分仍正常裁定留痕
        self.assertEqual(r.final_mt_pct, 10.65)

    def test_scenario4_retest_governs(self):
        r = self.svc.settle(load_batch("batch_04_retest.json", self.contract))
        self.assertEqual(r.status, SettlementStatus.SETTLED.value)
        q_adj = next(a for a in r.adjudications if a.parameter == "qnet_ar_kjkg")
        self.assertEqual(q_adj.decision, "retest_governs")
        self.assertAlmostEqual(r.final_qnet_ar_kjkg, 20274.5, delta=0.2)
        self.assertAlmostEqual(r.final_qnet_ar_kcal, 4848.5, delta=0.2)
        # 300 t × 659.40 = 197,820.00
        self.assertAlmostEqual(r.totals.payable_amount_yuan, 197820.00, delta=0.05)
        self.assertTrue(any("复检" in w for w in r.warnings))
        # 无争议的硫分仍取平均，不被复检值接管
        st_adj = next(a for a in r.adjudications if a.parameter == "st_ar_pct")
        self.assertEqual(st_adj.decision, "within_tolerance_averaged")


class TestRejectionAndValidation(unittest.TestCase):
    def setUp(self):
        self.svc = SettlementService()

    def test_heat_below_reject_line_marks_rejected(self):
        # 构造约 3800 kcal/kg 的收到基热值：Qad≈18500, Mad=1, Mt=11
        lab = QualityMeasurement(mad_pct=1.0, mt_pct=11.0, qnet_ad_kjkg=18500.0,
                                 st_ad_pct=0.5)
        sup = QualityMeasurement(mad_pct=1.0, mt_pct=11.0, qnet_ad_kjkg=18520.0,
                                st_ad_pct=0.5)
        r = self.svc.settle(make_batch(lab=lab, supplier=sup))
        self.assertEqual(r.status, SettlementStatus.REJECTED.value)
        self.assertIsNone(r.totals.payable_amount_yuan)
        self.assertTrue(r.heat.reject)
        self.assertTrue(any("拒收线" in reason for reason in r.reasons))

    def test_sulfur_above_reject_line_marks_rejected(self):
        lab = QualityMeasurement(mad_pct=1.0, mt_pct=11.0, qnet_ad_kjkg=23000.0,
                                 st_ad_pct=2.20)
        sup = QualityMeasurement(mad_pct=1.1, mt_pct=11.2, qnet_ad_kjkg=23050.0,
                                 st_ad_pct=2.22)
        r = self.svc.settle(make_batch(lab=lab, supplier=sup))
        self.assertEqual(r.status, SettlementStatus.REJECTED.value)
        self.assertTrue(r.sulfur.reject)

    def test_missing_benchmark_price_raises(self):
        c = ContractTerms(contract_no="T-1", benchmark_price_yuan_per_ton=0)
        with self.assertRaises(ValidationError):
            self.svc.settle(make_batch(c))

    def test_missing_moisture_raises(self):
        b = make_batch(lab=QualityMeasurement(mad_pct=1.0, qnet_ad_kjkg=23000.0,
                                               st_ad_pct=0.6))
        with self.assertRaises(ValidationError):
            self.svc.settle(b)

    def test_unknown_json_field_rejected(self):
        data = load_json(EXAMPLES / "contract_default.json")
        data["benchmark_price_yu_per_ton"] = 1  # 拼写错误的字段
        with self.assertRaises(ValidationError):
            contract_from_dict(data)

    def test_embedded_contract_roundtrip(self):
        data = load_json(EXAMPLES / "batch_01_agree.json")
        data["contract"] = load_json(EXAMPLES / "contract_default.json")
        b = batch_from_dict(data)  # 不传 contract，走内嵌
        r = self.svc.settle(b)
        self.assertEqual(r.status, SettlementStatus.SETTLED.value)

    def test_result_is_json_serializable(self):
        r = self.svc.settle(load_batch("batch_01_agree.json", load_contract()))
        payload = json.loads(json.dumps(r.to_dict(), ensure_ascii=False))
        self.assertEqual(payload["batch_no"], "RM20261201-01")
        self.assertEqual(len(payload["adjudications"]), 3)


if __name__ == "__main__":
    unittest.main()

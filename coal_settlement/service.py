"""结算服务编排：校验 → 裁定 → 折算 → 扣吨/计价/扣价 → 汇总。

典型用法::

    from coal_settlement import SettlementService, batch_from_dict, load_json

    contract = contract_from_dict(load_json("examples/contract_default.json"))
    batch = batch_from_dict(load_json("examples/batch_01_agree.json"), contract=contract)
    result = SettlementService().settle(batch)
    print(result.status, result.totals.payable_amount_yuan)
"""

from __future__ import annotations

from datetime import datetime
from typing import Optional

from .dispute import reconcile
from .models import (
    Batch,
    CoalSettlementError,
    ContractTerms,
    Decision,
    Report,
    SettlementResult,
    SettlementStatus,
    Totals,
    ValidationError,
)
from .pricing import (
    resolve_net_tons,
    price_heat,
    settle_moisture_weight,
    settle_sulfur,
)
from .standards import (
    HEAT_REPRODUCIBILITY_KJKG,
    kjkg_to_kcal,
    moisture_reproducibility_pct,
    sulfur_reproducibility_pct,
)


class SettlementService:
    """无状态结算服务（可安全地在 HTTP 服务中共享单例）。"""

    def settle(self, batch: Batch) -> SettlementResult:
        self._validate(batch)
        contract = batch.contract
        now = datetime.now().replace(microsecond=0).isoformat()

        lab = batch.lab_report.measurement
        sup = batch.supplier_report.measurement
        ret: Optional[Report] = batch.retest_report

        adjudications = []
        traces: list[str] = []
        reasons: list[str] = []
        warnings: list[str] = []

        # ---------- 第 1 步：全水分裁定（直接测量值，必须先闭环） ----------
        mt_lab = float(lab.mt_pct)  # type: ignore[arg-type]
        mt_sup = float(sup.mt_pct)  # type: ignore[arg-type]
        mt_tol = contract.moisture_tolerance_pct
        if mt_tol is None:
            mt_tol = moisture_reproducibility_pct((mt_lab + mt_sup) / 2.0)
        mt_ret_value = (
            float(ret.measurement.mt_pct)
            if ret is not None and ret.measurement.mt_pct is not None
            else None
        )
        mt_adj = reconcile(
            parameter="mt_pct",
            name="全水分 Mt",
            unit="%",
            lab_value=mt_lab,
            supplier_value=mt_sup,
            tolerance=mt_tol,
            retest_value=mt_ret_value,
        )
        adjudications.append(mt_adj)
        traces.append(self._moisture_trace(mt_adj, mt_tol))

        if mt_adj.final_value is None:
            reasons.append(
                "全水分双方差值超出允许误差且无有效留存样复检结果，"
                "结算全水无法确定，整批暂停结算"
            )
            return self._pending_result(batch, now, adjudications, traces,
                                       reasons, warnings)

        mt_final_raw = float(mt_adj.final_value)
        mt_final = round(mt_final_raw, 2)

        # ---------- 第 2 步：用结算全水把热值/硫分统一折回收到基 ----------
        q_lab = lab.normalized_qnet_ar(mt_final_raw)
        q_sup = sup.normalized_qnet_ar(mt_final_raw)
        st_lab = lab.normalized_st_ar(mt_final_raw)
        st_sup = sup.normalized_st_ar(mt_final_raw)

        q_ret = self._retest_q(ret, mt_final_raw)
        st_ret = (
            ret.measurement.normalized_st_ar(mt_final_raw)
            if ret is not None and self._has_st(ret)
            else None
        )

        traces.append(self._heat_trace("化验室", batch.lab_report, lab, mt_final_raw, q_lab))
        traces.append(self._heat_trace("供方", batch.supplier_report, sup, mt_final_raw, q_sup))
        if ret is not None and q_ret is not None:
            traces.append(self._heat_trace("留存样复检", ret, ret.measurement, mt_final_raw, q_ret))
        traces.append(
            f"折算基准统一：以裁定后的结算全水 Mt={mt_final:.2f}% "
            f"（及各报告自身 Mad）将空干基指标折回收到基，"
            f"换算系数 1 kcal={contract.kcal_to_kj} kJ"
        )

        # ---------- 第 3 步：热值裁定（kJ/kg 口径） ----------
        q_tol = (
            contract.heat_tolerance_kjkg
            if contract.heat_tolerance_kjkg is not None
            else HEAT_REPRODUCIBILITY_KJKG
        )
        q_adj = reconcile(
            parameter="qnet_ar_kjkg",
            name="收到基低位发热量 Qnet,ar",
            unit="kJ/kg",
            lab_value=q_lab,
            supplier_value=q_sup,
            tolerance=q_tol,
            retest_value=q_ret,
        )
        adjudications.append(q_adj)

        # ---------- 第 4 步：硫分裁定（% 口径） ----------
        st_tol = contract.sulfur_tolerance_pct
        if st_tol is None:
            st_tol = sulfur_reproducibility_pct((st_lab + st_sup) / 2.0)
        st_adj = reconcile(
            parameter="st_ar_pct",
            name="收到基全硫 St,ar",
            unit="%",
            lab_value=st_lab,
            supplier_value=st_sup,
            tolerance=st_tol,
            retest_value=st_ret,
        )
        adjudications.append(st_adj)

        # ---------- 争议未闭环 → 待复检 ----------
        pending = [a for a in adjudications if a.final_value is None]
        if pending:
            for a in pending:
                reasons.append(
                    f"{a.name}：|化验室−供方|={a.difference:.3f}{a.unit} "
                    f"超过允许误差 {a.tolerance:.3f}{a.unit}，"
                    f"须用留存样复检并以复检为准"
                )
            return self._pending_result(batch, now, adjudications, traces,
                                       reasons, warnings, mt_final=mt_final)

        q_final = round(float(q_adj.final_value), 1)  # type: ignore[arg-type]
        st_final = round(float(st_adj.final_value), 2)  # type: ignore[arg-type]

        # ---------- 第 5 步：过磅重量 + 全水超标扣吨 ----------
        gross, tare, net = resolve_net_tons(
            batch.gross_tons, batch.tare_tons, batch.net_received_tons
        )
        weight = settle_moisture_weight(net, mt_final, contract, gross, tare)

        # ---------- 第 6 步：热值对照基准浮动计价 ----------
        heat = price_heat(q_final, contract)

        # ---------- 第 7 步：硫分超标另行扣价 ----------
        penalty_weight = (
            weight.settled_weight_tons
            if contract.penalty_weight_basis == "settled"
            else weight.net_received_tons
        )
        sulfur = settle_sulfur(st_final, penalty_weight, contract)

        # ---------- 第 8 步：汇总 ----------
        heat_amount = round(
            weight.settled_weight_tons * heat.unit_price_yuan_per_ton,
            contract.money_round,
        )
        sulfur_amount = sulfur.penalty_amount_yuan
        moisture_memo = round(
            weight.moisture_deducted_tons * heat.unit_price_yuan_per_ton,
            contract.money_round,
        )

        rejected = heat.reject or sulfur.reject
        if heat.reject:
            reasons.append(
                f"热值 {heat.final_qnet_ar_kcal:.1f} kcal/kg 低于合同拒收线 "
                f"{contract.heat_reject_below_kcal:,.0f} kcal/kg"
            )
        if sulfur.reject:
            reasons.append(
                f"全硫 {sulfur.final_st_ar_pct:.2f}% 高于合同拒收线 "
                f"{contract.sulfur_reject_above_pct:.2f}%"
            )
        if rejected:
            warnings.append(
                "触发合同拒收/拒收谈判条款：以下金额为按计价公式测算的参考值，"
                "是否接收、是否议价由商务与燃料部门按合同处置"
            )
            payable: Optional[float] = None
            status = SettlementStatus.REJECTED.value
        else:
            payable = round(heat_amount - sulfur_amount, contract.money_round)
            status = SettlementStatus.SETTLED.value
            if weight.excess_moisture_pp > 0:
                warnings.append(
                    f"全水超标 {weight.excess_moisture_pp:.2f} 个百分点，"
                    f"已按约定口径扣减 {weight.moisture_deducted_tons:,.3f} 吨"
                )
            if sulfur.excess_pp > 0:
                warnings.append(
                    f"硫分超标 {sulfur.excess_pp:.2f} 个百分点，"
                    f"已扣价 {sulfur.penalty_per_ton_yuan:,.2f} 元/吨"
                )
            if q_adj.decision == Decision.RETEST_GOVERNS.value or (
                mt_adj.decision == Decision.RETEST_GOVERNS.value
                or st_adj.decision == Decision.RETEST_GOVERNS.value
            ):
                warnings.append("本批含超差指标，最终采用留存样复检结果，结算单请附复检报告编号")

        totals = Totals(
            net_received_tons=weight.net_received_tons,
            moisture_deducted_tons=weight.moisture_deducted_tons,
            settled_weight_tons=weight.settled_weight_tons,
            heat_unit_price_yuan_per_ton=heat.unit_price_yuan_per_ton,
            heat_amount_yuan=heat_amount,
            sulfur_penalty_per_ton_yuan=sulfur.penalty_per_ton_yuan,
            sulfur_penalty_amount_yuan=sulfur_amount,
            moisture_deduction_memo_value_yuan=moisture_memo,
            payable_amount_yuan=payable,
        )

        return SettlementResult(
            batch_no=batch.batch_no,
            contract_no=contract.contract_no,
            status=status,
            adjudications=adjudications,
            conversion_traces=traces,
            final_mt_pct=mt_final,
            final_qnet_ar_kjkg=heat.final_qnet_ar_kjkg,
            final_qnet_ar_kcal=heat.final_qnet_ar_kcal,
            final_st_ar_pct=sulfur.final_st_ar_pct,
            weight=weight,
            heat=heat,
            sulfur=sulfur,
            totals=totals,
            warnings=warnings,
            reasons=reasons,
            supplier_name=batch.supplier_name,
            coal_type=batch.coal_type,
            weighbridge_no=batch.weighbridge_no,
            arrived_at=batch.arrived_at,
            settled_at=now,
        )

    # ------------------------------------------------------------------
    # 校验与辅助
    # ------------------------------------------------------------------

    def _validate(self, batch: Batch) -> None:
        c = batch.contract
        if not c.contract_no:
            raise ValidationError("合同条款缺少 contract_no")
        if c.benchmark_price_yuan_per_ton <= 0:
            raise ValidationError(
                "合同基准单价 benchmark_price_yuan_per_ton 必须为正数（合同必写项）"
            )
        if c.benchmark_q_kcal <= 0:
            raise ValidationError("合同基准热值 benchmark_q_kcal 必须为正数")
        if not (0 < c.moisture_limit_pct < 100):
            raise ValidationError("moisture_limit_pct 应在 (0,100) 区间")
        if not (0 <= c.sulfur_limit_pct < 100):
            raise ValidationError("sulfur_limit_pct 应在 [0,100) 区间")
        if c.sulfur_penalty_yuan_per_0_1pct < 0:
            raise ValidationError("硫分扣款标准不能为负")
        if c.heat_tolerance_kjkg is not None and c.heat_tolerance_kjkg <= 0:
            raise ValidationError("热值允许误差必须为正数")

        for label, report in (("化验室报告", batch.lab_report),
                              ("供方报告", batch.supplier_report)):
            if report is None or report.measurement is None:
                raise ValidationError(f"缺少{label}")
            m = report.measurement
            if m.mt_pct is None:
                raise ValidationError(f"{label}缺少全水分 mt_pct（全水是裁定与折算的基准）")
            if not (0 <= float(m.mt_pct) <= 100):
                raise ValidationError(f"{label}全水分 mt_pct={m.mt_pct} 超出 [0,100]")
            if m.mad_pct is not None and not (0 <= float(m.mad_pct) <= 100):
                raise ValidationError(f"{label}空干基水分 mad_pct 超出 [0,100]")
            if (m.qnet_ad_kjkg is None and m.qnet_ar_kjkg is None
                    and not (m.qgr_ad_kjkg is not None and m.had_pct is not None)):
                raise ValidationError(
                    f"{label}缺少热值数据：qnet_ad_kjkg(+mad_pct) / qnet_ar_kjkg / "
                    "qgr_ad_kjkg+had_pct 三选一"
                )
            if m.st_ad_pct is None and m.st_ar_pct is None:
                raise ValidationError(f"{label}缺少硫分数据 st_ad_pct 或 st_ar_pct")

        if batch.gross_tons is not None and batch.tare_tons is not None:
            if batch.gross_tons < 0 or batch.tare_tons < 0:
                raise ValidationError("毛重/皮重不能为负")
            if batch.gross_tons < batch.tare_tons:
                raise ValidationError("毛重小于皮重，请核对磅单")
        if batch.net_received_tons is not None and batch.net_received_tons < 0:
            raise ValidationError("净重不能为负")

    @staticmethod
    def _has_q(report: Report) -> bool:
        m = report.measurement
        return (
            m.qnet_ar_kjkg is not None
            or m.qnet_ad_kjkg is not None
            or (m.qgr_ad_kjkg is not None and m.had_pct is not None)
        )

    @staticmethod
    def _has_st(report: Report) -> bool:
        m = report.measurement
        return m.st_ar_pct is not None or m.st_ad_pct is not None

    def _retest_q(self, ret: Optional[Report], mt_final: float) -> Optional[float]:
        if ret is None or not self._has_q(ret):
            return None
        return ret.measurement.normalized_qnet_ar(mt_final)

    @staticmethod
    def _moisture_trace(mt_adj, tol: float) -> str:
        if mt_adj.decision == Decision.AVERAGED.value:
            return (
                f"全水裁定：化验室 {mt_adj.lab_value:.2f}% vs 供方 "
                f"{mt_adj.supplier_value:.2f}%，差值 {mt_adj.difference:.2f}% "
                f"≤ 允许差 {tol:.2f}%，采用平均 {mt_adj.final_value:.2f}%"
            )
        if mt_adj.decision == Decision.RETEST_GOVERNS.value:
            return f"全水超差，留存样复检值 {mt_adj.final_value:.2f}% 为准"
        return "全水超差且待复检"

    @staticmethod
    def _heat_trace(party_label: str, report: Report, m, mt_final: float, q_ar: float) -> str:
        if m.qnet_ar_kjkg is not None:
            return f"{party_label}：报告直接给出 Qnet,ar={q_ar:,.1f} kJ/kg"
        if m.qnet_ad_kjkg is not None and m.mad_pct is not None:
            return (
                f"{party_label}折算：Qnet,ar = ({m.qnet_ad_kjkg:,.1f} + 23×{m.mad_pct:.2f})"
                f" × (100−{mt_final:.2f})/(100−{m.mad_pct:.2f}) − 23×{mt_final:.2f}"
                f" = {q_ar:,.1f} kJ/kg（{kjkg_to_kcal(q_ar):,.1f} kcal/kg）"
            )
        return f"{party_label}：由高位发热量折算得到 Qnet,ar={q_ar:,.1f} kJ/kg"

    def _pending_result(
        self,
        batch: Batch,
        now: str,
        adjudications,
        traces,
        reasons,
        warnings,
        mt_final: Optional[float] = None,
    ) -> SettlementResult:
        return SettlementResult(
            batch_no=batch.batch_no,
            contract_no=batch.contract.contract_no,
            status=SettlementStatus.NEEDS_RETEST.value,
            adjudications=adjudications,
            conversion_traces=traces,
            final_mt_pct=mt_final,
            warnings=warnings,
            reasons=reasons,
            supplier_name=batch.supplier_name,
            coal_type=batch.coal_type,
            weighbridge_no=batch.weighbridge_no,
            arrived_at=batch.arrived_at,
            settled_at=now,
        )


def settle_batch(batch: Batch) -> SettlementResult:
    """便捷函数：用默认服务结算一个批次。"""
    return SettlementService().settle(batch)

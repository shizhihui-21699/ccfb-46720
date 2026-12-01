"""重量扣吨、热值浮动计价、硫分扣价的纯计算逻辑。

行业惯例补齐的扣款口径（均可在 ``ContractTerms`` 覆盖）：

全水扣吨（默认 ``excess_water``）：
    扣减吨数 = 过磅净重 × max(0, Mt结算 − Mt合同上限) / 100
    结算重量 = 过磅净重 − 扣减吨数
    即只把“超出合同全水的那部分水”从计重吨数中扣除，不影响干煤量计价逻辑。

全水扣吨（可选 ``dry_equivalent``，折干当量）：
    结算重量 = 过磅净重 × (100 − Mt实) / (100 − Mt上限)
    （仅当 Mt实 > Mt上限 时生效；把煤折算到合同水分基准的当量重量。）

热值浮动（默认 ``proportional``，按热值比例计价）：
    结算单价 = 基准单价 × 计价热值 / 基准热值
    计价热值可先按合同封顶/保底裁剪；拒收线只标记不参与裁剪。

硫分扣价（线性、按超 0.1 个百分点计档）：
    扣价(元/吨) = max(0, St结算 − St上限) / 0.1 × 每档扣款标准
    扣款金额 = 扣价 × 计费重量（默认扣水后结算吨，可改为过磅净重）。
"""

from __future__ import annotations

from typing import Optional

from .models import (
    ContractTerms,
    HeatPricing,
    HeatPricingMode,
    MoistureDeductionMode,
    SulfurPenalty,
    WeightSettlement,
    ValidationError,
)
from .standards import kjkg_to_kcal


def resolve_net_tons(
    gross_tons: Optional[float],
    tare_tons: Optional[float],
    net_received_tons: Optional[float],
) -> tuple[float, float, float]:
    """确定 (毛重, 皮重, 过磅净重)。优先使用直接给出的净重。"""
    if net_received_tons is not None:
        net = float(net_received_tons)
        gross = float(gross_tons) if gross_tons is not None else net + (
            float(tare_tons) if tare_tons is not None else 0.0
        )
        tare = float(tare_tons) if tare_tons is not None else gross - net
        return gross, tare, net

    if gross_tons is None or tare_tons is None:
        raise ValidationError(
            "过磅重量不全：需提供 net_received_tons，或同时提供 gross_tons 与 tare_tons"
        )
    gross = float(gross_tons)
    tare = float(tare_tons)
    net = gross - tare
    if net < 0:
        raise ValidationError(f"过磅净重为负（毛重 {gross} < 皮重 {tare}），请核对磅单")
    return gross, tare, net


def settle_moisture_weight(
    net_tons: float,
    final_mt_pct: float,
    contract: ContractTerms,
    gross_tons: float,
    tare_tons: float,
) -> WeightSettlement:
    """按结算全水与合同上限计算水分扣吨后的结算重量。"""
    mt = round(float(final_mt_pct), 2)
    limit = float(contract.moisture_limit_pct)
    excess = max(0.0, mt - limit)
    ndigits = contract.tons_round

    mode = contract.moisture_deduction_mode
    if mode == MoistureDeductionMode.EXCESS_WATER.value:
        deducted = net_tons * excess / 100.0
        settled = net_tons - deducted
        formula = (
            f"扣减吨数 = {net_tons:,.3f} t × max(0, {mt:.2f}%−{limit:.2f}%)/100"
            f" = {deducted:,.3f} t；"
            f"结算重量 = {net_tons:,.3f} − {deducted:,.3f} = {settled:,.3f} t"
        )
    elif mode == MoistureDeductionMode.DRY_EQUIVALENT.value:
        if excess > 0:
            settled = net_tons * (100.0 - mt) / (100.0 - limit)
        else:
            settled = net_tons
        deducted = net_tons - settled
        formula = (
            f"折干当量结算重量 = {net_tons:,.3f} × (100−{mt:.2f})/(100−{limit:.2f})"
            f" = {settled:,.3f} t；扣减 {deducted:,.3f} t"
        )
    else:
        raise ValidationError(f"未知的全水扣吨口径: {mode}")

    return WeightSettlement(
        gross_tons=round(gross_tons, ndigits),
        tare_tons=round(tare_tons, ndigits),
        net_received_tons=round(net_tons, ndigits),
        final_mt_pct=mt,
        moisture_limit_pct=limit,
        excess_moisture_pp=round(excess, 2),
        deduction_mode=mode,
        moisture_deducted_tons=round(deducted, ndigits),
        settled_weight_tons=round(settled, ndigits),
        formula=formula,
    )


def price_heat(qnet_ar_kjkg: float, contract: ContractTerms) -> HeatPricing:
    """按合同基准热值与浮动方式计算热值结算单价。"""
    q_kj = float(qnet_ar_kjkg)
    q_kcal = kjkg_to_kcal(q_kj, contract.kcal_to_kj)
    q0 = float(contract.benchmark_q_kcal)
    p0 = float(contract.benchmark_price_yuan_per_ton)

    pricing_q = q_kcal
    cap_applied = False
    floor_applied = False
    if contract.heat_price_cap_kcal is not None and q_kcal > float(
        contract.heat_price_cap_kcal
    ):
        pricing_q = float(contract.heat_price_cap_kcal)
        cap_applied = True
    if contract.heat_price_floor_kcal is not None and q_kcal < float(
        contract.heat_price_floor_kcal
    ):
        pricing_q = float(contract.heat_price_floor_kcal)
        floor_applied = True

    mode = contract.heat_pricing_mode
    if mode == HeatPricingMode.PROPORTIONAL.value:
        unit_price = p0 * pricing_q / q0
        formula = (
            f"结算单价 = 基准单价 {p0:,.2f} 元/t × 计价热值 "
            f"{pricing_q:,.1f} / 基准热值 {q0:,.0f} kcal/kg "
            f"= {unit_price:,.2f} 元/t"
        )
    elif mode == HeatPricingMode.PER_100KCAL.value:
        delta = contract.price_delta_per_100kcal_yuan
        if delta is None:
            raise ValidationError(
                "heat_pricing_mode=per_100kcal 时必须提供 "
                "price_delta_per_100kcal_yuan（每 100 kcal/kg 价差）"
            )
        unit_price = p0 + (pricing_q - q0) / 100.0 * float(delta)
        formula = (
            f"结算单价 = {p0:,.2f} + ({pricing_q:,.1f}−{q0:,.0f})/100 "
            f"× {float(delta):,.2f} = {unit_price:,.2f} 元/t"
        )
    else:
        raise ValidationError(f"未知的热值计价方式: {mode}")

    reject = (
        contract.heat_reject_below_kcal is not None
        and q_kcal < float(contract.heat_reject_below_kcal)
    )
    return HeatPricing(
        final_qnet_ar_kjkg=round(q_kj, 1),
        final_qnet_ar_kcal=round(q_kcal, 1),
        benchmark_q_kcal=q0,
        benchmark_price_yuan_per_ton=p0,
        mode=mode,
        pricing_q_kcal=round(pricing_q, 1),
        cap_applied=cap_applied,
        floor_applied=floor_applied,
        unit_price_yuan_per_ton=round(unit_price, contract.money_round),
        adjustment_yuan_per_ton=round(
            unit_price - p0, contract.money_round
        ),
        reject=reject,
        formula=formula,
    )


def settle_sulfur(
    st_ar_pct: float, penalty_weight_tons: float, contract: ContractTerms
) -> SulfurPenalty:
    """计算硫分超标扣价（按超 0.1 个百分点线性计扣）。"""
    st = round(float(st_ar_pct), 2)
    limit = float(contract.sulfur_limit_pct)
    rate = float(contract.sulfur_penalty_yuan_per_0_1pct)
    excess = max(0.0, st - limit)
    per_ton = excess / 0.1 * rate
    weight = float(penalty_weight_tons)
    amount = per_ton * weight
    reject = (
        contract.sulfur_reject_above_pct is not None
        and st > float(contract.sulfur_reject_above_pct)
    )
    formula = (
        f"超硫 = max(0, {st:.2f}%−{limit:.2f}%) = {excess:.2f} 个百分点；"
        f"扣价 = {excess:.2f}/0.1 × {rate:,.2f} 元/(t·0.1pp) "
        f"= {per_ton:,.2f} 元/t；"
        f"扣款 = {per_ton:,.2f} × {weight:,.3f} t = {amount:,.2f} 元"
    )
    return SulfurPenalty(
        final_st_ar_pct=st,
        sulfur_limit_pct=limit,
        excess_pp=round(excess, 2),
        rate_yuan_per_0_1pct=rate,
        penalty_per_ton_yuan=round(per_ton, contract.money_round),
        weight_basis=contract.penalty_weight_basis,
        penalty_weight_tons=round(weight, contract.tons_round),
        penalty_amount_yuan=round(amount, contract.money_round),
        reject=reject,
        formula=formula,
    )

"""入厂煤结算服务的数据模型与业务状态定义。"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Optional

from .standards import qnet_ad_from_qgr, qnet_ad_to_ar


class CoalSettlementError(ValueError):
    """结算业务错误基类（输入数据不合法、缺项等）。"""


class ValidationError(CoalSettlementError):
    """输入数据校验失败。"""


class Decision(str, Enum):
    """双方结果比对后的裁定方式。"""

    AVERAGED = "within_tolerance_averaged"        # 差值在允许误差内：取平均
    RETEST_GOVERNS = "retest_governs"            # 超差且有留存样复检：以复检为准
    RETEST_REQUIRED = "retest_required"          # 超差且无复检：暂停结算


class SettlementStatus(str, Enum):
    """批次结算整体状态。"""

    SETTLED = "SETTLED"                 # 已完成结算（可出结算单）
    NEEDS_RETEST = "NEEDS_RETEST"       # 争议未闭环，需留存样复检
    REJECTED = "REJECTED"               # 触发合同拒收/拒收谈判条款


class MoistureDeductionMode(str, Enum):
    """全水超标扣吨口径（行业惯例两种，默认第一种）。"""

    EXCESS_WATER = "excess_water"
    """只扣超标部分的水重：扣减吨数 = 净重 × max(0, Mt−Mt上限)/100。"""

    DRY_EQUIVALENT = "dry_equivalent"
    """按合同水分折算干煤当量：结算量 = 净重 × (100−Mt实)/(100−Mt上限)。"""


class HeatPricingMode(str, Enum):
    """热值浮动计价方式。"""

    PROPORTIONAL = "proportional"
    """按基准热值等比例计价：单价 = 基准单价 × 结算热值/基准热值（行业最常用）。"""

    PER_100KCAL = "per_100kcal"
    """每相差 100 kcal/kg 加减约定金额：单价 = 基准单价 + (Q−Q0)/100 × 价差。"""


@dataclass
class QualityMeasurement:
    """一份化验结果（某一方、某一批次的质量指标）。

    百分数单位均为 ``%``（数值 12.5 表示 12.5%）；
    发热量单位为 ``kJ/kg``（数值等同 J/g）。

    空干基指标（``qnet_ad_kjkg`` / ``mad_pct`` / ``st_ad_pct``）是化验室
    直接出具的原始结果；``mt_pct`` 为全水分（收到基口径，GB/T 211）。
    若报告直接给出收到基结果（``qnet_ar_kjkg`` / ``st_ar_pct``），
    折算时优先直接采用。
    """

    mad_pct: Optional[float] = None          # 空气干燥基水分 Mad (%)
    mt_pct: Optional[float] = None           # 全水分 Mt (%)，收到基
    qnet_ad_kjkg: Optional[float] = None    # 空干基低位发热量 Qnet,ad
    qgr_ad_kjkg: Optional[float] = None    # 空干基高位发热量 Qgr,ad（可选）
    had_pct: Optional[float] = None          # 空干基氢 Had (%)（有高位值时用于换算）
    qnet_ar_kjkg: Optional[float] = None    # 直接出具的收到基低位发热量（可选）
    st_ad_pct: Optional[float] = None      # 空干基全硫 St,ad (%)
    st_ar_pct: Optional[float] = None        # 直接出具的收到基全硫（可选）
    ash_ad_pct: Optional[float] = None      # 空干基灰分 Aad (%)，留档扩展用
    note: Optional[str] = None

    def normalized_qnet_ar(self, mt_final_pct: float) -> float:
        """按结算全水把本报告热值统一折到收到基低位（kJ/kg）。"""
        if self.qnet_ar_kjkg is not None:
            return float(self.qnet_ar_kjkg)
        if self.qnet_ad_kjkg is not None and self.mad_pct is not None:
            return qnet_ad_to_ar(
                self.qnet_ad_kjkg, self.mad_pct, mt_final_pct
            )
        if (
            self.qgr_ad_kjkg is not None
            and self.had_pct is not None
            and self.mad_pct is not None
        ):
            qnet_ad = qnet_ad_from_qgr(
                self.qgr_ad_kjkg, self.had_pct, self.mad_pct
            )
            return qnet_ad_to_ar(qnet_ad, self.mad_pct, mt_final_pct)
        raise CoalSettlementError(
            "发热量数据不足：需提供 qnet_ad_kjkg 与 mad_pct，"
            "或 qgr_ad_kjkg+had_pct+mad_pct，或直接提供 qnet_ar_kjkg"
        )

    def normalized_st_ar(self, mt_final_pct: float) -> float:
        """把本报告全硫统一折到收到基（%）。"""
        if self.st_ar_pct is not None:
            return float(self.st_ar_pct)
        if self.st_ad_pct is not None and self.mad_pct is not None:
            from .standards import constituent_ad_to_ar

            return constituent_ad_to_ar(
                self.st_ad_pct, self.mad_pct, mt_final_pct
            )
        raise CoalSettlementError(
            "硫分数据不足：需提供 st_ad_pct 与 mad_pct，或直接提供 st_ar_pct"
        )


@dataclass
class Report:
    """一方出具的一份化验报告。"""

    party: str                                  # plant_lab / supplier / retest 或自定义
    measurement: QualityMeasurement
    report_no: Optional[str] = None
    sample_no: Optional[str] = None
    tested_at: Optional[str] = None
    lab_name: Optional[str] = None
    note: Optional[str] = None


@dataclass
class ContractTerms:
    """合同结算条款。

    合同已写死的内容（基准热值、基准单价、合同全水上限、硫上限、价差等）
    由调用方按合同填入；**未写死的扣款口径由本服务按行业惯例给默认值**，
    所有默认值均可在 JSON 合同中覆盖。
    """

    contract_no: str
    # —— 热值浮动计价 ——
    benchmark_q_kcal: float = 5000.0
    """合同基准收到基低位热值（kcal/kg，动力煤常见 5000）。"""
    benchmark_price_yuan_per_ton: float = 0.0
    """基准热值对应的到厂结算单价（元/吨），合同必写，>0。"""
    kcal_to_kj: float = 4.1816
    """kcal↔kJ 换算系数（煤贸惯例 4.1816；部分合同用 4.1868）。"""
    heat_pricing_mode: str = HeatPricingMode.PROPORTIONAL.value
    price_delta_per_100kcal_yuan: Optional[float] = None
    """per_100kcal 模式下每 100 kcal/kg 的价差（元/吨）。"""
    heat_price_cap_kcal: Optional[float] = None
    """计价热值封顶（kcal/kg），None 不封顶。"""
    heat_price_floor_kcal: Optional[float] = None
    """计价热值保底（kcal/kg），None 不保底。"""
    heat_reject_below_kcal: Optional[float] = 4000.0
    """热值拒收线（kcal/kg），低于此值标记 REJECTED；None 不设。"""

    # —— 全水超标扣吨 ——
    moisture_limit_pct: float = 12.0
    """合同全水上限 Mt,max（%）。行业常见 12%（也有 10/14/15%，按合同改）。"""
    moisture_deduction_mode: str = MoistureDeductionMode.EXCESS_WATER.value

    # —— 硫分超标扣价 ——
    sulfur_limit_pct: float = 0.80
    """合同收到基全硫上限 St,max（%）。低硫动力煤常见 0.8%，也常见 1.0%。"""
    sulfur_penalty_yuan_per_0_1pct: float = 8.0
    """硫分每超 0.1 个百分点扣价（元/吨）。行业常见 5~10 元，默认 8 元。"""
    sulfur_reject_above_pct: Optional[float] = 1.50
    """硫分拒收线（%），高于此值标记 REJECTED；行业常见 1.5%~2.0%。"""
    penalty_weight_basis: str = "settled"
    """硫分扣款计费重量基准：settled=扣水后结算吨；received=过磅净重。"""

    # —— 双方结果允许误差（裁定口径）——
    heat_tolerance_kjkg: Optional[float] = 300.0
    """热值差值允许误差（kJ/kg）。默认取 GB/T 213 再现性临界差 300
    （≈72 kcal/kg）；合同常放宽到 400~500。"""
    moisture_tolerance_pct: Optional[float] = None
    """全水差值允许误差（个百分点）。None=按 GB/T 211 随水分档位取 0.5/0.6。"""
    sulfur_tolerance_pct: Optional[float] = None
    """硫分差值允许误差（个百分点）。None=按 GB/T 214 随硫档位取 0.10/0.20/0.30。"""

    # —— 舍入口径 ——
    tons_round: int = 3
    money_round: int = 2


@dataclass
class Batch:
    """一批入厂煤的结算输入：过磅信息 + 合同 + 双方（及可选复检）报告。"""

    batch_no: str
    contract: ContractTerms
    lab_report: Report
    supplier_report: Report
    gross_tons: Optional[float] = None       # 过磅毛重（吨）
    tare_tons: Optional[float] = None        # 皮重（吨）
    net_received_tons: Optional[float] = None  # 过磅净重（吨）；给了就优先用
    retest_report: Optional[Report] = None  # 留存样复检报告（超差后才有）
    supplier_name: Optional[str] = None
    coal_type: Optional[str] = "动力煤"
    weighbridge_no: Optional[str] = None
    arrived_at: Optional[str] = None


@dataclass
class Adjudication:
    """单项指标（全水/热值/硫分）的比对裁定记录。"""

    parameter: str
    name: str
    unit: str
    lab_value: float
    supplier_value: float
    difference: float
    tolerance: float
    decision: str
    rule: str
    final_value: Optional[float] = None
    retest_value: Optional[float] = None


@dataclass
class WeightSettlement:
    """过磅重量与全水扣吨结果。"""

    gross_tons: float
    tare_tons: float
    net_received_tons: float
    final_mt_pct: float
    moisture_limit_pct: float
    excess_moisture_pp: float
    deduction_mode: str
    moisture_deducted_tons: float
    settled_weight_tons: float
    formula: str


@dataclass
class HeatPricing:
    """热值折算与浮动计价结果。"""

    final_qnet_ar_kjkg: float
    final_qnet_ar_kcal: float
    benchmark_q_kcal: float
    benchmark_price_yuan_per_ton: float
    mode: str
    pricing_q_kcal: float
    cap_applied: bool
    floor_applied: bool
    unit_price_yuan_per_ton: float
    adjustment_yuan_per_ton: float
    reject: bool
    formula: str


@dataclass
class SulfurPenalty:
    """硫分超标扣价结果。"""

    final_st_ar_pct: float
    sulfur_limit_pct: float
    excess_pp: float
    rate_yuan_per_0_1pct: float
    penalty_per_ton_yuan: float
    weight_basis: str
    penalty_weight_tons: float
    penalty_amount_yuan: float
    reject: bool
    formula: str


@dataclass
class Totals:
    """结算金额汇总。"""

    net_received_tons: float
    moisture_deducted_tons: float
    settled_weight_tons: float
    heat_unit_price_yuan_per_ton: float
    heat_amount_yuan: float
    sulfur_penalty_per_ton_yuan: float
    sulfur_penalty_amount_yuan: float
    moisture_deduction_memo_value_yuan: float = 0.0
    payable_amount_yuan: Optional[float] = None
    currency: str = "CNY"


@dataclass
class SettlementResult:
    """一批煤的完整结算结果（可直接序列化为 JSON，或渲染结算单）。"""

    batch_no: str
    contract_no: str
    status: str
    adjudications: list[Adjudication] = field(default_factory=list)
    conversion_traces: list[str] = field(default_factory=list)
    final_mt_pct: Optional[float] = None
    final_qnet_ar_kjkg: Optional[float] = None
    final_qnet_ar_kcal: Optional[float] = None
    final_st_ar_pct: Optional[float] = None
    weight: Optional[WeightSettlement] = None
    heat: Optional[HeatPricing] = None
    sulfur: Optional[SulfurPenalty] = None
    totals: Optional[Totals] = None
    warnings: list[str] = field(default_factory=list)
    reasons: list[str] = field(default_factory=list)
    supplier_name: Optional[str] = None
    coal_type: Optional[str] = None
    weighbridge_no: Optional[str] = None
    arrived_at: Optional[str] = None
    settled_at: Optional[str] = None

    def to_dict(self) -> dict[str, Any]:
        """转为纯 JSON 友好的 dict（嵌套 dataclass 递归展开）。"""
        from dataclasses import asdict

        return asdict(self)

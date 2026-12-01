"""煤炭质量折算公式与国标允许误差口径。

约定：
- 所有质量百分数一律以“数值”传入，例如全水 12.5% 传 ``12.5``，而不是 ``0.125``。
- 发热量内部统一使用 ``kJ/kg``。煤的发热量 ``J/g`` 与 ``kJ/kg`` 数值相等。
- 合同常用 ``kcal/kg``（俗称“大卡”）。煤贸/煤检惯例采用
  ``1 kcal = 4.1816 kJ``（量热体系常用换算）；若合同约定按 4.1868，
  可在 ``ContractTerms.kcal_to_kj`` 中覆盖。

公式依据：GB/T 483《煤炭分析试验方法一般规定》、GB/T 213《煤的发热量测定方法》、
GB/T 211《煤中全水分的测定方法》、GB/T 214《煤中全硫的测定方法》。
"""

from __future__ import annotations

#: 煤贸惯例：1 kcal/kg 对应 4.1816 kJ/kg
KJ_PER_KCAL_COAL: float = 4.1816

#: GB/T 213-2008 发热量精密度（高位发热量 Qgr,ad，J/g = kJ/kg）
HEAT_REPEATABILITY_KJKG: float = 120.0   # 重复性限 r
HEAT_REPRODUCIBILITY_KJKG: float = 300.0  # 再现性临界差 R（不同实验室间差值允许口径）

#: 高位→低位发热量修正系数：氢项 206·Had、空干基水分项 23·Mad
HYDROGEN_LHV_CORRECTION: float = 206.0
MOISTURE_LHV_CORRECTION: float = 23.0


def kcal_to_kjkg(kcal: float, kcal_to_kj: float = KJ_PER_KCAL_COAL) -> float:
    """kcal/kg（大卡）换算为 kJ/kg。"""
    return float(kcal) * kcal_to_kj


def kjkg_to_kcal(kjkg: float, kcal_to_kj: float = KJ_PER_KCAL_COAL) -> float:
    """kJ/kg 换算为 kcal/kg（大卡）。"""
    return float(kjkg) / kcal_to_kj


def qnet_ad_from_qgr(
    qgr_ad_kjkg: float, had_pct: float, mad_pct: float
) -> float:
    """空干基高位发热量折算为空干基低位发热量。

    ``Qnet,ad = Qgr,ad - 206·Had - 23·Mad``（Q 单位 J/g 或 kJ/kg）。
    """
    return (
        float(qgr_ad_kjkg)
        - HYDROGEN_LHV_CORRECTION * float(had_pct)
        - MOISTURE_LHV_CORRECTION * float(mad_pct)
    )


def qnet_ad_to_ar(
    qnet_ad_kjkg: float, mad_pct: float, mt_pct: float
) -> float:
    """空干基低位发热量折算为收到基低位发热量。

    由 GB/T 213 的基换算式
    ``Qnet,ar = (Qgr,ad - 206·Had)·(100-Mt)/(100-Mad) - 23·Mt``
    与 ``Qnet,ad = Qgr,ad - 206·Had - 23·Mad`` 联立得到：

    .. math::

        Q_{net,ar} = (Q_{net,ad} + 23 M_{ad})\\frac{100-M_t}{100-M_{ad}} - 23 M_t

    当 ``Mt == Mad`` 时退化为原值（同一水分基准），可用于自检。
    """
    mad = float(mad_pct)
    mt = float(mt_pct)
    ratio = (100.0 - mt) / (100.0 - mad)
    return (
        float(qnet_ad_kjkg) + MOISTURE_LHV_CORRECTION * mad
    ) * ratio - MOISTURE_LHV_CORRECTION * mt


def constituent_ad_to_ar(x_ad_pct: float, mad_pct: float, mt_pct: float) -> float:
    """任意组成指标（如全硫 St）由空干基折算到收到基。

    ``X_ar = X_ad · (100 - Mt) / (100 - Mad)``。
    """
    return float(x_ad_pct) * (100.0 - float(mt_pct)) / (100.0 - float(mad_pct))


def moisture_reproducibility_pct(mt_pct: float) -> float:
    """GB/T 211-2017 全水分再现性临界差（单位：个百分点）。

    Mt < 10.0% 时为 0.5；Mt ≥ 10.0% 时为 0.6。
    （同标准重复性限分别为 0.4 / 0.5，买卖双方实验室比对采用再现性口径。）
    """
    return 0.5 if float(mt_pct) < 10.0 else 0.6


def sulfur_reproducibility_pct(st_pct: float) -> float:
    """GB/T 214-2007 全硫再现性临界差（单位：个百分点，干燥基量级）。

    St < 1.00% → 0.10；1.00% ≤ St ≤ 4.00% → 0.20；St > 4.00% → 0.30。
    """
    st = float(st_pct)
    if st < 1.0:
        return 0.10
    if st <= 4.0:
        return 0.20
    return 0.30


def round_to(value: float, digits: int) -> float:
    """统一舍入入口（避免到处写 round 造成口径分散）。"""
    return round(float(value), digits)

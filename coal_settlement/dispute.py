"""化验结果比对与争议裁定。

裁定规则（按用户业务要求）：
1. 化验室与供方结果差值 ≤ 合同/国标允许误差 → 取两者算术平均；
2. 差值 > 允许误差 → 启用留存样复检：
   - 已提供复检结果 → 以复检值为最终采用值；
   - 未提供复检结果 → 该指标标记 ``retest_required``，批次暂停结算。

各指标独立裁定（全水先于折算、热值/硫分在统一折到收到基后比对），
因此复检只接管真正超差的指标。
"""

from __future__ import annotations

from typing import Optional

from .models import Adjudication, Decision


def reconcile(
    *,
    parameter: str,
    name: str,
    unit: str,
    lab_value: float,
    supplier_value: float,
    tolerance: float,
    retest_value: Optional[float] = None,
) -> Adjudication:
    """对单项指标执行“允许差内平均 / 超差复检为准”的裁定。"""
    lab = float(lab_value)
    sup = float(supplier_value)
    tol = float(tolerance)
    diff = abs(lab - sup)

    if diff <= tol + 1e-9:
        final = (lab + sup) / 2.0
        return Adjudication(
            parameter=parameter,
            name=name,
            unit=unit,
            lab_value=round(lab, 4),
            supplier_value=round(sup, 4),
            difference=round(diff, 4),
            tolerance=round(tol, 4),
            decision=Decision.AVERAGED.value,
            rule=(
                f"|化验室−供方|={diff:.3f}{unit} ≤ 允许误差 {tol:.3f}{unit}，"
                f"双方结果一致，取算术平均 {final:.3f}{unit}"
            ),
            final_value=final,
        )

    if retest_value is not None:
        ret = float(retest_value)
        return Adjudication(
            parameter=parameter,
            name=name,
            unit=unit,
            lab_value=round(lab, 4),
            supplier_value=round(sup, 4),
            difference=round(diff, 4),
            tolerance=round(tol, 4),
            decision=Decision.RETEST_GOVERNS.value,
            rule=(
                f"差值 {diff:.3f}{unit} > 允许误差 {tol:.3f}{unit}，"
                f"启用留存样复检，按合同约定以复检结果 {ret:.3f}{unit} 为最终结算依据"
            ),
            final_value=ret,
            retest_value=ret,
        )

    return Adjudication(
        parameter=parameter,
        name=name,
        unit=unit,
        lab_value=round(lab, 4),
        supplier_value=round(sup, 4),
        difference=round(diff, 4),
        tolerance=round(tol, 4),
        decision=Decision.RETEST_REQUIRED.value,
        rule=(
            f"差值 {diff:.3f}{unit} > 允许误差 {tol:.3f}{unit}，"
            f"须用留存样复检并以复检为准；当前未提供复检结果，暂停结算"
        ),
        final_value=None,
    )

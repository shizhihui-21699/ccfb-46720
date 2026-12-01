"""结算单渲染：Markdown（可存档/贴系统）与等宽纯文本（终端/打印）。"""

from __future__ import annotations

import unicodedata
from typing import Any, Sequence

from .models import SettlementResult, SettlementStatus


# ---------------------------------------------------------------------------
# 格式化小工具
# ---------------------------------------------------------------------------

def money(v: float | None) -> str:
    return "—" if v is None else f"{v:,.2f}"


def tons(v: float | None) -> str:
    return "—" if v is None else f"{v:,.3f}"


def num(v: float | None, digits: int = 2) -> str:
    return "—" if v is None else f"{v:,.{digits}f}"


def status_cn(status: str) -> str:
    return {
        SettlementStatus.SETTLED.value: "已结算",
        SettlementStatus.NEEDS_RETEST.value: "待留存样复检",
        SettlementStatus.REJECTED.value: "触发拒收条款",
    }.get(status, status)


def decision_cn(decision: str) -> str:
    return {
        "within_tolerance_averaged": "允许差内·取平均",
        "retest_governs": "超差·复检为准",
        "retest_required": "超差·待复检",
    }.get(decision, decision)


def _width(s: Any) -> int:
    """终端显示宽度：CJK/全角字符按 2 计。"""
    return sum(
        2 if unicodedata.east_asian_width(ch) in ("F", "W") else 1
        for ch in str(s)
    )


def _pad(s: Any, width: int) -> str:
    return str(s) + " " * max(0, width - _width(s))


def _pad_left(s: Any, width: int) -> str:
    return " " * max(0, width - _width(s)) + str(s)


def deduct_money(v: float | None) -> str:
    """扣款金额展示：0 显示 0.00，非零加中文负号。"""
    if v is None:
        return "—"
    if abs(v) < 0.005:
        return "0.00"
    return f"−{money(v)}"


def _text_table(
    headers: Sequence[str],
    rows: Sequence[Sequence[Any]],
    right_cols: Sequence[int] = (),
) -> str:
    str_rows = [[("" if v is None else str(v)) for v in row] for row in rows]
    right = set(right_cols)
    widths = [_width(h) for h in headers]
    for row in str_rows:
        for i, cell in enumerate(row):
            widths[i] = max(widths[i], _width(cell))

    def align(text: str, i: int) -> str:
        return _pad_left(text, widths[i]) if i in right else _pad(text, widths[i])

    gap = "  "
    head = gap.join(align(h, i) for i, h in enumerate(headers)).rstrip()
    sep = gap.join("-" * widths[i] for i in range(len(headers)))
    body = [
        gap.join(align(cell, i) for i, cell in enumerate(row)).rstrip()
        for row in str_rows
    ]
    return "\n".join([head, sep, *body])


# ---------------------------------------------------------------------------
# Markdown
# ---------------------------------------------------------------------------

def render_markdown(r: SettlementResult) -> str:
    L: list[str] = []
    L.append(f"# 入厂煤结算单　{r.batch_no}")
    L.append("")
    L.append(
        f"- 供应商：{r.supplier_name or '—'}　|　煤种：{r.coal_type or '—'}"
        f"　|　合同号：{r.contract_no}"
    )
    L.append(
        f"- 磅单号：{r.weighbridge_no or '—'}　|　到厂时间：{r.arrived_at or '—'}"
        f"　|　出具时间：{r.settled_at or '—'}"
    )
    badge = {
        SettlementStatus.SETTLED.value: "✅ 已结算",
        SettlementStatus.NEEDS_RETEST.value: "⚠️ 待留存样复检（暂不出结算）",
        SettlementStatus.REJECTED.value: "⛔ 触发拒收条款（金额为参考测算）",
    }.get(r.status, r.status)
    L.append(f"- 结算状态：**{badge}**")
    L.append("")

    # 一、争议裁定
    L.append("## 一、化验结果比对与争议裁定")
    L.append("")
    L.append(
        "| 指标 | 化验室 | 供方 | 差值 | 允许误差 | 裁定方式 | 采用值 |\n"
        "|---|---:|---:|---:|---:|---|---:|"
    )
    for a in r.adjudications:
        L.append(
            f"| {a.name}（{a.unit}） | {num(a.lab_value, 2 if a.unit=='%' else 1)} "
            f"| {num(a.supplier_value, 2 if a.unit=='%' else 1)} "
            f"| {num(a.difference, 2 if a.unit=='%' else 1)} "
            f"| {num(a.tolerance, 2 if a.unit=='%' else 1)} "
            f"| {decision_cn(a.decision)} | {num(a.final_value, 2 if a.unit=='%' else 1)} "
            f"|"
        )
    L.append("")
    L.append("裁定依据：")
    for a in r.adjudications:
        L.append(f"- **{a.name}**：{a.rule}")
    L.append("")
    if r.conversion_traces:
        L.append("基值折算轨迹：")
        for t in r.conversion_traces:
            L.append(f"- {t}")
        L.append("")

    if r.status == SettlementStatus.NEEDS_RETEST.value:
        L.append("## 待办事项")
        L.append("")
        for reason in r.reasons:
            L.append(f"- {reason}")
        L.append("")
        L.append("> 请立即调取本批**共同留存样**安排复检；复检报告录入后重新执行结算，"
                 "超差指标一律以复检值为准。")
        L.append("")
        return "\n".join(L)

    assert r.weight and r.heat and r.sulfur and r.totals

    # 二、重量与水分扣吨
    w = r.weight
    L.append("## 二、过磅重量与全水超标扣吨")
    L.append("")
    L.append(
        "| 毛重(t) | 皮重(t) | 过磅净重(t) | 结算全水 Mt | 合同上限 | 超标(pp) "
        "| 扣吨口径 | 扣减吨数(t) | 结算重量(t) |\n"
        "|---:|---:|---:|---:|---:|---:|---|---:|---:|"
    )
    L.append(
        f"| {tons(w.gross_tons)} | {tons(w.tare_tons)} | {tons(w.net_received_tons)} "
        f"| {num(w.final_mt_pct)}% | {num(w.moisture_limit_pct)}% "
        f"| {num(w.excess_moisture_pp)} | "
        f"{'只扣超标水' if w.deduction_mode=='excess_water' else '折干当量'} "
        f"| {tons(w.moisture_deducted_tons)} | **{tons(w.settled_weight_tons)}** |"
    )
    L.append("")
    L.append(f"计算式：{w.formula}")
    L.append("")

    # 三、热值计价
    h = r.heat
    L.append("## 三、热值浮动计价（收到基低位发热量对照合同基准）")
    L.append("")
    L.append(
        f"- 采用结算热值：**{num(h.final_qnet_ar_kjkg, 1)} kJ/kg** "
        f"= **{num(h.final_qnet_ar_kcal, 1)} kcal/kg**"
    )
    L.append(
        f"- 合同基准：{h.benchmark_q_kcal:,.0f} kcal/kg 对应基准单价 "
        f"{money(h.benchmark_price_yuan_per_ton)} 元/t；"
        f"计价方式：{'按热值比例浮动' if h.mode=='proportional' else '每100大卡价差浮动'}"
    )
    flags = []
    if h.cap_applied:
        flags.append(f"触发封顶，计价热值按 {h.pricing_q_kcal:,.1f} 计")
    if h.floor_applied:
        flags.append(f"触发保底，计价热值按 {h.pricing_q_kcal:,.1f} 计")
    if flags:
        L.append("- " + "；".join(flags))
    L.append(f"- 结算单价：**{money(h.unit_price_yuan_per_ton)} 元/t**"
             f"（较基准 {h.adjustment_yuan_per_ton:+.2f} 元/t）")
    L.append(f"- 计算式：{h.formula}")
    L.append("")

    # 四、硫分扣价
    s = r.sulfur
    L.append("## 四、硫分超标扣价")
    L.append("")
    L.append(
        "| 结算全硫 St,ar | 合同上限 | 超标(pp) | 扣款标准 | 扣价(元/t) "
        "| 计费重量基准 | 计费重量(t) | 扣款金额(元) |\n"
        "|---:|---:|---:|---:|---:|---|---:|---:|"
    )
    L.append(
        f"| {num(s.final_st_ar_pct)}% | {num(s.sulfur_limit_pct)}% "
        f"| {num(s.excess_pp)} | {money(s.rate_yuan_per_0_1pct)} 元/(t·0.1pp) "
        f"| **{money(s.penalty_per_ton_yuan)}** "
        f"| {'扣水后结算吨' if s.weight_basis=='settled' else '过磅净重'} "
        f"| {tons(s.penalty_weight_tons)} | **{deduct_money(s.penalty_amount_yuan)}** |"
    )
    L.append("")
    L.append(f"计算式：{s.formula}")
    L.append("")

    # 五、汇总
    t = r.totals
    L.append("## 五、结算金额汇总")
    L.append("")
    L.append(
        "| 项目 | 数量(t) | 单价/标准 | 金额(元) |\n"
        "|---|---:|---:|---:|"
    )
    L.append(
        f"| 热值货款 | {tons(t.settled_weight_tons)} | "
        f"{money(t.heat_unit_price_yuan_per_ton)} 元/t | "
        f"{money(t.heat_amount_yuan)} |"
    )
    L.append(
        f"| 硫分超标扣款 | {tons(s.penalty_weight_tons)} "
        f"| {money(t.sulfur_penalty_per_ton_yuan)} 元/t | "
        f"{deduct_money(t.sulfur_penalty_amount_yuan)} |"
    )
    L.append(
        f"| 全水扣吨（已在结算重量中扣除 {tons(t.moisture_deducted_tons)} t，"
        f"对应货款备忘值 {money(t.moisture_deduction_memo_value_yuan)} 元） "
        f"| — | — | 不另计 |"
    )
    if r.status == SettlementStatus.REJECTED.value:
        L.append(f"| **参考测算金额（未生效）** | — | — | **{money(t.heat_amount_yuan - t.sulfur_penalty_amount_yuan)}** |")
        L.append("| **应付结算金额** | — | — | **不予结算/待商务处置** |")
    else:
        L.append(f"| **应付结算金额（含税口径以合同为准）** | — | — | **{money(t.payable_amount_yuan)}** |")
    L.append("")

    if r.warnings:
        L.append("## 提示")
        L.append("")
        for wmsg in r.warnings:
            L.append(f"- {wmsg}")
        L.append("")
    if r.reasons:
        L.append("## 拒收/异常原因")
        L.append("")
        for reason in r.reasons:
            L.append(f"- {reason}")
        L.append("")

    L.append("> 本结算单由入厂煤结算服务按合同条款与行业惯例口径自动测算；"
             "争议指标以留存样复检结果为准。")
    return "\n".join(L)


# ---------------------------------------------------------------------------
# 纯文本（终端）
# ---------------------------------------------------------------------------

def render_text(r: SettlementResult) -> str:
    out: list[str] = []
    bar = "─" * 78
    dbl = "═" * 78
    out.append(dbl)
    out.append(f"入厂煤结算单  {r.batch_no}")
    out.append(dbl)
    out.append(
        f"供应商: {r.supplier_name or '—'}    煤种: {r.coal_type or '—'}    "
        f"合同号: {r.contract_no}"
    )
    out.append(
        f"磅单号: {r.weighbridge_no or '—'}    到厂: {r.arrived_at or '—'}    "
        f"状态: {status_cn(r.status)}"
    )
    out.append("")
    out.append(bar)
    out.append("一、化验结果比对与争议裁定")
    out.append(bar)
    rows = []
    for a in r.adjudications:
        d = 2 if a.unit == "%" else 1
        rows.append([
            f"{a.name}({a.unit})",
            num(a.lab_value, d), num(a.supplier_value, d),
            num(a.difference, d), num(a.tolerance, d),
            decision_cn(a.decision), num(a.final_value, d),
        ])
    out.append(_text_table(
        ["指标", "化验室", "供方", "差值", "允许差", "裁定", "采用值"], rows,
        right_cols=(1, 2, 3, 4, 6),
    ))
    out.append("")
    for a in r.adjudications:
        out.append(f"  · {a.rule}")
    if r.conversion_traces:
        out.append("")
        out.append("折算轨迹:")
        for t in r.conversion_traces:
            out.append(f"  - {t}")
    out.append("")

    if r.status == SettlementStatus.NEEDS_RETEST.value:
        out.append(bar)
        out.append("待办: 调取共同留存样复检，复检录入后重新结算")
        out.append(bar)
        for reason in r.reasons:
            out.append(f"  ! {reason}")
        out.append("")
        return "\n".join(out)

    assert r.weight and r.heat and r.sulfur and r.totals
    w, h, s, t = r.weight, r.heat, r.sulfur, r.totals

    out.append(bar)
    out.append("二、过磅重量与全水扣吨")
    out.append(bar)
    out.append(_text_table(
        ["毛重t", "皮重t", "净重t", "Mt结算%", "上限%", "超标pp", "扣减t", "结算t"],
        [[tons(w.gross_tons), tons(w.tare_tons), tons(w.net_received_tons),
          num(w.final_mt_pct), num(w.moisture_limit_pct), num(w.excess_moisture_pp),
          tons(w.moisture_deducted_tons), tons(w.settled_weight_tons)]],
        right_cols=tuple(range(8)),
    ))
    out.append(f"  {w.formula}")
    out.append("")

    out.append(bar)
    out.append("三、热值浮动计价")
    out.append(bar)
    out.append(
        f"  采用 Qnet,ar = {num(h.final_qnet_ar_kjkg, 1)} kJ/kg "
        f"= {num(h.final_qnet_ar_kcal, 1)} kcal/kg"
    )
    out.append(
        f"  基准 {h.benchmark_q_kcal:,.0f} kcal/kg @ {money(h.benchmark_price_yuan_per_ton)} 元/t；"
        f"单价 {money(h.unit_price_yuan_per_ton)} 元/t（{h.adjustment_yuan_per_ton:+.2f}）"
    )
    if h.cap_applied or h.floor_applied:
        out.append(f"  封顶/保底裁剪后计价热值 {h.pricing_q_kcal:,.1f} kcal/kg")
    out.append(f"  {h.formula}")
    out.append("")

    out.append(bar)
    out.append("四、硫分超标扣价")
    out.append(bar)
    out.append(_text_table(
        ["St,ar%", "上限%", "超标pp", "扣价元/t", "计费t", "扣款元"],
        [[num(s.final_st_ar_pct), num(s.sulfur_limit_pct), num(s.excess_pp),
          money(s.penalty_per_ton_yuan), tons(s.penalty_weight_tons),
          deduct_money(s.penalty_amount_yuan)]],
        right_cols=tuple(range(6)),
    ))
    out.append(f"  {s.formula}")
    out.append("")

    out.append(bar)
    out.append("五、结算汇总（元）")
    out.append(bar)
    out.append(_text_table(
        ["项目", "数量(t)", "单价", "金额(元)"],
        [
            ["热值货款", tons(t.settled_weight_tons),
             money(t.heat_unit_price_yuan_per_ton), money(t.heat_amount_yuan)],
            ["硫分扣款", tons(s.penalty_weight_tons),
             money(t.sulfur_penalty_per_ton_yuan),
             deduct_money(t.sulfur_penalty_amount_yuan)],
            ["全水扣吨(已扣)", tons(t.moisture_deducted_tons), "—",
             f"备忘 {money(t.moisture_deduction_memo_value_yuan)}"],
        ],
        right_cols=(1, 2, 3),
    ))
    if r.status == SettlementStatus.REJECTED.value:
        ref = t.heat_amount_yuan - t.sulfur_penalty_amount_yuan
        out.append(f"  参考测算金额: {money(ref)} 元；触发拒收条款，应付: 待商务处置")
    else:
        out.append(f"  >>> 应付结算金额: {money(t.payable_amount_yuan)} 元 <<<")
    out.append("")
    for wmsg in r.warnings:
        out.append(f"  * {wmsg}")
    for reason in r.reasons:
        out.append(f"  ! {reason}")
    out.append(dbl)
    return "\n".join(out)


def render(r: SettlementResult, fmt: str = "markdown") -> str:
    if fmt == "markdown":
        return render_markdown(r)
    if fmt == "text":
        return render_text(r)
    raise ValueError(f"未知渲染格式: {fmt}")

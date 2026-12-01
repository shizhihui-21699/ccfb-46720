"""JSON 输入/输出与 dict ↔ 模型转换（无第三方依赖）。"""

from __future__ import annotations

import json
from dataclasses import fields
from pathlib import Path
from typing import Any

from .models import (
    Batch,
    ContractTerms,
    QualityMeasurement,
    Report,
    SettlementResult,
    ValidationError,
)


def load_json(path: str | Path) -> Any:
    """读取 UTF-8 JSON 文件。"""
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def _known_kwargs(cls, data: dict[str, Any]) -> dict[str, Any]:
    names = {f.name for f in fields(cls)}  # type: ignore[arg-type]
    unknown = set(data) - names
    if unknown:
        # 不静默吞掉拼写错误的字段名，避免合同配置写错却不生效。
        raise ValidationError(
            f"{cls.__name__} 包含无法识别的字段: {', '.join(sorted(unknown))}"
        )
    return {k: v for k, v in data.items() if k in names}


def contract_from_dict(data: dict[str, Any]) -> ContractTerms:
    if not isinstance(data, dict):
        raise ValidationError("合同条款必须是 JSON 对象")
    return ContractTerms(**_known_kwargs(ContractTerms, data))


def measurement_from_dict(data: dict[str, Any] | None) -> QualityMeasurement:
    if data is None:
        return QualityMeasurement()
    if not isinstance(data, dict):
        raise ValidationError("化验 measurement 必须是 JSON 对象")
    return QualityMeasurement(**_known_kwargs(QualityMeasurement, data))


def report_from_dict(data: dict[str, Any]) -> Report:
    if not isinstance(data, dict):
        raise ValidationError("化验报告必须是 JSON 对象")
    data = dict(data)
    measurement = measurement_from_dict(data.pop("measurement", None))
    kwargs = _known_kwargs(Report, data)
    return Report(measurement=measurement, **kwargs)


def batch_from_dict(
    data: dict[str, Any], contract: ContractTerms | None = None
) -> Batch:
    """从 dict 构造批次。

    合同条款来源优先级：显式传入的 ``contract`` > 批次 JSON 内嵌的 ``contract``。
    这样 CLI 可用 ``--contract`` 指定统一合同文件，API 也可分别传合同与批次。
    """
    if not isinstance(data, dict):
        raise ValidationError("批次数据必须是 JSON 对象")

    if contract is None:
        contract_data = data.get("contract")
        if contract_data is None:
            raise ValidationError(
                "批次缺少合同条款：请在批次 JSON 中内嵌 contract，或通过参数/--contract 提供"
            )
        contract = contract_from_dict(contract_data)

    for key in ("batch_no", "lab_report", "supplier_report"):
        if key not in data:
            raise ValidationError(f"批次缺少必填字段: {key}")

    return Batch(
        batch_no=str(data["batch_no"]),
        contract=contract,
        lab_report=report_from_dict(data["lab_report"]),
        supplier_report=report_from_dict(data["supplier_report"]),
        retest_report=(
            report_from_dict(data["retest_report"])
            if data.get("retest_report")
            else None
        ),
        gross_tons=data.get("gross_tons"),
        tare_tons=data.get("tare_tons"),
        net_received_tons=data.get("net_received_tons"),
        supplier_name=data.get("supplier_name"),
        coal_type=data.get("coal_type"),
        weighbridge_no=data.get("weighbridge_no"),
        arrived_at=data.get("arrived_at"),
    )


def result_to_dict(result: SettlementResult) -> dict[str, Any]:
    return result.to_dict()


def dumps_result(result: SettlementResult) -> str:
    """结算结果序列化为中文可读 JSON（不转义非 ASCII）。"""
    return json.dumps(
        result_to_dict(result), ensure_ascii=False, indent=2, sort_keys=False
    )


def dump_result_json(result: SettlementResult, path: str | Path) -> None:
    Path(path).write_text(dumps_result(result), encoding="utf-8")

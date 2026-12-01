"""火电厂入厂煤结算服务（纯标准库实现）。

模块划分：
- ``standards``   国标基值折算公式与允许误差口径
- ``models``      合同/批次/报告/结果数据模型
- ``dispute``     双方结果比对裁定（允许差内平均、超差复检为准）
- ``pricing``     水分扣吨、热值浮动计价、硫分扣价
- ``service``     结算编排 ``SettlementService``
- ``render``      结算单 Markdown/文本渲染
- ``serialization`` JSON 读写与模型转换
- ``cli``         命令行入口（settle / demo / serve）
- ``server``      可选的 stdlib HTTP 服务（POST /settle）
"""

from .models import (
    Adjudication,
    Batch,
    ContractTerms,
    Decision,
    QualityMeasurement,
    Report,
    SettlementResult,
    SettlementStatus,
    ValidationError,
    CoalSettlementError,
)
from .service import SettlementService, settle_batch
from .render import render_markdown, render_text, render
from .serialization import (
    batch_from_dict,
    contract_from_dict,
    dumps_result,
    load_json,
    result_to_dict,
)

__version__ = "0.1.0"

__all__ = [
    "SettlementService",
    "settle_batch",
    "Batch",
    "ContractTerms",
    "QualityMeasurement",
    "Report",
    "Adjudication",
    "SettlementResult",
    "SettlementStatus",
    "Decision",
    "ValidationError",
    "CoalSettlementError",
    "render_markdown",
    "render_text",
    "render",
    "batch_from_dict",
    "contract_from_dict",
    "dumps_result",
    "load_json",
    "result_to_dict",
    "__version__",
]

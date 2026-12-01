"""命令行入口：

用法示例::

    # 用合同文件 + 批次文件出结算单（Markdown）
    python3 -m coal_settlement.cli settle \
        --contract examples/contract_default.json \
        --batch examples/batch_01_agree.json \
        --format markdown

    # 输出 JSON 给上游系统
    python3 -m coal_settlement.cli settle -c contract.json -b batch.json -f json -o result.json

    # 跑内置四个演示场景（平均 / 扣水扣硫 / 超差待复检 / 复检为准）
    python3 -m coal_settlement.cli demo

    # 启动 HTTP 结算服务
    python3 -m coal_settlement.cli serve --host 0.0.0.0 --port 8000
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from .models import CoalSettlementError
from .render import render
from .serialization import (
    batch_from_dict,
    contract_from_dict,
    dumps_result,
    load_json,
)
from .service import SettlementService

EXAMPLES_DIR = Path(__file__).resolve().parent.parent / "examples"

DEMO_SCENARIOS = [
    ("batch_01_agree.json", "场景一：双方结果在允许差内 → 取平均，无扣款"),
    ("batch_02_penalties.json", "场景二：水分超标扣吨 + 硫分超标扣价"),
    ("batch_03_dispute.json", "场景三：热值超差且无复检 → 暂停结算，待留存样复检"),
    ("batch_04_retest.json", "场景四：热值超差，留存样复检 → 以复检为准结算"),
]


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="coal_settlement",
        description="火电厂入厂煤结算服务：热值浮动计价、全水扣吨、硫分扣价、争议复检裁定",
    )
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_settle = sub.add_parser("settle", help="计算单个批次的结算结果")
    p_settle.add_argument("-c", "--contract", help="合同条款 JSON 路径（批次内嵌 contract 时可省略）")
    p_settle.add_argument("-b", "--batch", required=True, help="批次数据 JSON 路径")
    p_settle.add_argument(
        "-f", "--format", choices=["markdown", "text", "json"], default="markdown",
        help="输出格式（默认 markdown）",
    )
    p_settle.add_argument("-o", "--output", help="输出文件路径（默认打印到标准输出）")

    p_demo = sub.add_parser("demo", help="运行 examples/ 下的四个演示场景")
    p_demo.add_argument(
        "--format", choices=["text", "markdown"], default="text",
        help="演示输出格式（默认 text 终端排版）",
    )

    p_serve = sub.add_parser("serve", help="启动 HTTP 结算服务（POST /settle）")
    p_serve.add_argument("--host", default="127.0.0.1")
    p_serve.add_argument("--port", type=int, default=8000)

    return parser


def _load_batch(contract_path: str | None, batch_path: str):
    contract = None
    if contract_path:
        contract = contract_from_dict(load_json(contract_path))
    return batch_from_dict(load_json(batch_path), contract=contract)


def cmd_settle(args: argparse.Namespace) -> int:
    batch = _load_batch(args.contract, args.batch)
    result = SettlementService().settle(batch)

    if args.format == "json":
        output = dumps_result(result)
    else:
        output = render(result, fmt=args.format)

    if args.output:
        Path(args.output).write_text(output, encoding="utf-8")
        print(f"结算结果已写入 {args.output}（状态: {result.status}）", file=sys.stderr)
    else:
        print(output)
    return 0


def cmd_demo(args: argparse.Namespace) -> int:
    contract = contract_from_dict(load_json(EXAMPLES_DIR / "contract_default.json"))
    service = SettlementService()
    for idx, (filename, title) in enumerate(DEMO_SCENARIOS, start=1):
        batch = batch_from_dict(load_json(EXAMPLES_DIR / filename), contract=contract)
        result = service.settle(batch)
        print("\n")
        print("█" * 80)
        print(f"  {title}")
        print("█" * 80)
        print(render(result, fmt=args.format))
    return 0


def cmd_serve(args: argparse.Namespace) -> int:
    from .server import serve

    serve(host=args.host, port=args.port)
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        if args.cmd == "settle":
            return cmd_settle(args)
        if args.cmd == "demo":
            return cmd_demo(args)
        if args.cmd == "serve":
            return cmd_serve(args)
        parser.error(f"未知子命令: {args.cmd}")
        return 2
    except CoalSettlementError as exc:
        print(f"[结算错误] {exc}", file=sys.stderr)
        return 1
    except FileNotFoundError as exc:
        print(f"[文件错误] 找不到文件: {exc.filename}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())

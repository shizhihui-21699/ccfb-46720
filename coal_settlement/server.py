"""可选的 HTTP 结算服务（仅用 Python 标准库）。

启动::

    python3 -m coal_settlement.cli serve --host 127.0.0.1 --port 8000

接口：
- ``GET /health``  健康检查
- ``POST /settle`` 结算一批煤。请求体支持两种形态：

  形态 A（合同与批次分离，推荐）::

      {"contract": { ...合同条款... }, "batch": { ...批次... }}

  形态 B（批次内嵌合同）::

      { ...批次字段..., "contract": { ...合同条款... } }

  响应为 ``SettlementResult`` 的 JSON；输入不合法返回 400
  ``{"error": "..."}``。
"""

from __future__ import annotations

import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

from .models import CoalSettlementError
from .serialization import batch_from_dict, contract_from_dict, result_to_dict
from .service import SettlementService


def build_handler(service: SettlementService | None = None):
    service = service or SettlementService()

    class SettlementHandler(BaseHTTPRequestHandler):
        server_version = "CoalSettlement/0.1"

        def _send_json(self, status: int, payload: dict[str, Any]) -> None:
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self) -> None:  # noqa: N802 (stdlib 命名)
            path = self.path.split("?", 1)[0]
            if path == "/health":
                self._send_json(200, {"status": "ok", "service": "coal-inbound-settlement"})
                return
            if path == "/":
                self._send_json(
                    200,
                    {
                        "service": "coal-inbound-settlement",
                        "endpoints": {
                            "GET /health": "健康检查",
                            "POST /settle": "提交 {contract, batch} 或内嵌 contract 的批次 JSON",
                        },
                    },
                )
                return
            self._send_json(404, {"error": f"未知路径: {path}"})

        def do_POST(self) -> None:  # noqa: N802
            path = self.path.split("?", 1)[0]
            if path != "/settle":
                self._send_json(404, {"error": f"未知路径: {path}"})
                return

            try:
                length = int(self.headers.get("Content-Length", "0") or "0")
            except ValueError:
                self._send_json(400, {"error": "Content-Length 非法"})
                return
            raw = self.rfile.read(length) if length > 0 else b"{}"
            try:
                data = json.loads(raw.decode("utf-8")) if raw else {}
            except (json.JSONDecodeError, UnicodeDecodeError) as exc:
                self._send_json(400, {"error": f"请求体不是合法 JSON: {exc}"})
                return
            if not isinstance(data, dict):
                self._send_json(400, {"error": "请求体必须是 JSON 对象"})
                return

            try:
                if isinstance(data.get("batch"), dict):
                    contract = (
                        contract_from_dict(data["contract"])
                        if isinstance(data.get("contract"), dict)
                        else None
                    )
                    batch = batch_from_dict(data["batch"], contract=contract)
                elif isinstance(data.get("contract"), dict) and "lab_report" in data:
                    batch = batch_from_dict(
                        data, contract=contract_from_dict(data["contract"])
                    )
                else:
                    batch = batch_from_dict(data)

                result = service.settle(batch)
                self._send_json(200, result_to_dict(result))
            except CoalSettlementError as exc:
                self._send_json(400, {"error": str(exc)})
            except Exception as exc:  # 服务端兜底，不把堆栈抛给客户端
                self._send_json(500, {"error": f"结算服务内部错误: {exc}"})

        def log_message(self, fmt: str, *args: Any) -> None:  # 静默访问日志
            return

    return SettlementHandler


def create_server(host: str = "127.0.0.1", port: int = 8000,
                  service: SettlementService | None = None) -> ThreadingHTTPServer:
    return ThreadingHTTPServer((host, port), build_handler(service))


def serve(host: str = "127.0.0.1", port: int = 8000) -> None:
    httpd = create_server(host, port)
    print(f"入厂煤结算服务已启动: http://{host}:{port}")
    print("  GET  /health   健康检查")
    print("  POST /settle   提交结算（body: {\"contract\": {...}, \"batch\": {...}}）")
    print("Ctrl+C 停止")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\n服务已停止")
    finally:
        httpd.server_close()

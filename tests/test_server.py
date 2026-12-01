"""HTTP 结算服务冒烟测试（标准库 + 随机端口，不起外部依赖）。"""

import json
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path

from coal_settlement.server import create_server
from coal_settlement.serialization import load_json

EXAMPLES = Path(__file__).resolve().parent.parent / "examples"


class TestHttpServer(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.httpd = create_server("127.0.0.1", 0)
        cls.port = cls.httpd.server_address[1]
        cls.thread = threading.Thread(target=cls.httpd.serve_forever, daemon=True)
        cls.thread.start()
        cls.base = f"http://127.0.0.1:{cls.port}"

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()
        cls.thread.join(timeout=2)

    def _post(self, payload: dict):
        req = urllib.request.Request(
            f"{self.base}/settle",
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=10) as resp:
                return resp.status, json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            try:
                body = json.loads(e.read().decode("utf-8"))
            finally:
                e.close()
            return e.code, body

    def test_health(self):
        with urllib.request.urlopen(f"{self.base}/health", timeout=10) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        self.assertEqual(resp.status, 200)
        self.assertEqual(data["status"], "ok")

    def test_settle_contract_and_batch_separated(self):
        contract = load_json(EXAMPLES / "contract_default.json")
        batch = load_json(EXAMPLES / "batch_01_agree.json")
        status, body = self._post({"contract": contract, "batch": batch})
        self.assertEqual(status, 200, body)
        self.assertEqual(body["status"], "SETTLED")
        self.assertAlmostEqual(
            body["totals"]["payable_amount_yuan"], 202768.84, delta=0.05
        )
        self.assertEqual(len(body["adjudications"]), 3)

    def test_settle_embedded_contract(self):
        batch = load_json(EXAMPLES / "batch_04_retest.json")
        batch["contract"] = load_json(EXAMPLES / "contract_default.json")
        status, body = self._post(batch)
        self.assertEqual(status, 200, body)
        self.assertEqual(body["status"], "SETTLED")
        q = next(a for a in body["adjudications"] if a["parameter"] == "qnet_ar_kjkg")
        self.assertEqual(q["decision"], "retest_governs")

    def test_bad_payload_returns_400(self):
        status, body = self._post({"batch_no": "X"})  # 缺报告/合同
        self.assertEqual(status, 400)
        self.assertIn("error", body)

    def test_unknown_path_404(self):
        try:
            with urllib.request.urlopen(f"{self.base}/nope", timeout=10):
                self.fail("应当 404")
        except urllib.error.HTTPError as e:
            e.close()
            self.assertEqual(e.code, 404)


if __name__ == "__main__":
    unittest.main()

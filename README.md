# 入厂煤结算服务（Coal Inbound Settlement）

火电厂燃料部入厂煤结算的 Python 服务：每批煤按化验的**收到基低位发热量**对照合同
**基准热值**浮动计价；**全水超标扣减吨数**；**硫分超标另行扣价**；化验室与供方
结果不一致时按国标允许误差裁定——误差内取平均，超差则以**共同留存样复检结果**为准。
热值统一用裁定后的实测全水从**空干基折回收到基**再参与计价。

- 纯 Python 标准库实现，**零第三方依赖**，Python ≥ 3.10
- 三种使用方式：命令行出结算单（Markdown/文本/JSON）、Python API、HTTP 服务（`POST /settle`）
- 53 个单元/端到端测试全部通过（`python3 -m unittest discover -s tests -t .`）

---

## 1. 结算业务流水线

```
磅房过磅(毛重/皮重/净重)
        │
        ▼
双方化验报告（厂化验室 + 供方），原始指标多为空干基：
   Mad、Mt(全水)、Qnet,ad(或 Qgr,ad+Had)、St,ad
        │
        ▼
① 全水分 Mt 裁定：|厂−供| ≤ 允许差 → 平均；超差 → 留存样复检，复检为准
        │  （得到结算全水 Mt*）
        ▼
② 基值折算（统一用 Mt*）：
   Qnet,ar = (Qnet,ad + 23·Mad)·(100−Mt*)/(100−Mad) − 23·Mt*
   St,ar   = St,ad · (100−Mt*)/(100−Mad)
        │
        ▼
③ 热值裁定（kJ/kg 口径）：允许差 300 kJ/kg（GB/T 213 再现性临界差，≈72 kcal/kg）
④ 硫分裁定（% 口径）：按 GB/T 214 档位 0.10/0.20/0.30 个百分点
   （③④同样：误差内平均；超差且有复检 → 复检为准；无复检 → 批次挂起 NEEDS_RETEST）
        │
        ▼
⑤ 重量结算：全水超合同上限部分扣吨 → 结算重量
⑥ 热值计价：结算 Qnet,ar 对照基准 Q0 浮动（默认按比例，可按每 100 大卡价差）
⑦ 硫分扣价：St,ar 超上限按每 0.1 个百分点线性扣价
⑧ 汇总：热值货款 − 硫分扣款 = 应付金额；触发拒收线 → REJECTED（出参考测算）
        │
        ▼
结算单（含每项裁定依据、折算轨迹、计算公式、金额汇总）
```

裁定按**指标独立**进行：例如只有热值超差，则仅热值采用复检值，全水/硫分仍按
“误差内取平均”处理。复检报告只需提供被争议指标即可，缺项时该指标仍会挂起。

---

## 2. 合同未写死的口径——按行业惯例补齐（均可配置覆盖）

所有默认值集中在 `coal_settlement/models.py` 的 `ContractTerms`，示例见
`examples/contract_default.json`。合同有明确约定时，在 JSON 中覆盖即可。

| 口径项 | 行业惯例默认值 | 说明与依据 |
|---|---|---|
| 基准热值 `benchmark_q_kcal` | 5000 kcal/kg | 动力煤合同最常见的基准（约 20.9 MJ/kg）；按合同改 |
| 基准单价 `benchmark_price_yuan_per_ton` | **无默认，合同必写** | 基准热值对应的到厂单价（元/吨），服务校验 >0 |
| 热值浮动方式 | `proportional` 按热值比例 | 单价 = 基准单价 × 结算热值/基准热值，“以质论价”最通用；也支持 `per_100kcal` 每 100 大卡加减固定金额（常见 10~15 元/t，与基准价/基准热值成比例，如 680 元@5000 对应 13.6 元/100 大卡） |
| 计价封顶/保底 | 不设 | `heat_price_cap_kcal` / `heat_price_floor_kcal` 可设，如超 5500 按 5500 计 |
| 热值拒收线 `heat_reject_below_kcal` | 4000 kcal/kg | 低于此值标记 `REJECTED`（常见合同为基准−1000 大卡左右）；置 `null` 关闭 |
| 全水上限 `moisture_limit_pct` | 12.0% | 合同常见 12%，也多见 10%/14%/15%，按合同改 |
| 全水扣吨方式 `moisture_deduction_mode` | `excess_water` 只扣超标水 | 扣减吨数 = 净重 × max(0, Mt实−Mt上限)/100，即“超标的部分扣减吨数”；另提供 `dry_equivalent` 折干当量：结算量 = 净重×(100−Mt实)/(100−Mt上限) |
| 硫分上限 `sulfur_limit_pct` | 0.80% | 低硫动力煤常见 0.8%，普通煤多见 1.0% |
| 硫分扣款标准 | 8.0 元/(t·0.1 个百分点) | 行业常见 5~10 元；线性按超标百分点计（不足一档按比例），与脱硫成本/市场惯例挂钩 |
| 硫分拒收线 `sulfur_reject_above_pct` | 1.50% | 高于此值标记 `REJECTED`（常见 1.5%~2.0%，兼顾环保排放）；置 `null` 关闭 |
| 硫分扣款重量基准 | `settled` 扣水后结算吨 | 也可选 `received` 过磅净重 |
| 热值允许误差 `heat_tolerance_kjkg` | 300 kJ/kg（≈72 kcal/kg） | 取 GB/T 213 发热量**再现性临界差 R=300 J/g**（不同实验室比对口径）；合同常放宽到 400~500 |
| 全水允许误差 `moisture_tolerance_pct` | 自动按 GB/T 211 档位 | Mt<10% 取 0.5pp，≥10% 取 0.6pp（再现性临界差）；可固定覆盖 |
| 硫分允许误差 `sulfur_tolerance_pct` | 自动按 GB/T 214 档位 | St<1% 取 0.10pp，1~4% 取 0.20pp，>4% 取 0.30pp；可固定覆盖 |
| kcal↔kJ 系数 | 4.1816 | 煤检/煤贸惯例（量热体系）；若合同约定 4.1868（国际蒸汽表卡），改 `kcal_to_kj` |
| 舍入 | 吨 3 位小数、金额 2 位 | 结算单价保留 2 位，金额按“显示单价×显示重量”口径汇总，保证结算单可对账 |

> 说明：本服务只实现题目要求的三条扣款主线（热值浮动、全水扣吨、硫分扣价）与
> 争议复检闭环。灰分扣款、挥发分调整、途损/磅差、含税/不含税换算、运费包干等
> 可在 `ContractTerms` / `pricing.py` 上按同一模式扩展（数据模型已预留 `ash_ad_pct`）。

---

## 3. 关键公式

**空干基 → 收到基低位发热量**（GB/T 213 / GB/T 483 基换算，百分数按数值代入）：

```
Qnet,ar = (Qnet,ad + 23·Mad) · (100 − Mt) / (100 − Mad) − 23·Mt   [kJ/kg]
```

若只有空干基高位热值与氢含量：`Qnet,ad = Qgr,ad − 206·Had − 23·Mad`。
当 `Mt = Mad` 时公式退化为原值（测试中作为自检）。

**组成指标基换算**（全硫同理）：

```
St,ar = St,ad · (100 − Mt) / (100 − Mad)
```

**全水扣吨（默认口径）**：

```
扣减吨数   = 过磅净重 × max(0, Mt结算 − Mt上限) / 100
结算重量   = 过磅净重 − 扣减吨数
```

**热值浮动（默认比例法）**：

```
结算单价 = 基准单价 × 计价Qnet,ar(kcal/kg) / 基准Q0(kcal/kg)
热值(kcal/kg) = Qnet,ar(kJ/kg) / 4.1816
```

**硫分扣价**：

```
扣价(元/t) = max(0, St,ar结算 − St上限) / 0.1 × 扣款标准(元/0.1pp)
硫分扣款   = 扣价 × 计费重量(结算吨或净重)
应付金额   = 结算重量 × 结算单价 − 硫分扣款
```

---

## 4. 快速开始

```bash
# 无需安装任何依赖，仓库根目录直接运行

# 跑四个内置场景（终端排版）
python3 -m coal_settlement.cli demo

# 单个批次出 Markdown 结算单
python3 -m coal_settlement.cli settle \
  -c examples/contract_default.json \
  -b examples/batch_01_agree.json -f markdown

# 输出 JSON 给上游系统（-o 写文件）
python3 -m coal_settlement.cli settle \
  -c examples/contract_default.json \
  -b examples/batch_02_penalties.json -f json -o result.json

# 运行全部测试
python3 -m unittest discover -s tests -t . -v
# 或 make test
```

四个示例场景：

| 文件 | 业务情形 | 结果 |
|---|---|---|
| `batch_01_agree.json` | 双方差值均在允许差内 | 全指标取平均；Q≈4936.9 kcal；单价 671.42；应付 **202,768.84 元** |
| `batch_02_penalties.json` | Mt 13.75% 超 12% 上限、St 0.93% 超 0.8% | 扣水 **5.897 t**（结算 331.103 t）；硫扣 10.40 元/t（3,443.47 元）；应付 **205,614.96 元** |
| `batch_03_dispute.json` | 热值差 790 kJ/kg > 300，无复检 | 状态 `NEEDS_RETEST`，不出金额，列明待复检指标 |
| `batch_04_retest.json` | 同批 + 留存样复检报告 | 热值以复检 20,274.5 kJ/kg（4,848.5 kcal）为准；单价 659.40；应付 **197,820.00 元** |

已生成的结算单样例：`examples/sample_statement_batch_01.md`。

---

## 5. 输入数据格式

合同文件（所有字段可选，缺省取行业惯例默认；`contract_no` 与基准单价必填语义）：

```json
{
  "contract_no": "HM-RL-2026-001",
  "benchmark_q_kcal": 5000.0,
  "benchmark_price_yuan_per_ton": 680.0,
  "heat_pricing_mode": "proportional",
  "heat_reject_below_kcal": 4000.0,
  "moisture_limit_pct": 12.0,
  "moisture_deduction_mode": "excess_water",
  "sulfur_limit_pct": 0.80,
  "sulfur_penalty_yuan_per_0_1pct": 8.0,
  "sulfur_reject_above_pct": 1.50,
  "heat_tolerance_kjkg": 300.0,
  "moisture_tolerance_pct": null,
  "sulfur_tolerance_pct": null
}
```

批次文件（完整示例见 `examples/batch_01_agree.json`）：

```json
{
  "batch_no": "RM20261201-01",
  "supplier_name": "某某煤业",
  "weighbridge_no": "WB-07",
  "arrived_at": "2026-12-01 08:40",
  "gross_tons": 320.50,
  "tare_tons": 18.50,
  "lab_report": {
    "party": "plant_lab",
    "report_no": "LAB-...",
    "measurement": {
      "mad_pct": 1.20, "mt_pct": 11.00,
      "qnet_ad_kjkg": 23150.0,
      "st_ad_pct": 0.72, "ash_ad_pct": 18.60
    }
  },
  "supplier_report": { "...": "..." },
  "retest_report": { "...": "可选，留存样复检" }
}
```

字段约定：

- 百分数一律传数值（`12.5` 表示 12.5%）；热值单位 `kJ/kg`（与 J/g 数值相同）。
- 热值三选一：`qnet_ad_kjkg`+`mad_pct`（空干基低位，最常见）／`qgr_ad_kjkg`+`had_pct`+`mad_pct`（空干基高位+氢）／直接给 `qnet_ar_kjkg`。
- 硫分：`st_ad_pct`+`mad_pct` 或直接 `st_ar_pct`；全水 `mt_pct` 每份报告必填。
- 重量：给 `gross_tons`+`tare_tons`，或直接给 `net_received_tons`。
- 合同也可内嵌在批次 JSON 的 `contract` 字段中；CLI 的 `-c` 优先于内嵌合同。
- 未知字段会**直接报错**（防止合同配置拼写错误静默失效）。

---

## 6. Python API

```python
from coal_settlement import SettlementService, batch_from_dict, contract_from_dict, load_json, render_markdown

contract = contract_from_dict(load_json("examples/contract_default.json"))
batch = batch_from_dict(load_json("examples/batch_04_retest.json"), contract=contract)

result = SettlementService().settle(batch)

print(result.status)                       # SETTLED / NEEDS_RETEST / REJECTED
print(result.final_qnet_ar_kcal)           # 4848.5
print(result.totals.payable_amount_yuan)   # 197820.0

# 每项指标的裁定过程（含双方值、差值、允许差、裁定方式、采用值、规则文案）
for a in result.adjudications:
    print(a.parameter, a.decision, a.final_value)

# 出结算单 / 给上游系统
md = render_markdown(result)
payload = result.to_dict()                 # 全部数据，JSON 可序列化
```

`SettlementService` 无状态，可在长驻进程中共享单例。

---

## 7. HTTP 服务（可接化验系统 / 燃料 MES）

```bash
python3 -m coal_settlement.cli serve --host 127.0.0.1 --port 8000
```

```bash
# 健康检查
curl -s http://127.0.0.1:8000/health

# 结算（合同与批次分离）
curl -s -X POST http://127.0.0.1:8000/settle \
  -H 'Content-Type: application/json' \
  --data-binary @- <<'JSON'
{
  "contract": { "contract_no": "C1", "benchmark_q_kcal": 5000,
                "benchmark_price_yuan_per_ton": 680 },
  "batch": {
    "batch_no": "B1", "gross_tons": 320.5, "tare_tons": 18.5,
    "lab_report": {"party": "plant_lab", "measurement":
      {"mad_pct": 1.2, "mt_pct": 11.0, "qnet_ad_kjkg": 23150, "st_ad_pct": 0.72}},
    "supplier_report": {"party": "supplier", "measurement":
      {"mad_pct": 1.3, "mt_pct": 11.4, "qnet_ad_kjkg": 23280, "st_ad_pct": 0.75}}
  }
}
JSON
```

- 成功返回 200 + `SettlementResult` JSON；业务输入错误返回 400 `{"error": "..."}`。
- 批次也支持内嵌 `contract` 的形态。
- 生产部署可前置 nginx/gunicorn 风格进程管理，或把 `coal_settlement.server.create_server`
  嵌入现有 Web 框架（核心 `SettlementService.settle` 与传输无关）。

**复检闭环建议**：化验系统先把厂/供两份报告送入服务 → 若返回 `NEEDS_RETEST`，
燃料部门调取三方共同封存的留存样送复检 → 复检报告以 `retest_report` 字段再次提交
（同一 `batch_no`）→ 服务输出 `SETTLED` 结算单，结算单中保留全部裁定轨迹与复检报告号。

---

## 8. 目录结构

```
workspace/
├── coal_settlement/
│   ├── __init__.py          # 公共 API 导出
│   ├── standards.py         # 基值折算公式 + GB/T 211/213/214 允许差口径
│   ├── models.py             # ContractTerms/Batch/Report/Result 等数据模型
│   ├── dispute.py            # 允许差内平均 / 超差复检为准 裁定引擎
│   ├── pricing.py            # 扣吨、热值浮动、硫分扣价纯计算
│   ├── service.py            # SettlementService 编排与校验
│   ├── render.py             # Markdown / 等宽文本结算单
│   ├── serialization.py      # JSON 读写、dict↔模型、未知字段校验
│   ├── cli.py                # settle / demo / serve 命令行
│   └── server.py            # 标准库 HTTP 服务
├── examples/                 # 合同模板 + 4 个场景批次 + 样例结算单
├── tests/                    # 53 个 unittest（公式/裁定/计价/服务/CLI/HTTP）
├── pyproject.toml
├── Makefile
└── README.md
```

## 9. 设计与扩展说明

- **口径透明可审计**：结算单逐指标列出双方值、差值、允许差、裁定方式、采用值，
  并给出每个折算/计价/扣款的完整代入式，便于燃料部、财务部、供方对账与仲裁。
- **默认值即行业惯例，不是合同 substitute**：上线前应由燃料/法务把
  `examples/contract_default.json` 中的数字替换为本厂实际合同条款；允许误差若合同
  另有约定（如热值 ±0.5 MJ/kg），以合同值覆盖国标默认。
- **单位统一**：内部 kJ/kg 与 % 数值；kcal 仅在合同边界转换，系数可配置。
- **金额口径**：当前按“结算重量 × 含税（合同单价口径）单价 − 硫分扣款”直接汇总，
  未做税率分离；如合同为不含税价或需扣税，可在 `Totals` 后加税务层。
- **可扩展扣款**：灰分/挥发分/考核奖扣、阶梯硫扣款、热值分段计价等，
  在 `pricing.py` 增加纯函数并在 `service.py` 编排即可，测试模式可直接复制。

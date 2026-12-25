# 补货决策参数说明

> 适用范围：供应链上下文（`supply_chain`）的补货决策（阶段 1）。
> 前端「演示 SKU 决策结果」页展示的所有指标口径，统一在此说明，保证可复算、可对账。

补货决策是**确定性计算内核**，不调模型、可复算。核心公式：

```
目标库存  = 日销 × (交期 + 安全天数)
净缺口    = max(0, 目标 − 现存 − FBA − 在途)
建议补货量 = 净缺口为 0 时 → 0；否则 ceil(max(净缺口, MOQ) ÷ 箱规) × 箱规
货值      = 建议补货量 × 成本
目标到仓日 = 观察日(as_of) + 交期(lead_time_days)
```

指标分两组：**决策计算链**（怎么算出要补多少）与 **库存事实**（当前手里有什么）。

---

## 一、决策计算链

| 参数 | 字段名 | 含义 |
|---|---|---|
| 日均销量 | `daily_avg` | 过去 30 天窗口内、扣除取消订单后，平均每天卖出的件数。是整个计算的「日销」输入。 |
| 目标到仓日 | `target_arrival_date` | 若在观察日下单，加上交期后货物预计到仓的日期 = 观察日 + 交期。 |
| 目标库存 | `target_qty` | 到仓日当天希望仓库里有的总库存 = 日销 × (交期 + 安全天数)。含义：覆盖「下单→到货」期间的销量 + 安全缓冲。 |
| 有效在途 | `effective_in_transit` | 已下单、且会在目标到仓日前到货的在途数量（已确认、去重、ETA（Estimated Time of Arrival） ≤ 目标到仓日才计入）。 |
| 净缺口 | `net_gap` | 还差多少件 = max(0, 目标 − 现存 − FBA − 在途)。为 0 表示可售库存已足够。 |
| 建议补货量 | `suggested_qty` | 实际建议下单数。净缺口按 MOQ 下限、箱规步长向上取整；净缺口为 0 时不补货（返回 0）。 |
| 货值 | `cargo_value` | 建议补货量的总成本 = 建议补货量 × 单价。 |
| 状态 | `status` | `ok` = 计算正常；`stop` = 触发停止条件（缺销量 / 负库存 / 箱规非法 / 预算冲突 / 幂等冲突）。 |
| 审批路由 | `approval_route` | 按货值分级：`auto`（自动）/ `approval`（单人审批）/ `multi_approval`（多人会签）。 |

## 二、库存事实（净缺口用到的「手里有什么」）

| 参数 | 字段名 | 含义 |
|---|---|---|
| 现存 | `on_hand` | 本地仓库**可售**库存（取 `available`，缺省回退 `quantity`）。 |
| FBA 可售 | `fba` | 已发到亚马逊 FBA 仓、**可售**的库存（同上取 `available`）。 |
| 预留 | `reserved` | 账面在库但被占用/不能卖的库存 = 账面 `quantity` − 可售 `available`（本地 + FBA 两个 scope 求和）。 |
| 不可用 | `unavailable` | 不良品/报废等不可售 = `defective` + `unavailable_other`。 |

> 口径要点：净缺口只扣「可售」的 `on_hand + fba`，**不扣** `reserved` 与 `unavailable`。
> 这两列是「账面有多少、但实际不能卖」的参照，不影响缺多少的结论。

---

## 三、计算勾稽示例（TEE-RD-S @ 2026-03-31）

```
日均销量      4 件/天
目标库存      = 4 × (20 + 14)           = 136 件
目标到仓日    = 2026-03-31 + 20 天      = 2026-04-20
净缺口        = 136 − (15 + 70 + 0)     = 51 件
建议补货量    = ceil(max(51, 24) ÷ 24) × 24 = 72 件   （3 箱 × 24）
货值          = 72 × 39                 = 2808 CNY
审批路由      = 2808 < 10000            → auto
```

对应库存事实：现存 15、FBA 可售 70、预留 90、不可用 114。

---

## 四、相关规则口径（来源）

| 项 | 来源 |
|---|---|
| 交期 `lead_time_days` | ERP `/products` 的 `procurement_lead_days` |
| 安全天数 `safety_days` | ERP `/replenishment` 的 `safety_days`（缺省回退 `ERP_SAFETY_DAYS`） |
| MOQ `moq` | ERP `/products` 的 `moq` |
| 箱规 `carton` | ERP `/products` 的 `default_carton_qty` |
| 单价 `unit_cost` | ERP `/products` 的 `cost`（CNY） |
| 预算 `budget` | 平台配置 `ERP_BUDGET_CNY`（默认 10000） |
| 观察日 `as_of` | 平台配置 `ERP_DEMO_AS_OF` |
| 演示 SKU | 平台配置 `ERP_DEMO_SKU` |

> 完整字段映射与限制见 `docs/ERP接口测试记录.xlsx` 与
> `src/ecom_agent/contexts/supply_chain/infrastructure/erp_repositories.py`。

###  








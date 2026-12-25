# 05 ERP 接口分析与字段映射

第一周 Day 2 · 离线核对完成，在线验证受阻。来源：[测试记录](ERP接口测试记录.xlsx) 的接口总览、参数说明、返回字段说明、实测样例。标题称 17 个，明细按序号 01～26 统计。历史 HTTP 200 不作为本次成功证据。

## 本次验证记录

对 03 的 `/api/v1/me` 发起未携带凭据的 GET，TLS 握手失败：`CERTIFICATE_VERIFY_FAILED: self-signed certificate`。未取得 HTTP 状态，未发送账号密码、未获取令牌、未读取业务数据。其余同主机接口未请求。没有关闭证书校验。

恢复条件：由 ERP 管理员提供证书有效的 HTTPS 域名，或通过可信渠道提供匹配服务地址的证书信任材料。仅为 ERP 客户端配置经确认的信任链，保持主机名校验。无需在文档中提供账号密码。

## 字段映射与缺口

| 数据对象 | 来源及字段 | 平台处理与验证条件 |
|---|---|---|
| 库存 | 04 `sku, wid, store_id, batch_no, quantity, available`；05 `defective, unavailable_other` | 按租户、店铺、仓、批次和 SKU 分组，区分 local 与 FBA。quantity 为账面数，available 为可售候选；差值不能直接认定为锁定。先核对残次品是否已扣，禁止二次扣减或把两张表相加 |
| 在途 | 06 `order_sn, item_list, in_transit_quantity, state`；14 `shipment_id, expected_arrival_date, received_qty`；15 `planned_arrival, item_list` | 验证单据关联与行级 SKU，按剩余未收数量和 ETA 抵扣。缺关联或到货日标待核，不把采购、调拨和发运重复累计 |
| 商品与供应商 | 07 `id, sku, moq, procurement_lead_days, default_carton_qty, cost`；08 `id, supplier_code`；09 `product_id, supplier_id, unit_price, currency, minimum_quantity, lead_days, enabled, valid_from, valid_to, version` | 产品和供方分别按 ID 关联，校验币种、有效期和启用状态后选择有效版本。报价与商品默认值冲突时展示来源，待采购确认 |
| 销量与补货 | 11 `order_sn, platform_order_sn, order_time, status_text, item_list`；12 `summary.headers, summary.rows`；10 `daily_sales, suggested_qty` | 验证行级数量与取消状态，按店铺时区聚合 7/30 天，30 天作为基准。12 按表头定位列，10 仅供对照，不能当作新增需求 |
| 财务 | 11 `currency, amount, refund_status`；14 `head_freight`；15 `purchase_currency, amount`；18～22 | 订单金额和退款状态不等于到账流水。补齐交易号、结算批次、币种、费用方向、汇率日、退款明细后方可外部对账 |
| 广告 | 23、24 | 待确认活动 ID、日期、币种、曝光、点击、花费、归因订单与销售额、窗口及 SKU 映射。仅有汇总数据时不推算单品效果 |
| 售后与库龄 | 25、26 | 待确认退货单与原单关联、原因、实收、退款及库龄区间、统计日。消息、政策、工单另接授权来源；不采集电话、地址等无关字段 |
| 辅助信息 | 13 看板、16 审批、17 审计 | 仅按授权对照汇总与审批状态。17 默认不采集，尤其不保存原始 payload；平台自建任务审计 |

## 恢复后的只读验证顺序

1. 01 检查服务版本和演示标志。02 仅允许认证 POST，03 核实租户与角色。认证失败立即停止，不记录令牌、认证体或原始响应。
2. 仅放行经批准的 GET 路径，先查 07、04、11、09，再按场景扩展。逐项使用登记参数和最小合法分页，抽查两页，比较主键和总数。对缺乏字段定义的端点只记录字段名、类型与空值情况。
3. 选一个授权店铺和已结束账期，核对订单行、退货、库存及在途，重复读取同一区间，检查去重后的数量和金额。接口缺字段与空结果分别标记。
4. 每项登记接口号、时间、脱敏筛选范围、HTTP 与业务状态、条数、字段差异、负责人和结论。无真实样本的接口不标通过。

## 接口逐项登记

路径相对 ERP 服务根目录。参数后的星号表示表中标为必填；短横线表示未登记或无参数。字段沿用工作簿名称，缺失不代表线上无此字段。认证及身份字段仅用于识别接口结构，不作为保存清单。

### 01 GET `api/health`

健康检查，返回服务状态与版本 (无)

- 参数： -
- 字段： status, service, version, schema_version, demo_mode

### 02 POST `api/auth-server/oauth/access-token`

本地认证获取 access-token (无(Body账号))

- 参数： appId*, appSecret*
- 字段： code, message, data.access_token, data.refresh_token, data.expires_in, data.token_type, data.role

### 03 GET `api/v1/me`

当前管理员信息与权限范围 (Bearer)

- 参数： -
- 字段： code, data.id, data.username, data.name, data.role, data.role_name, data.tenant_id, data.permissions

### 04 GET `api/v1/inventory`

查询库存（本地/FBA/海外仓） (Bearer)

- 参数： limit, offset, q, field, ids, status, date_from, date_to, batch_no, wid, warehouse_name, product_id, sku, fnsku, store_id, store_name, source_batch_no, order_sn, view, match, inventory_scope
- 字段： items, total, limit, offset, page, pages, items[].id, items[].tenant_id, items[].batch_no, items[].wid, items[].warehouse_name, items[].product_id, items[].sku, items[].fnsku, items[].store_id, items[].store_name, items[].quantity, items[].available, items[].source_batch_no, items[].order_sn, items[].created_at, items[].updated_at

### 05 GET `api/v1/stock/balances`

库存批次质量分类（可用/次品/不可用） (Bearer)

- 参数： limit, offset, warehouse_name
- 字段： items, total, limit, offset, items[].batch_no, items[].sku, items[].warehouse_name, items[].id, items[].quantity, items[].available, items[].defective, items[].unavailable_other

### 06 GET `api/v1/stock/transfers`

调拨在途与接收状态 (Bearer)

- 参数： limit, offset
- 字段： items, total, limit, offset, items[].destination_name, items[].state, items[].created_at, items[].received_at, items[].order_sn, items[].warehouse_name, items[].record_id, items[].destination_id, items[].quantity, items[].in_transit_quantity, items[].item_list

### 07 GET `api/v1/products`

产品主数据（成本/售价/MOQ/交期/箱规） (Bearer)

- 参数： limit, offset, q, field, ids, status, date_from, date_to, sku, name, model, category, product_type, identifier, unit, material, brand, tag, developer, owner, description, supplier_name, moq, procurement_lead_days, default_carton_qty, carton_length, carton_width, carton_height, carton_weight, hs_code, customs_name, customs_price, origin_country, qc_method, qc_standard, image_url, match
- 字段： items, total, limit, offset, page, pages, items[].id, items[].tenant_id, items[].sku, items[].name, items[].model, items[].category, items[].status, items[].price, items[].cost, items[].created_at, items[].updated_at, items[].product_type, items[].identifier, items[].unit, items[].material, items[].brand, items[].tag, items[].developer, items[].owner, items[].description, items[].supplier_name, items[].moq, items[].procurement_lead_days, items[].default_carton_qty, items[].carton_length, items[].carton_width, items[].carton_height, items[].carton_weight, items[].hs_code, items[].customs_name, items[].customs_price, items[].origin_country, items[].qc_method, items[].qc_standard, items[].image_url, items[].official_attributes

### 08 GET `api/v1/suppliers`

供应商主数据 (Bearer)

- 参数： limit, offset, q, field, ids, status, date_from, date_to, supplier_code, name, level, contact, phone, purchase_user, status_text, match
- 字段： items, total, limit, offset, page, pages, items[].id, items[].tenant_id, items[].supplier_code, items[].name, items[].level, items[].contact, items[].phone, items[].purchase_user, items[].status_text, items[].created_at, items[].updated_at

### 09 GET `api/v1/supplier-quotes`

供应商报价及版本历史 (Bearer)

- 参数： quote_no, supplier_code, sku, history, limit, offset
- 字段： items, total, limit, offset, items[].id, items[].quote_no, items[].supplier_id, items[].product_id, items[].supplier_code, items[].supplier_name, items[].sku, items[].product_name, items[].currency, items[].unit_price, items[].minimum_quantity, items[].lead_days, items[].valid_from, items[].valid_to, items[].enabled, items[].version, items[].actor, items[].created_at, items[].status, items[].minimum_amount

### 10 GET `api/v1/replenishment`

补货建议（含日均/在途/建议量） (Bearer)

- 参数： limit, offset, q, field, ids, status, date_from, date_to, recommendation_no, sku, fnsku, store_name, urgency, daily_sales, local_available, fba_available, inbound, overseas_available, overseas_inbound, pending_inspection, local_inbound, fba_inbound, lead_days, safety_days, moq, suggested_qty, suggested_purchase_date, stockout_date, purchase_frequency, replenishment_mode, status_text, generated_at, match
- 字段： items, total, limit, offset, page, pages, items[].id, items[].tenant_id, items[].recommendation_no, items[].sku, items[].fnsku, items[].store_name, items[].urgency, items[].daily_sales, items[].local_available, items[].fba_available, items[].inbound, items[].lead_days, items[].safety_days, items[].moq, items[].suggested_qty, items[].status_text, items[].generated_at, items[].created_at, items[].updated_at, items[].overseas_available, items[].overseas_inbound, items[].pending_inspection, items[].local_inbound, items[].fba_inbound, items[].suggested_purchase_date, items[].stockout_date, items[].purchase_frequency, items[].replenishment_mode

### 11 GET `api/v1/sales-orders`

销售订单（含明细item_list） (Bearer)

- 参数： limit, offset, q, field, ids, status, date_from, date_to, order_sn, platform_order_sn, platform, store_name, site, country, buyer, phone, shipping_address, status_text, fulfillment_status, payment_status, order_time, currency, shipping_warehouse, delivery_method, tracking_no, carrier, refund_status, remark, view, match
- 字段： items, total, limit, offset, page, pages, items[].id, items[].tenant_id, items[].order_sn, items[].platform, items[].store_name, items[].buyer, items[].status_text, items[].order_time, items[].currency, items[].amount, items[].item_list, items[].created_at, items[].updated_at, items[].platform_order_sn, items[].site, items[].country, items[].phone, items[].shipping_address, items[].fulfillment_status, items[].payment_status, items[].shipping_warehouse, items[].delivery_method, items[].tracking_no, items[].carrier, items[].refund_status, items[].remark, items[].economics

### 12 GET `api/v1/sales-report`

服务端销售与贡献利润汇总 (Bearer)

- 参数： kind, granularity, store_name, site, sku, date_from, date_to
- 字段： source_count, metrics, summary.headers, summary.rows

### 13 GET `api/v1/dashboard`

仪表盘（净销售/趋势/告警） (Bearer)

- 参数： -
- 字段： cards, trend, alerts, generated_at

### 14 GET `api/v1/shipments`

货件（含预计到达/已收） (Bearer)

- 参数： limit, offset, q, field, ids, status, date_from, date_to, shipment_id, shipment_type, shipment_name, warehouse_name, destination, country, site, carrier, amazon_status, status_text, tracking_no, logistics_channel, box_count, total_weight, total_volume, head_freight, expected_ship_date, expected_arrival_date, received_qty, created_at, match
- 字段： items, total, limit, offset, page, pages, items[].id, items[].tenant_id, items[].shipment_id, items[].shipment_type, items[].warehouse_name, items[].destination, items[].carrier, items[].status_text, items[].created_at, items[].updated_at, items[].shipment_name, items[].country, items[].site, items[].amazon_status, items[].tracking_no, items[].logistics_channel, items[].box_count, items[].total_weight, items[].total_volume, items[].head_freight, items[].expected_ship_date, items[].expected_arrival_date, items[].received_qty

### 15 GET `api/v1/purchase-orders`

采购单查询 (Bearer)

- 参数： limit, offset, q, field, ids, status, date_from, date_to, order_sn, custom_order_sn, supplier_id, supplier_name, warehouse_name, status_text, order_time, purchase_currency, purchase_user, planned_arrival, payment_status, tax_rate, freight, other_fee, allocation_method, logistics_provider, tracking_no, qc_type, received_qty, pending_qty, payment_plan, source_plan_no, remark, match
- 字段： items, total, limit, offset, page, pages, items[].id, items[].tenant_id, items[].order_sn, items[].custom_order_sn, items[].supplier_id, items[].supplier_name, items[].warehouse_name, items[].status_text, items[].order_time, items[].purchase_currency, items[].amount, items[].item_list, items[].created_at, items[].updated_at, items[].purchase_user, items[].planned_arrival, items[].payment_status, items[].tax_rate, items[].remark, items[].freight, items[].other_fee, items[].allocation_method, items[].logistics_provider, items[].tracking_no, items[].qc_type, items[].received_qty, items[].pending_qty, items[].payment_plan, items[].source_plan_no

### 16 GET `api/v1/approvals`

审批单查询 (Bearer)

- 参数： limit, offset, q, field, ids, status, date_from, date_to, request_no, business_type, business_no, status_text, applicant, approver, submitted_at, decided_at, match
- 字段： items, total, limit, offset, page, pages, items[].id, items[].tenant_id, items[].request_no, items[].business_type, items[].business_no, items[].status_text, items[].applicant, items[].approver, items[].submitted_at, items[].decided_at, items[].created_at, items[].updated_at

### 17 GET `api/v1/audit-logs`

审计日志查询 (Bearer)

- 参数： limit, offset, q, field, ids, status, date_from, date_to, method, path, actor, payload, created_at, match
- 字段： items, total, limit, offset, page, pages, items[].id, items[].method, items[].path, items[].actor, items[].payload, items[].created_at

### 18 GET `api/v1/exchange-rates`

汇率配置（未来生效汇率） (Bearer)

- 参数： -
- 字段： -

### 19 GET `api/v1/exchange-rates/history`

订单历史汇率（按单保存） (Bearer)

- 参数： -
- 字段： -

### 20 GET `api/v1/commercial-invoices`

商业发票（销售/采购） (Bearer)

- 参数： -
- 字段： -

### 21 GET `api/v1/accounts-receivable`

应收账款 (Bearer)

- 参数： -
- 字段： -

### 22 GET `api/v1/accounts-payable`

应付账款 (Bearer)

- 参数： -
- 字段： -

### 23 GET `api/v1/ad-traffic`

广告日事实（含漏斗/ACOS/ROAS） (Bearer)

- 参数： -
- 字段： -

### 24 GET `api/v1/ad-report`

广告汇总报表 (Bearer)

- 参数： -
- 字段： -

### 25 GET `api/v1/sales-returns`

退货单（RMA各阶段） (Bearer)

- 参数： -
- 字段： -

### 26 GET `api/v1/inventory-aging`

库存账龄分桶 (Bearer)

- 参数： -
- 字段： -

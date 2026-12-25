from datetime import date, timedelta
from decimal import Decimal
from uuid import uuid4

import httpx
import streamlit as st

from ecom_agent.shared.config import Settings

st.set_page_config(page_title="Crossr · 跨境经营", layout="wide")
cfg = Settings()
state = st.session_state
labels = ["经营总览", "智能供应链", "选品分析", "财务对账", "广告经营", "智能售后客服", "任务与复核"]
statuses = {"queued": "排队中", "running": "计算中", "finished": "已完成", "failed": "失败"}


def api(path, *, body=None, key=None):
    headers = {"Authorization": "Bearer " + cfg.demo_token.get_secret_value()}
    if key:
        headers["Idempotency-Key"] = key
    try:
        response = httpx.request("GET" if body is None else "POST",
                                 str(cfg.api_url).rstrip("/") + "/platform/v1/" + path,
                                 headers=headers, json=body, timeout=5, trust_env=False)
        if response.is_success:
            return response.json()
        st.error({401: "开发令牌无效", 403: "没有操作权限", 404: "记录不存在或无权查看",
                  409: "记录版本已变化，请刷新后重试", 422: "参数不符合要求"}.get(
                      response.status_code, "任务服务未就绪"))
    except (httpx.HTTPError, ValueError):
        st.error("无法连接任务服务，请稍后重试。")
    st.button("重试连接", icon=":material/refresh:")
    st.stop()


def export_api(path):
    headers = {"Authorization": "Bearer " + cfg.demo_token.get_secret_value()}
    try:
        response = httpx.get(str(cfg.api_url).rstrip("/") + "/platform/v1/" + path,
                             headers=headers, timeout=10, trust_env=False)
        if response.is_success:
            return response.content
        st.error({401: "开发令牌无效", 403: "没有导出权限", 404: "记录不存在或无权查看",
                  409: "任务尚未完成"}.get(response.status_code, "导出服务未就绪"))
    except httpx.HTTPError:
        st.error("无法连接导出服务，请稍后重试。")
    return None


def overview():
    st.caption("经营样例 · 截至 2026-12-01 · USD")
    days = st.segmented_control("销售周期", [7, 14], default=7, format_func=lambda x: f"近 {x} 天") or 7
    sales = [1560,1880,1610,2290,2050,2650,2420,1860,2190,1950,2600,2350,3020,2800][-days:]
    dates = [(date(2026, 12, 1) - timedelta(days=i)).strftime("%m/%d")
             for i in reversed(range(days))]
    a, b, c = st.columns(3)
    a.metric("净销售额", f"${sum(sales):,}")
    b.metric("订单数", f"{sum(sales)//10:,}")
    c.metric("平均客单价", "$10.00")
    st.subheader("每日净销售额")
    st.area_chart({"日期": dates, "销售额": sales}, x="日期", y="销售额",
                  color="#108477", height=230)
    st.subheader("商品销售占比")
    for name, pct in zip(["桌面收纳架", "旅行收纳袋", "便携支架"], [45, 32, 23]):
        st.progress(pct, text=f"{name} · {pct}%")


def show_run(rid):
    path = "runs/" + rid
    run = api(path)
    st.caption(f"{statuses[run['state']]} · {run['as_of']} · 任务 {rid[:8]} · 版本 {run['revision']}")
    if run["state"] == "failed":
        st.error(run["error_code"])
        if "planner" in roles and run["error_code"] == "transient" and st.button("恢复任务"):
            api(path + "/resume", body={"revision": run["revision"]})
            st.rerun()
        return
    if run["state"] != "finished":
        st.button("刷新进度", icon=":material/refresh:")
        return
    export_key = "export_csv_" + rid
    if st.button("生成结果 CSV", icon=":material/download:", key="export_btn_" + rid):
        state[export_key] = export_api(path + "/results/export")
    if state.get(export_key):
        st.download_button("下载供应链结果 CSV", data=state[export_key],
                           file_name=f"supply-chain-{rid}.csv", mime="text/csv",
                           icon=":material/download:", key="download_btn_" + rid)
    for result in api(path + "/results"):
        metrics = result["metrics"]
        a, b, c = st.columns(3)
        for col, label, field in zip([a,b,c], ["目标库存","净缺口","建议补货"],
                                     ["target_qty","gap_qty","suggested_qty"]):
            col.metric(label, f"{metrics[field]} 件")
        for eid in result["evidence"]:
            evidence = api(path + "/evidence/" + eid)
            raw = evidence["source"]
            with st.expander("测算依据 · " + evidence["rule"]):
                st.text(f"快照 {evidence['snapshot_id']}\n采集时间 {evidence['observed_at']}")
                st.write(f"日销 {raw['daily_sales']} 件，交期 {raw['lead_days']} 天，"
                         f"可用 {raw['available']} 件，FBA {raw['fba']} 件。")
                st.write(f"原在途 {raw['inbound']} 件，本次按 "
                         f"{run['inputs'].get('inbound', raw['inbound'])} 件抵扣。"
                         f"起订 {raw['moq']} 件，每箱 {raw['carton_qty']} 件。")
        if "approver" in roles:
            with st.form("review-" + result["id"]):
                decision = st.radio("复核结论", ["接受","驳回"], horizontal=True)
                reason = st.text_area("复核意见", max_chars=500)
                if st.form_submit_button("记录意见"):
                    if not reason.strip():
                        st.warning("请填写复核意见")
                    else:
                        api(path + "/reviews", body=dict(result_id=result["id"],
                            review_version=result["review_version"], reason=reason,
                            decision="accept" if decision == "接受" else "reject"))
                        st.rerun()
    st.subheader("复核记录")
    history = api(path + "/reviews")
    if not history:
        st.caption("暂无复核意见")
    for item in history:
        decision = "接受" if item["decision"] == "accept" else "驳回"
        st.text(f"{item['created_at'][:10]} · {decision} · v{item['version']}\n{item['reason']}")


def supply():
    st.caption("SC-T1 · DEMO-01 · WH-01 仓 · 2026-12-01")
    inbound = st.number_input("有效在途（件）", 0, 100000, 15)
    if st.button("提交补货测算", type="primary", icon=":material/calculate:",
                 disabled=not roles.intersection({"planner", "buyer"})):
        if state.get("pending_qty") != inbound:
            state.pending_qty, state.req = inbound, uuid4().hex
        run = api("runs", key=state.req, body={"module":"supply_chain", "store_id":store,
                  "as_of":"2026-12-01", "inputs":{"inbound":inbound}})
        state.current = (inbound, run["id"])
        state.pending_qty = None
    if state.get("current") and state.current[0] == inbound:
        rid = state.current[1]

        @st.fragment(run_every=2)
        def poll():
            row = api("runs/" + rid)
            if row["state"] in ("finished", "failed"):
                st.rerun()
            st.caption(statuses[row["state"]] + " · " + rid[:8])

        if api("runs/" + rid)["state"] in ("queued", "running"):
            poll()
        else:
            show_run(rid)

    st.divider()
    st.subheader("供应商报价比较")
    st.caption("离线演示报价 · 用于展示筛选与评分口径，不代表 ERP 报价")
    with st.form("supplier-comparison"):
        col_a, col_b = st.columns(2)
        with col_a:
            price_a = st.number_input("供应商 A 单价（CNY）", min_value=0.01, value=39.0, step=1.0)
            lead_a = st.number_input("供应商 A 交期（天）", min_value=1, value=20)
            moq_a = st.number_input("供应商 A MOQ", min_value=1, value=24)
        with col_b:
            price_b = st.number_input("供应商 B 单价（CNY）", min_value=0.01, value=42.0, step=1.0)
            lead_b = st.number_input("供应商 B 交期（天）", min_value=1, value=14)
            moq_b = st.number_input("供应商 B MOQ", min_value=1, value=48)
        quality_verified = st.checkbox("演示数据的质量记录已核验", value=True)
        compare = st.form_submit_button("比较报价", type="primary")
    if compare:
        quotes = []
        for key, price, lead, moq in (("SUP-A", price_a, lead_a, moq_a),
                                      ("SUP-B", price_b, lead_b, moq_b)):
            quotes.append({"quote_key": f"DEMO-{key}", "supplier_key": key,
                           "sku": "DEMO-01", "unit_price": price, "currency": "CNY",
                           "moq": moq, "lead_days": lead, "valid_from": str(cfg.demo_as_of),
                           "valid_to": None, "enabled": True, "compliance": "ok",
                           "quality_note": None, "quality_verified": quality_verified})
        comparison = api("supply-chain/suppliers/compare", body={
            "store_id": str(store), "as_of": str(cfg.demo_as_of),
            "currency": "CNY", "quotes": quotes})
        state["supplier_quotes"] = quotes
        if comparison["ranked"]:
            for index, item in enumerate(comparison["ranked"], start=1):
                st.metric(f"第 {index} 名 · {item['supplier_key']}",
                          f"{item['score']:.1f} 分",
                          f"{item['unit_price']} CNY · {item['lead_days']} 天 · MOQ {item['moq']}")
                st.caption("分项：价格 {price:.1f}、交期 {lead:.1f}、质量 {quality:.1f}、MOQ {moq:.1f}".format(
                    price=item["component_scores"]["price"], lead=item["component_scores"]["lead"],
                    quality=item["component_scores"]["quality"], moq=item["component_scores"]["moq"]))
        else:
            st.warning("没有可评分的报价；请核实合规、有效期、币种和质量记录。")

    if state.get("supplier_quotes") and st.button("生成采购建议情景", icon=":material/route:"):
        scenarios = api("supply-chain/procurement-scenarios", body={
            "store_id": str(store), "sku": "DEMO-01", "as_of": str(cfg.demo_as_of),
            "daily_avg": 10, "safety_days": 2, "carton_qty": 12, "budget": 10000,
            "inventory_rows": [{"sku": "DEMO-01", "scope": "local", "available": 35,
                                "reserved": 0, "defective": 0, "unavailable_other": 0}],
            "inbound_rows": [{"movement_key": "demo:inbound-1", "line_key": "1",
                              "sku": "DEMO-01", "eta": "2026-12-08", "sent_qty": 15,
                              "received_qty": 0, "state": "in_transit"}],
            "quotes": state["supplier_quotes"]})
        st.subheader("采购建议情景（人工复核）")
        st.info("平台仅生成建议，不创建采购单；实际采购须在 ERP 中由人员执行。")
        for item in scenarios.get("scenarios", []):
            st.write(f"{item['supplier_key']} · {item['recommendation']}")
            a, b, c, d = st.columns(4)
            a.metric("建议量", f"{item['suggested_qty']} 件")
            b.metric("货值", f"{item['cargo_value']} CNY")
            c.metric("目标到仓", str(item['target_arrival_date']))
            d.metric("审批路由", item['approval_route'] or "待核")


def tasks():
    st.button("刷新列表", icon=":material/refresh:")
    rows = api("runs?store_id=" + store + "&limit=100")
    if not rows:
        st.info("暂无供应链任务")
        return
    runs = {r["id"]: r for r in rows}

    def title(k):
        r = runs[k]
        return f"{r['as_of']} · {statuses[r['state']]} · {k[:8]}"

    selected = st.selectbox("最近 100 条供应链任务", list(runs), format_func=title)
    show_run(selected)


def money(label, value):
    return Decimal(str(st.number_input(label, min_value=0.0, value=float(value), step=1.0)))


def sample(page):
    st.caption("离线试算 · 不写入任务库")
    if page == 2:
        price = money("采购单价（USD）", 40)
        target = st.number_input("目标利润率（%）", 0, 100, 25)
        st.metric("采购限价", f"${65-target:.2f}")
        st.write(f"收入 $100，其他成本 $35，利润率 {65-price:.2f}%。")
        st.info("利润未达标，停止调研" if price > 65-target else "利润达标，市场数据待补")
    elif page == 3:
        expected = money("预期净额（USD）", 90)
        refund = money("追加退款（USD）", 0)
        st.metric("差额（USD）", f"{85-refund-expected:.2f}")
        st.write(f"结算 100，原退款 15，实际净额 {85-refund:.2f} USD。")
    elif page == 4:
        spend = money("花费（USD）", 20)
        sales = money("归因销售额（USD）", 100)
        st.metric("ACOS", f"{spend/sales:.2%}" if sales else "无法计算")
        st.metric("ROAS", f"{sales/spend:.2f}" if spend else "无法计算")
    else:
        case = st.radio("客户反馈", ["申请退货", "要求立即退款", "设备冒烟"])
        if case == "设备冒烟":
            st.error("停止常规回复，需立即转产品安全负责人。")
        else:
            st.write("待复核草稿：您好，我们已收到您的申请，需进一步核实订单和退款进度。")


with st.sidebar:
    st.header("Crossr")
    st.caption("跨境经营 · ERP 未连接")
    page = labels.index(st.radio("工作台", labels))
    store = None
    if cfg.demo_token:
        stores = {s["id"]: s for s in api("me")["stores"]}
        if stores:
            store = st.selectbox("授权店铺", list(stores), format_func=lambda k: stores[k]["name"])
            roles = set(stores[store]["roles"])
            st.caption("角色 · " + ", ".join(sorted(roles)))
    if state.get("scope") != store:
        state.scope = store
        state.current = state.pending_qty = None

st.title(labels[page])
if page == 0:
    overview()
elif page in (1, 6):
    if not store:
        st.info("尚未配置本地身份，或当前用户没有授权店铺。")
    elif page == 1:
        supply()
    else:
        tasks()
else:
    sample(page)


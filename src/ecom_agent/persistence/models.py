import uuid

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, mapped_column


class Base(DeclarativeBase):
    id = mapped_column(sa.Uuid, primary_key=True, default=uuid.uuid4)
    created_at = mapped_column(sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now())


class Scoped(Base):
    __abstract__ = True
    store_id = mapped_column(sa.Uuid, sa.ForeignKey("stores.id"), nullable=False)


class Fact(Scoped):
    __abstract__ = True
    snapshot_id = mapped_column(sa.Uuid, nullable=False)
    source_row_id = mapped_column(sa.Uuid, nullable=False)


class Store(Base):
    __tablename__ = "stores"
    __table_args__ = (
        sa.UniqueConstraint("tenant_id", "external_key"),
        sa.UniqueConstraint("tenant_id", "id"),
    )

    tenant_id = mapped_column(sa.Uuid, nullable=False)
    external_key = mapped_column(sa.Text, nullable=False)
    name = mapped_column(sa.Text, nullable=False)
    timezone = mapped_column(sa.Text, nullable=False)
    active = mapped_column(sa.Boolean, nullable=False)


class User(Base):
    __tablename__ = "users"
    __table_args__ = (
        sa.UniqueConstraint("tenant_id", "issuer", "subject"),
        sa.UniqueConstraint("tenant_id", "id"),
    )

    tenant_id = mapped_column(sa.Uuid, nullable=False)
    issuer = mapped_column(sa.Text, nullable=False)
    subject = mapped_column(sa.Text, nullable=False)
    active = mapped_column(sa.Boolean, nullable=False)


class Membership(Scoped):
    __tablename__ = "memberships"
    __table_args__ = (
        sa.UniqueConstraint("store_id", "id"),
        sa.ForeignKeyConstraint(["tenant_id", "store_id"], ["stores.tenant_id", "stores.id"]),
        sa.ForeignKeyConstraint(["tenant_id", "user_id"], ["users.tenant_id", "users.id"]),
        sa.UniqueConstraint("store_id", "user_id", "role"),
        sa.Index("ix_memberships_user_id", "store_id", "user_id", "active"),
    )

    tenant_id = mapped_column(sa.Uuid, nullable=False)
    user_id = mapped_column(sa.Uuid, nullable=False)
    role = mapped_column(sa.Text, nullable=False)
    active = mapped_column(sa.Boolean, nullable=False)


class RuleVersion(Scoped):
    __tablename__ = "rule_versions"
    __table_args__ = (
        sa.UniqueConstraint("store_id", "id"),
        sa.UniqueConstraint("store_id", "module", "version"),
        sa.UniqueConstraint("store_id", "id", "module"),
    )

    module = mapped_column(sa.Text, nullable=False)
    version = mapped_column(sa.Text, nullable=False)
    params = mapped_column(JSONB, nullable=False)
    code_version = mapped_column(sa.Text, nullable=False)
    effective_at = mapped_column(sa.DateTime(timezone=True), nullable=False)


class Run(Scoped):
    __tablename__ = "runs"
    __table_args__ = (
        sa.UniqueConstraint("store_id", "id"),
        sa.ForeignKeyConstraint(["store_id", "rule_version_id", "module"], ["rule_versions.store_id", "rule_versions.id", "rule_versions.module"]),
        sa.ForeignKeyConstraint(["store_id", "parent_run_id"], ["runs.store_id", "runs.id"]),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"]),
        sa.UniqueConstraint("store_id", "user_id", "module", "request_key"),
        sa.Index("ix_runs_module", "store_id", "module", "state", "created_at", "id"),
        sa.CheckConstraint("state IN ('queued','running','finished','failed')"),
        sa.Index("ix_ready_queue", "created_at", "id", postgresql_where=sa.text("state='queued'")),
        sa.Index("ix_expired_jobs", "lease_until", "id", postgresql_where=sa.text("state='running'")),
    )

    module = mapped_column(sa.Text, nullable=False)
    user_id = mapped_column(sa.Uuid, nullable=False)
    rule_version_id = mapped_column(sa.Uuid, nullable=False)
    parent_run_id = mapped_column(sa.Uuid, nullable=True)
    as_of = mapped_column(sa.Date, nullable=False)
    request_key = mapped_column(sa.Text, nullable=False)
    inputs = mapped_column(JSONB, nullable=False)
    state = mapped_column(sa.Text, nullable=False)
    revision = mapped_column(sa.Integer, nullable=False)
    lease_owner = mapped_column(sa.Text, nullable=True)
    lease_until = mapped_column(sa.DateTime(timezone=True), nullable=True)
    attempt = mapped_column(sa.Integer, nullable=False)
    error_code = mapped_column(sa.Text, nullable=True)
    finished_at = mapped_column(sa.DateTime(timezone=True), nullable=True)


class Checkpoint(Scoped):
    __tablename__ = "checkpoints"
    __table_args__ = (
        sa.UniqueConstraint("store_id", "id"),
        sa.ForeignKeyConstraint(["store_id", "run_id"], ["runs.store_id", "runs.id"]),
        sa.UniqueConstraint("store_id", "run_id", "object_key", "step"),
    )

    run_id = mapped_column(sa.Uuid, nullable=False)
    object_key = mapped_column(sa.Text, nullable=False)
    step = mapped_column(sa.Text, nullable=False)
    state = mapped_column(sa.Text, nullable=False)
    attempt = mapped_column(sa.Integer, nullable=False)
    output_ref = mapped_column(sa.Text, nullable=True)
    error_code = mapped_column(sa.Text, nullable=True)
    updated_at = mapped_column(sa.DateTime(timezone=True), nullable=False)


class Result(Scoped):
    __tablename__ = "results"
    __table_args__ = (
        sa.UniqueConstraint("store_id", "id"),
        sa.ForeignKeyConstraint(["store_id", "run_id"], ["runs.store_id", "runs.id"]),
        sa.UniqueConstraint("store_id", "run_id", "object_key"),
        sa.UniqueConstraint("store_id", "run_id", "id"),
        sa.Index("ix_results_run_id", "store_id", "run_id", "status", "id"),
        sa.CheckConstraint("status IN ('ok','partial','stopped','blocked','needs_review')"),
    )

    run_id = mapped_column(sa.Uuid, nullable=False)
    object_key = mapped_column(sa.Text, nullable=False)
    status = mapped_column(sa.Text, nullable=False)
    metrics = mapped_column(JSONB, nullable=False)
    reason_codes = mapped_column(sa.ARRAY(sa.Text), nullable=False)
    missing_fields = mapped_column(sa.ARRAY(sa.Text), nullable=False)
    next_action = mapped_column(sa.Text, nullable=True)
    explanation = mapped_column(sa.Text, nullable=True)
    model_version = mapped_column(sa.Text, nullable=True)
    prompt_version = mapped_column(sa.Text, nullable=True)
    review_version = mapped_column(sa.Integer, nullable=False)


class Review(Scoped):
    __tablename__ = "reviews"
    __table_args__ = (
        sa.UniqueConstraint("store_id", "id"),
        sa.ForeignKeyConstraint(["store_id", "result_id"], ["results.store_id", "results.id"]),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"]),
        sa.UniqueConstraint("store_id", "result_id", "version"),
        sa.CheckConstraint("version > 0 AND length(trim(reason)) > 0"),
    )

    result_id = mapped_column(sa.Uuid, nullable=False)
    version = mapped_column(sa.Integer, nullable=False)
    user_id = mapped_column(sa.Uuid, nullable=False)
    role = mapped_column(sa.Text, nullable=False)
    decision = mapped_column(sa.Text, nullable=False)
    reason = mapped_column(sa.Text, nullable=False)


class AuditEvent(Scoped):
    __tablename__ = "audit_events"
    __table_args__ = (
        sa.UniqueConstraint("store_id", "id"),
        sa.ForeignKeyConstraint(["store_id", "run_id"], ["runs.store_id", "runs.id"]),
        sa.ForeignKeyConstraint(["store_id", "result_id"], ["results.store_id", "results.id"]),
        sa.Index("ix_audit_events_run_id", "store_id", "run_id", "created_at"),
    )

    actor = mapped_column(sa.Text, nullable=False)
    action = mapped_column(sa.Text, nullable=False)
    request_id = mapped_column(sa.Text, nullable=False)
    run_id = mapped_column(sa.Uuid, nullable=True)
    result_id = mapped_column(sa.Uuid, nullable=True)
    outcome = mapped_column(sa.Text, nullable=False)
    details = mapped_column(JSONB, nullable=False)


class Snapshot(Scoped):
    __tablename__ = "snapshots"
    __table_args__ = (
        sa.UniqueConstraint("store_id", "id"),
        sa.Index("ix_snapshots_dataset", "store_id", "dataset", "scope_key", "ended_at"),
        sa.CheckConstraint("state IN ('staging','ready','rejected')"),
    )

    source_kind = mapped_column(sa.Text, nullable=False)
    dataset = mapped_column(sa.Text, nullable=False)
    scope_key = mapped_column(sa.Text, nullable=False)
    schema_version = mapped_column(sa.Text, nullable=False)
    started_at = mapped_column(sa.DateTime(timezone=True), nullable=False)
    ended_at = mapped_column(sa.DateTime(timezone=True), nullable=True)
    expires_at = mapped_column(sa.DateTime(timezone=True), nullable=True)
    state = mapped_column(sa.Text, nullable=False)
    row_count = mapped_column(sa.BigInteger, nullable=True)
    is_demo = mapped_column(sa.Boolean, nullable=False)
    quality = mapped_column(JSONB, nullable=False)


class SourceRow(Scoped):
    __tablename__ = "source_rows"
    __table_args__ = (
        sa.UniqueConstraint("store_id", "id"),
        sa.ForeignKeyConstraint(["store_id", "snapshot_id"], ["snapshots.store_id", "snapshots.id"]),
        sa.UniqueConstraint("store_id", "snapshot_id", "source_key"),
        sa.UniqueConstraint("store_id", "snapshot_id", "id"),
    )

    snapshot_id = mapped_column(sa.Uuid, nullable=False)
    source_key = mapped_column(sa.Text, nullable=False)
    locator = mapped_column(sa.Text, nullable=False)
    observed_at = mapped_column(sa.DateTime(timezone=True), nullable=False)
    payload = mapped_column(JSONB, nullable=False)


class RunInput(Scoped):
    __tablename__ = "run_inputs"
    __table_args__ = (
        sa.UniqueConstraint("store_id", "id"),
        sa.ForeignKeyConstraint(["store_id", "run_id"], ["runs.store_id", "runs.id"]),
        sa.ForeignKeyConstraint(["store_id", "snapshot_id"], ["snapshots.store_id", "snapshots.id"]),
        sa.UniqueConstraint("store_id", "run_id", "snapshot_id"),
        sa.Index("ix_run_inputs_snapshot_id", "store_id", "snapshot_id", "run_id"),
    )

    run_id = mapped_column(sa.Uuid, nullable=False)
    snapshot_id = mapped_column(sa.Uuid, nullable=False)
    input_role = mapped_column(sa.Text, nullable=False)


class Evidence(Scoped):
    __tablename__ = "evidence"
    __table_args__ = (
        sa.UniqueConstraint("store_id", "id"),
        sa.ForeignKeyConstraint(["store_id", "snapshot_id", "source_row_id"], ["source_rows.store_id", "source_rows.snapshot_id", "source_rows.id"]),
        sa.ForeignKeyConstraint(["store_id", "run_id", "snapshot_id"], ["run_inputs.store_id", "run_inputs.run_id", "run_inputs.snapshot_id"]),
        sa.ForeignKeyConstraint(["store_id", "run_id", "result_id"], ["results.store_id", "results.run_id", "results.id"]),
        sa.UniqueConstraint("store_id", "result_id", "source_row_id", "metric", "field_path"),
    )

    run_id = mapped_column(sa.Uuid, nullable=False)
    snapshot_id = mapped_column(sa.Uuid, nullable=False)
    result_id = mapped_column(sa.Uuid, nullable=False)
    source_row_id = mapped_column(sa.Uuid, nullable=False)
    metric = mapped_column(sa.Text, nullable=False)
    field_path = mapped_column(sa.Text, nullable=False)
    excerpt = mapped_column(sa.Text, nullable=True)


class Product(Fact):
    __tablename__ = "products"
    __table_args__ = (
        sa.UniqueConstraint("store_id", "id"),
        sa.ForeignKeyConstraint(["store_id", "snapshot_id", "source_row_id"], ["source_rows.store_id", "source_rows.snapshot_id", "source_rows.id"]),
        sa.UniqueConstraint("store_id", "snapshot_id", "sku", "unit"),
        sa.CheckConstraint("carton_qty > 0"),
    )

    sku = mapped_column(sa.Text, nullable=False)
    unit = mapped_column(sa.Text, nullable=False)
    moq = mapped_column(sa.BigInteger, nullable=True)
    carton_qty = mapped_column(sa.BigInteger, nullable=True)
    lead_days = mapped_column(sa.Integer, nullable=True)
    unit_cost = mapped_column(sa.Numeric(24, 8), nullable=True)
    currency = mapped_column(sa.Text, nullable=True)


class InventoryLot(Fact):
    __tablename__ = "inventory_lots"
    __table_args__ = (
        sa.UniqueConstraint("store_id", "id"),
        sa.ForeignKeyConstraint(["store_id", "snapshot_id", "source_row_id"], ["source_rows.store_id", "source_rows.snapshot_id", "source_rows.id"]),
        sa.UniqueConstraint("store_id", "snapshot_id", "warehouse", "scope", "sku", "batch_key"),
    )

    sku = mapped_column(sa.Text, nullable=False)
    warehouse = mapped_column(sa.Text, nullable=False)
    scope = mapped_column(sa.Text, nullable=False)
    batch_key = mapped_column(sa.Text, nullable=False)
    book_qty = mapped_column(sa.Numeric(20, 6), nullable=False)
    on_hand = mapped_column(sa.Numeric(20, 6), nullable=False)
    available = mapped_column(sa.Numeric(20, 6), nullable=False)
    reserved = mapped_column(sa.Numeric(20, 6), nullable=False, server_default="0")
    defective = mapped_column(sa.Numeric(20, 6), nullable=True)
    unavailable_other = mapped_column(sa.Numeric(20, 6), nullable=True)


class InboundLine(Fact):
    __tablename__ = "inbound_lines"
    __table_args__ = (
        sa.UniqueConstraint("store_id", "id"),
        sa.ForeignKeyConstraint(["store_id", "snapshot_id", "source_row_id"], ["source_rows.store_id", "source_rows.snapshot_id", "source_rows.id"]),
        sa.UniqueConstraint("store_id", "snapshot_id", "movement_key", "line_key"),
        sa.Index("ix_inbound_lines_sku", "store_id", "sku", "destination", "eta"),
    )

    movement_key = mapped_column(sa.Text, nullable=False)
    line_key = mapped_column(sa.Text, nullable=False)
    sku = mapped_column(sa.Text, nullable=False)
    destination = mapped_column(sa.Text, nullable=False)
    eta = mapped_column(sa.Date, nullable=True)
    sent_qty = mapped_column(sa.Numeric(20, 6), nullable=False)
    received_qty = mapped_column(sa.Numeric(20, 6), nullable=False)
    state = mapped_column(sa.Text, nullable=False)


class SupplierQuote(Fact):
    __tablename__ = "supplier_quotes"
    __table_args__ = (
        sa.UniqueConstraint("store_id", "id"),
        sa.ForeignKeyConstraint(["store_id", "snapshot_id", "source_row_id"], ["source_rows.store_id", "source_rows.snapshot_id", "source_rows.id"]),
        sa.UniqueConstraint("store_id", "snapshot_id", "quote_key", "version", "sku"),
        sa.Index("ix_supplier_quotes_sku", "store_id", "sku", "valid_from"),
    )

    supplier_key = mapped_column(sa.Text, nullable=False)
    sku = mapped_column(sa.Text, nullable=False)
    quote_key = mapped_column(sa.Text, nullable=False)
    version = mapped_column(sa.Text, nullable=False)
    unit_price = mapped_column(sa.Numeric(24, 8), nullable=False)
    currency = mapped_column(sa.Text, nullable=False)
    moq = mapped_column(sa.BigInteger, nullable=False)
    lead_days = mapped_column(sa.Integer, nullable=False)
    valid_from = mapped_column(sa.Date, nullable=False)
    valid_to = mapped_column(sa.Date, nullable=True)
    enabled = mapped_column(sa.Boolean, nullable=False)
    compliance = mapped_column(sa.Text, nullable=True)
    quality_note = mapped_column(sa.Text, nullable=True)


class SalesLine(Fact):
    __tablename__ = "sales_lines"
    __table_args__ = (
        sa.UniqueConstraint("store_id", "id"),
        sa.ForeignKeyConstraint(["store_id", "snapshot_id", "source_row_id"], ["source_rows.store_id", "source_rows.snapshot_id", "source_rows.id"]),
        sa.UniqueConstraint("store_id", "snapshot_id", "platform", "order_no", "line_key"),
        sa.Index("ix_sales_lines_sku", "store_id", "sku", "sold_at"),
    )

    platform = mapped_column(sa.Text, nullable=False)
    order_no = mapped_column(sa.Text, nullable=False)
    line_key = mapped_column(sa.Text, nullable=False)
    sku = mapped_column(sa.Text, nullable=False)
    sold_at = mapped_column(sa.DateTime(timezone=True), nullable=False)
    qty = mapped_column(sa.Numeric(20, 6), nullable=False)
    cancelled = mapped_column(sa.Boolean, nullable=False)
    fulfilled_qty = mapped_column(sa.Numeric(20, 6), nullable=True)
    fulfilled_at = mapped_column(sa.DateTime(timezone=True), nullable=True)
    currency = mapped_column(sa.Text, nullable=False)
    gross = mapped_column(sa.Numeric(24, 8), nullable=True)
    discount = mapped_column(sa.Numeric(24, 8), nullable=True)


class MarketSample(Fact):
    __tablename__ = "market_samples"
    __table_args__ = (
        sa.UniqueConstraint("store_id", "id"),
        sa.ForeignKeyConstraint(["store_id", "snapshot_id", "source_row_id"], ["source_rows.store_id", "source_rows.snapshot_id", "source_rows.id"]),
        sa.UniqueConstraint("store_id", "snapshot_id", "site", "keyword", "item_key", "sample_kind"),
    )

    site = mapped_column(sa.Text, nullable=False)
    keyword = mapped_column(sa.Text, nullable=False)
    item_key = mapped_column(sa.Text, nullable=False)
    sample_kind = mapped_column(sa.Text, nullable=False)
    pack_qty = mapped_column(sa.Integer, nullable=True)
    price = mapped_column(sa.Numeric(24, 8), nullable=True)
    currency = mapped_column(sa.Text, nullable=True)
    rating = mapped_column(sa.Numeric(20, 6), nullable=True)
    review_count = mapped_column(sa.BigInteger, nullable=True)
    rank_no = mapped_column(sa.Integer, nullable=True)


class TrendPoint(Fact):
    __tablename__ = "trend_points"
    __table_args__ = (
        sa.UniqueConstraint("store_id", "id"),
        sa.ForeignKeyConstraint(["store_id", "snapshot_id", "source_row_id"], ["source_rows.store_id", "source_rows.snapshot_id", "source_rows.id"]),
        sa.UniqueConstraint("store_id", "snapshot_id", "region", "keyword", "granularity", "period_start"),
    )

    region = mapped_column(sa.Text, nullable=False)
    keyword = mapped_column(sa.Text, nullable=False)
    granularity = mapped_column(sa.Text, nullable=False)
    period_start = mapped_column(sa.Date, nullable=False)
    relative_index = mapped_column(sa.Numeric(20, 6), nullable=True)
    complete = mapped_column(sa.Boolean, nullable=False)


class FxRate(Fact):
    __tablename__ = "fx_rates"
    __table_args__ = (
        sa.UniqueConstraint("store_id", "id"),
        sa.ForeignKeyConstraint(["store_id", "snapshot_id", "source_row_id"], ["source_rows.store_id", "source_rows.snapshot_id", "source_rows.id"]),
        sa.UniqueConstraint("store_id", "snapshot_id", "base_ccy", "quote_ccy", "rate_day", "provider"),
        sa.CheckConstraint("rate > 0"),
    )

    base_ccy = mapped_column(sa.Text, nullable=False)
    quote_ccy = mapped_column(sa.Text, nullable=False)
    rate_day = mapped_column(sa.Date, nullable=False)
    rate = mapped_column(sa.Numeric(24, 12), nullable=False)
    provider = mapped_column(sa.Text, nullable=False)


class FinancialEntry(Fact):
    __tablename__ = "financial_entries"
    __table_args__ = (
        sa.UniqueConstraint("store_id", "id"),
        sa.ForeignKeyConstraint(["store_id", "snapshot_id", "source_row_id"], ["source_rows.store_id", "source_rows.snapshot_id", "source_rows.id"]),
        sa.ForeignKeyConstraint(["store_id", "fx_rate_id"], ["fx_rates.store_id", "fx_rates.id"]),
        sa.UniqueConstraint("store_id", "snapshot_id", "source_system", "transaction_key", "line_key", "side"),
        sa.Index("ix_financial_entries_platform", "store_id", "platform", "order_no", "txn_type", "currency", "period_key"),
        sa.CheckConstraint("side IN ('expected','actual')"),
    )

    source_system = mapped_column(sa.Text, nullable=False)
    transaction_key = mapped_column(sa.Text, nullable=False)
    line_key = mapped_column(sa.Text, nullable=False)
    side = mapped_column(sa.Text, nullable=False)
    platform = mapped_column(sa.Text, nullable=False)
    order_no = mapped_column(sa.Text, nullable=True)
    txn_type = mapped_column(sa.Text, nullable=False)
    period_key = mapped_column(sa.Text, nullable=False)
    batch_key = mapped_column(sa.Text, nullable=True)
    booked_on = mapped_column(sa.Date, nullable=False)
    amount = mapped_column(sa.Numeric(24, 8), nullable=False)
    currency = mapped_column(sa.Text, nullable=False)
    fx_rate_id = mapped_column(sa.Uuid, nullable=True)


class AdFact(Fact):
    __tablename__ = "ad_facts"
    __table_args__ = (
        sa.UniqueConstraint("store_id", "id"),
        sa.ForeignKeyConstraint(["store_id", "snapshot_id", "source_row_id"], ["source_rows.store_id", "source_rows.snapshot_id", "source_rows.id"]),
        sa.UniqueConstraint("store_id", "snapshot_id", "site", "day", "grain", "dimension_key", "window_days", "currency"),
    )

    site = mapped_column(sa.Text, nullable=False)
    day = mapped_column(sa.Date, nullable=False)
    grain = mapped_column(sa.Text, nullable=False)
    dimension_key = mapped_column(sa.Text, nullable=False)
    window_days = mapped_column(sa.Integer, nullable=False)
    currency = mapped_column(sa.Text, nullable=False)
    impressions = mapped_column(sa.BigInteger, nullable=False)
    clicks = mapped_column(sa.BigInteger, nullable=False)
    orders = mapped_column(sa.BigInteger, nullable=False)
    spend = mapped_column(sa.Numeric(24, 8), nullable=False)
    attributed_sales = mapped_column(sa.Numeric(24, 8), nullable=False)


class ReturnEvent(Fact):
    __tablename__ = "return_events"
    __table_args__ = (
        sa.UniqueConstraint("store_id", "id"),
        sa.ForeignKeyConstraint(["store_id", "snapshot_id", "source_row_id"], ["source_rows.store_id", "source_rows.snapshot_id", "source_rows.id"]),
        sa.UniqueConstraint("store_id", "snapshot_id", "event_type", "event_key"),
        sa.Index("ix_return_events_order_no", "store_id", "order_no", "line_key"),
    )

    event_key = mapped_column(sa.Text, nullable=False)
    event_type = mapped_column(sa.Text, nullable=False)
    case_key = mapped_column(sa.Text, nullable=False)
    order_no = mapped_column(sa.Text, nullable=False)
    line_key = mapped_column(sa.Text, nullable=True)
    sku = mapped_column(sa.Text, nullable=True)
    occurred_at = mapped_column(sa.DateTime(timezone=True), nullable=False)
    qty = mapped_column(sa.Numeric(20, 6), nullable=True)
    amount = mapped_column(sa.Numeric(24, 8), nullable=True)
    currency = mapped_column(sa.Text, nullable=True)
    reason = mapped_column(sa.Text, nullable=True)


class PolicySection(Fact):
    __tablename__ = "policy_sections"
    __table_args__ = (
        sa.UniqueConstraint("store_id", "id"),
        sa.ForeignKeyConstraint(["store_id", "snapshot_id", "source_row_id"], ["source_rows.store_id", "source_rows.snapshot_id", "source_rows.id"]),
        sa.UniqueConstraint("store_id", "snapshot_id", "policy_key", "version", "section", "site", "product_scope"),
        sa.Index("ix_policy_sections_site", "store_id", "site", "publication_state", "valid_from"),
    )

    policy_key = mapped_column(sa.Text, nullable=False)
    version = mapped_column(sa.Text, nullable=False)
    section = mapped_column(sa.Text, nullable=False)
    site = mapped_column(sa.Text, nullable=False)
    product_scope = mapped_column(sa.Text, nullable=False)
    publication_state = mapped_column(sa.Text, nullable=False)
    valid_from = mapped_column(sa.Date, nullable=False)
    valid_to = mapped_column(sa.Date, nullable=True)
    body = mapped_column(sa.Text, nullable=False)


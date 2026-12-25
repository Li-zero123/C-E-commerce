from uuid import uuid4

from ecom_agent.persistence.models import AuditEvent

MODULE = "supply_chain"
VERSION = "offline-sc-1"


def audit(db, run, action, *, actor="worker", outcome="ok", result_id=None):
    db.add(AuditEvent(store_id=run.store_id, run_id=run.id, result_id=result_id,
                      actor=str(actor), action=action, outcome=outcome,
                      request_id=uuid4().hex, details={"revision": run.revision}))


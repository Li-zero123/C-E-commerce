from sqlalchemy import select

from .models import Membership, Store, User


def active_roles(session, store_id, user_id):
    return set(session.scalars(
        select(Membership.role)
        .join(Store, Membership.store_id == Store.id)
        .join(User, Membership.user_id == User.id)
        .where(Membership.store_id == store_id, Membership.user_id == user_id,
               Membership.active, User.active, Store.active)
    ))


def set_role(session, store_id, user_id, role, *, active):
    """Trusted provisioning only. Membership foreign keys enforce tenant identity."""
    from sqlalchemy.dialects.postgresql import insert

    tenant = session.get_one(Store, store_id).tenant_id
    session.execute(insert(Membership).values(
        store_id=store_id, user_id=user_id, role=role, active=active, tenant_id=tenant
    ).on_conflict_do_update(
        index_elements=["store_id", "user_id", "role"], set_={"active": active}
    ))


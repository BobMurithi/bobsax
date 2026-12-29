"""In-app event notifications for BobSave business operations.

Notifications are derived from source events and committed in the same transaction.
No external messaging provider is invoked here.
"""
import json


DEFAULT_RECIPIENT_ROLES = ["owner", "administrator", "fleet_manager"]


def emit_business_event(cur, business_id, event_type, title, body,
                        entity_type, entity_id, source_key, recipient_member_ids=None):
    """Create idempotent in-app notifications for enabled business event rules."""
    cur.execute("""
        SELECT enabled, recipient_roles
        FROM business_automation_rules
        WHERE business_id = %s AND trigger_event_type = %s
    """, (business_id, event_type))
    rule = cur.fetchone()
    if rule and not rule["enabled"]:
        return 0
    roles = list(rule["recipient_roles"]) if rule else DEFAULT_RECIPIENT_ROLES
    cur.execute("""
        SELECT id FROM business_members
        WHERE business_id = %s AND status = 'active' AND role = ANY(%s)
    """, (business_id, roles))
    member_ids = {row["id"] for row in cur.fetchall()}
    for member_id in recipient_member_ids or []:
        cur.execute("""
            SELECT id FROM business_members
            WHERE business_id = %s AND id = %s AND status = 'active'
        """, (business_id, member_id))
        row = cur.fetchone()
        if row:
            member_ids.add(row["id"])
    if not member_ids:
        return 0
    inserted = 0
    for member_id in member_ids:
        cur.execute("""
            INSERT INTO business_notifications
                (business_id, recipient_member_id, trigger_event_type, title, body,
                 entity_type, entity_id, source_key)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (business_id, recipient_member_id, source_key) DO NOTHING
        """, (business_id, member_id, event_type, str(title)[:160], str(body)[:500],
              entity_type, entity_id, str(source_key)[:160]))
        inserted += cur.rowcount
    return inserted

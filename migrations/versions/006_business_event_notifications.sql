-- Additive Phase 5 in-app notification rules and inbox.

ALTER TABLE business_members
    ADD CONSTRAINT uq_business_members_business_member_id UNIQUE (business_id, id);

CREATE TABLE business_automation_rules (
    id BIGSERIAL PRIMARY KEY,
    business_id BIGINT NOT NULL REFERENCES business_accounts(id) ON DELETE CASCADE,
    trigger_event_type VARCHAR(40) NOT NULL
        CHECK (trigger_event_type IN ('geofence.entered', 'geofence.exited',
                                      'tracking.overspeed', 'job.assigned',
                                      'job.status_changed', 'vehicle.inspection_failed')),
    enabled BOOLEAN NOT NULL DEFAULT TRUE,
    recipient_roles VARCHAR(30)[] NOT NULL
        DEFAULT ARRAY['owner', 'administrator', 'fleet_manager']::VARCHAR(30)[],
    created_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT uq_business_automation_trigger UNIQUE (business_id, trigger_event_type),
    CONSTRAINT ck_business_automation_recipient_roles
        CHECK (recipient_roles <@ ARRAY['owner', 'administrator', 'fleet_manager',
                                        'employee', 'viewer']::VARCHAR(30)[])
);

CREATE TABLE business_notifications (
    id BIGSERIAL PRIMARY KEY,
    business_id BIGINT NOT NULL,
    recipient_member_id BIGINT NOT NULL,
    trigger_event_type VARCHAR(40) NOT NULL,
    title VARCHAR(160) NOT NULL,
    body VARCHAR(500) NOT NULL,
    entity_type VARCHAR(40),
    entity_id BIGINT,
    source_key VARCHAR(160) NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    read_at TIMESTAMPTZ,
    CONSTRAINT fk_business_notification_member_same_business
        FOREIGN KEY (business_id, recipient_member_id)
        REFERENCES business_members (business_id, id) ON DELETE CASCADE,
    CONSTRAINT uq_business_notification_idempotency
        UNIQUE (business_id, recipient_member_id, source_key)
);

CREATE INDEX ix_business_notifications_inbox
    ON business_notifications (business_id, recipient_member_id, created_at DESC, id DESC);

CREATE INDEX ix_business_notifications_unread
    ON business_notifications (business_id, recipient_member_id, created_at DESC)
    WHERE read_at IS NULL;

CREATE INDEX ix_business_automation_rules_enabled
    ON business_automation_rules (business_id, enabled, trigger_event_type);

-- Add optional company-configured overspeed events.
-- Speed telemetry is already part of business_device_locations; no new sensor feed is required.

ALTER TABLE business_tracking_events
    ALTER COLUMN geofence_id DROP NOT NULL,
    DROP CONSTRAINT business_tracking_events_event_type_check,
    ADD CONSTRAINT ck_business_tracking_event_type
        CHECK (event_type IN ('geofence.entered', 'geofence.exited', 'tracking.overspeed'));

CREATE TABLE business_tracking_settings (
    business_id BIGINT PRIMARY KEY REFERENCES business_accounts(id) ON DELETE CASCADE,
    speed_limit_kph NUMERIC(6,2)
        CHECK (speed_limit_kph IS NULL OR speed_limit_kph BETWEEN 10 AND 250),
    overspeed_cooldown_seconds INTEGER NOT NULL DEFAULT 300
        CHECK (overspeed_cooldown_seconds BETWEEN 60 AND 3600),
    updated_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
);

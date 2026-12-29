-- Additive Phase 2 business geofence and tracking-event schema.
-- Requires Phase 1 composite business/device keys and existing telemetry tables.

ALTER TABLE business_devices
    ADD CONSTRAINT uq_business_devices_business_device_id UNIQUE (business_id, id);

ALTER TABLE business_device_locations
    ADD CONSTRAINT uq_business_device_locations_device_location UNIQUE (business_device_id, id);

CREATE TABLE business_geofences (
    id BIGSERIAL PRIMARY KEY,
    business_id BIGINT NOT NULL REFERENCES business_accounts(id) ON DELETE CASCADE,
    name VARCHAR(120) NOT NULL,
    description VARCHAR(500),
    center_latitude DOUBLE PRECISION NOT NULL CHECK (center_latitude BETWEEN -90 AND 90),
    center_longitude DOUBLE PRECISION NOT NULL CHECK (center_longitude BETWEEN -180 AND 180),
    radius_m INTEGER NOT NULL CHECK (radius_m BETWEEN 25 AND 100000),
    status VARCHAR(16) NOT NULL DEFAULT 'active'
        CHECK (status IN ('active', 'inactive')),
    created_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT uq_business_geofences_business_id_id UNIQUE (business_id, id)
);

CREATE INDEX ix_business_geofences_active
    ON business_geofences (business_id, status, id);

CREATE TABLE business_geofence_device_state (
    business_id BIGINT NOT NULL,
    geofence_id BIGINT NOT NULL,
    business_device_id BIGINT NOT NULL,
    is_inside BOOLEAN NOT NULL,
    last_recorded_at TIMESTAMPTZ NOT NULL,
    last_location_id BIGINT,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (geofence_id, business_device_id),
    CONSTRAINT fk_geofence_state_fence_same_business
        FOREIGN KEY (business_id, geofence_id)
        REFERENCES business_geofences (business_id, id) ON DELETE CASCADE,
    CONSTRAINT fk_geofence_state_device_same_business
        FOREIGN KEY (business_id, business_device_id)
        REFERENCES business_devices (business_id, id) ON DELETE CASCADE,
    CONSTRAINT fk_geofence_state_location_same_device
        FOREIGN KEY (business_device_id, last_location_id)
        REFERENCES business_device_locations (business_device_id, id)
        ON DELETE SET NULL (last_location_id)
);

CREATE TABLE business_tracking_events (
    id BIGSERIAL PRIMARY KEY,
    business_id BIGINT NOT NULL,
    geofence_id BIGINT NOT NULL,
    business_device_id BIGINT NOT NULL,
    vehicle_id BIGINT,
    event_type VARCHAR(32) NOT NULL
        CHECK (event_type IN ('geofence.entered', 'geofence.exited')),
    occurred_at TIMESTAMPTZ NOT NULL,
    location_id BIGINT,
    details JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT fk_tracking_event_fence_same_business
        FOREIGN KEY (business_id, geofence_id)
        REFERENCES business_geofences (business_id, id) ON DELETE RESTRICT,
    CONSTRAINT fk_tracking_event_device_same_business
        FOREIGN KEY (business_id, business_device_id)
        REFERENCES business_devices (business_id, id) ON DELETE RESTRICT,
    CONSTRAINT fk_tracking_event_vehicle_same_business
        FOREIGN KEY (business_id, vehicle_id)
        REFERENCES business_vehicles (business_id, id) ON DELETE SET NULL (vehicle_id),
    CONSTRAINT fk_tracking_event_location_same_device
        FOREIGN KEY (business_device_id, location_id)
        REFERENCES business_device_locations (business_device_id, id)
        ON DELETE SET NULL (location_id)
);

CREATE INDEX ix_business_tracking_events_recent
    ON business_tracking_events (business_id, occurred_at DESC, id DESC);

CREATE INDEX ix_business_tracking_events_device
    ON business_tracking_events (business_id, business_device_id, occurred_at DESC);

CREATE INDEX ix_business_tracking_events_geofence
    ON business_tracking_events (business_id, geofence_id, occurred_at DESC);

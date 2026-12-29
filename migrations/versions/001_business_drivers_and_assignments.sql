-- Additive Phase 1 business driver and assignment schema.
-- Prerequisite: the existing business foundation tables are present.
-- This migration deliberately does not alter individual-user tables.

ALTER TABLE business_members
    ADD CONSTRAINT uq_business_members_business_id_id UNIQUE (business_id, id);

ALTER TABLE business_vehicles
    ADD CONSTRAINT uq_business_vehicles_business_id_id UNIQUE (business_id, id);

-- Existing device references must remain within the owning business.
DO $$
BEGIN
    IF EXISTS (
        SELECT 1 FROM business_devices d
        JOIN business_vehicles v ON v.id = d.vehicle_id
        WHERE d.vehicle_id IS NOT NULL AND d.business_id <> v.business_id
    ) THEN
        RAISE EXCEPTION 'Cannot migrate: business device references a vehicle owned by another business.';
    END IF;
    IF EXISTS (
        SELECT 1 FROM business_devices d
        JOIN business_members m ON m.id = d.assigned_member_id
        WHERE d.assigned_member_id IS NOT NULL AND d.business_id <> m.business_id
    ) THEN
        RAISE EXCEPTION 'Cannot migrate: business device is assigned to a member of another business.';
    END IF;
END $$;

ALTER TABLE business_devices
    ADD CONSTRAINT uq_business_devices_business_id_id UNIQUE (business_id, id);

ALTER TABLE business_devices
    DROP CONSTRAINT business_devices_vehicle_id_fkey,
    DROP CONSTRAINT business_devices_assigned_member_id_fkey,
    ADD CONSTRAINT fk_business_device_vehicle_same_business
        FOREIGN KEY (business_id, vehicle_id)
        REFERENCES business_vehicles (business_id, id)
        ON DELETE SET NULL (vehicle_id),
    ADD CONSTRAINT fk_business_device_member_same_business
        FOREIGN KEY (business_id, assigned_member_id)
        REFERENCES business_members (business_id, id)
        ON DELETE SET NULL (assigned_member_id);

CREATE TABLE business_drivers (
    id BIGSERIAL PRIMARY KEY,
    business_id BIGINT NOT NULL REFERENCES business_accounts(id) ON DELETE CASCADE,
    member_id BIGINT,
    full_name VARCHAR(160) NOT NULL,
    phone VARCHAR(40),
    license_number VARCHAR(80),
    license_expiry DATE,
    status VARCHAR(20) NOT NULL DEFAULT 'active'
        CHECK (status IN ('active', 'inactive', 'suspended')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT uq_business_drivers_business_id_id UNIQUE (business_id, id),
    CONSTRAINT fk_business_driver_member_same_business
        FOREIGN KEY (business_id, member_id)
        REFERENCES business_members (business_id, id)
        ON DELETE SET NULL (member_id)
);

CREATE UNIQUE INDEX uq_business_driver_license
    ON business_drivers (business_id, UPPER(license_number))
    WHERE license_number IS NOT NULL;

CREATE INDEX ix_business_drivers_business_status
    ON business_drivers (business_id, status, full_name);

CREATE TABLE business_vehicle_assignments (
    id BIGSERIAL PRIMARY KEY,
    business_id BIGINT NOT NULL REFERENCES business_accounts(id) ON DELETE CASCADE,
    vehicle_id BIGINT NOT NULL,
    driver_id BIGINT NOT NULL,
    assigned_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    ended_at TIMESTAMPTZ,
    assigned_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
    CONSTRAINT ck_business_assignment_dates
        CHECK (ended_at IS NULL OR ended_at >= assigned_at),
    CONSTRAINT fk_assignment_vehicle_same_business
        FOREIGN KEY (business_id, vehicle_id)
        REFERENCES business_vehicles (business_id, id)
        ON DELETE CASCADE,
    CONSTRAINT fk_assignment_driver_same_business
        FOREIGN KEY (business_id, driver_id)
        REFERENCES business_drivers (business_id, id)
        ON DELETE CASCADE
);

CREATE UNIQUE INDEX uq_business_assignment_active_vehicle
    ON business_vehicle_assignments (business_id, vehicle_id)
    WHERE ended_at IS NULL;

CREATE UNIQUE INDEX uq_business_assignment_active_driver
    ON business_vehicle_assignments (business_id, driver_id)
    WHERE ended_at IS NULL;

CREATE INDEX ix_business_assignment_history
    ON business_vehicle_assignments (business_id, vehicle_id, assigned_at DESC);

CREATE INDEX ix_business_assignment_driver_history
    ON business_vehicle_assignments (business_id, driver_id, assigned_at DESC);

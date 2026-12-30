-- Additive Phase 3 dispatch/job management schema.
-- All relationships are constrained to the same business.

CREATE TABLE business_jobs (
    id BIGSERIAL PRIMARY KEY,
    business_id BIGINT NOT NULL REFERENCES business_accounts(id) ON DELETE CASCADE,
    job_number VARCHAR(40) NOT NULL,
    title VARCHAR(160) NOT NULL,
    description TEXT,
    customer_name VARCHAR(160),
    customer_phone VARCHAR(40),
    pickup_address VARCHAR(500),
    pickup_latitude DOUBLE PRECISION CHECK (pickup_latitude BETWEEN -90 AND 90),
    pickup_longitude DOUBLE PRECISION CHECK (pickup_longitude BETWEEN -180 AND 180),
    destination_address VARCHAR(500),
    destination_latitude DOUBLE PRECISION CHECK (destination_latitude BETWEEN -90 AND 90),
    destination_longitude DOUBLE PRECISION CHECK (destination_longitude BETWEEN -180 AND 180),
    scheduled_start_at TIMESTAMPTZ,
    scheduled_end_at TIMESTAMPTZ,
    priority VARCHAR(16) NOT NULL DEFAULT 'normal'
        CHECK (priority IN ('low', 'normal', 'high', 'urgent')),
    status VARCHAR(16) NOT NULL DEFAULT 'draft'
        CHECK (status IN ('draft', 'scheduled', 'assigned', 'accepted',
                          'in_progress', 'completed', 'cancelled')),
    cancellation_reason VARCHAR(500),
    created_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
    completed_at TIMESTAMPTZ,
    cancelled_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT uq_business_jobs_business_id_id UNIQUE (business_id, id),
    CONSTRAINT uq_business_jobs_number UNIQUE (business_id, job_number),
    CONSTRAINT ck_business_job_schedule
        CHECK (scheduled_end_at IS NULL OR scheduled_start_at IS NULL
               OR scheduled_end_at >= scheduled_start_at)
);

CREATE INDEX ix_business_jobs_status_schedule
    ON business_jobs (business_id, status, scheduled_start_at, id DESC);

CREATE TABLE business_job_assignments (
    id BIGSERIAL PRIMARY KEY,
    business_id BIGINT NOT NULL,
    job_id BIGINT NOT NULL,
    driver_id BIGINT NOT NULL,
    vehicle_id BIGINT NOT NULL,
    assigned_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    ended_at TIMESTAMPTZ,
    assigned_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
    ended_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
    CONSTRAINT ck_business_job_assignment_dates
        CHECK (ended_at IS NULL OR ended_at >= assigned_at),
    CONSTRAINT fk_job_assignment_job_same_business
        FOREIGN KEY (business_id, job_id)
        REFERENCES business_jobs (business_id, id) ON DELETE CASCADE,
    CONSTRAINT fk_job_assignment_driver_same_business
        FOREIGN KEY (business_id, driver_id)
        REFERENCES business_drivers (business_id, id) ON DELETE RESTRICT,
    CONSTRAINT fk_job_assignment_vehicle_same_business
        FOREIGN KEY (business_id, vehicle_id)
        REFERENCES business_vehicles (business_id, id) ON DELETE RESTRICT
);

CREATE UNIQUE INDEX uq_business_job_active_assignment
    ON business_job_assignments (business_id, job_id)
    WHERE ended_at IS NULL;

CREATE UNIQUE INDEX uq_business_job_active_driver
    ON business_job_assignments (business_id, driver_id)
    WHERE ended_at IS NULL;

CREATE UNIQUE INDEX uq_business_job_active_vehicle
    ON business_job_assignments (business_id, vehicle_id)
    WHERE ended_at IS NULL;

CREATE INDEX ix_business_job_assignment_history
    ON business_job_assignments (business_id, job_id, assigned_at DESC);

CREATE TABLE business_job_events (
    id BIGSERIAL PRIMARY KEY,
    business_id BIGINT NOT NULL,
    job_id BIGINT NOT NULL,
    actor_user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    event_type VARCHAR(40) NOT NULL,
    from_status VARCHAR(16),
    to_status VARCHAR(16),
    details JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT fk_business_job_event_job_same_business
        FOREIGN KEY (business_id, job_id)
        REFERENCES business_jobs (business_id, id) ON DELETE CASCADE
);

CREATE INDEX ix_business_job_events_history
    ON business_job_events (business_id, job_id, created_at DESC, id DESC);

-- Additive Phase 4 vehicle maintenance, inspections, and expense ledger.

CREATE TABLE business_vehicle_maintenance (
    id BIGSERIAL PRIMARY KEY,
    business_id BIGINT NOT NULL,
    vehicle_id BIGINT NOT NULL,
    service_category VARCHAR(32) NOT NULL
        CHECK (service_category IN ('scheduled_service', 'repair', 'tyres',
                                    'battery', 'inspection_followup', 'other')),
    description VARCHAR(2000) NOT NULL,
    service_provider VARCHAR(160),
    service_date DATE NOT NULL,
    odometer_km NUMERIC(12,1) CHECK (odometer_km IS NULL OR odometer_km >= 0),
    next_due_date DATE,
    next_due_odometer_km NUMERIC(12,1)
        CHECK (next_due_odometer_km IS NULL OR next_due_odometer_km >= 0),
    cost NUMERIC(12,2) CHECK (cost IS NULL OR cost > 0),
    currency_code CHAR(3),
    reference VARCHAR(100),
    created_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT fk_maintenance_vehicle_same_business
        FOREIGN KEY (business_id, vehicle_id)
        REFERENCES business_vehicles (business_id, id) ON DELETE RESTRICT,
    CONSTRAINT ck_maintenance_currency
        CHECK ((cost IS NULL AND currency_code IS NULL)
            OR (cost IS NOT NULL AND currency_code ~ '^[A-Z]{3}$')),
    CONSTRAINT ck_maintenance_due_date
        CHECK (next_due_date IS NULL OR next_due_date >= service_date)
);

CREATE INDEX ix_business_maintenance_vehicle_date
    ON business_vehicle_maintenance (business_id, vehicle_id, service_date DESC, id DESC);

CREATE INDEX ix_business_maintenance_due_date
    ON business_vehicle_maintenance (business_id, next_due_date)
    WHERE next_due_date IS NOT NULL;

CREATE TABLE business_vehicle_inspections (
    id BIGSERIAL PRIMARY KEY,
    business_id BIGINT NOT NULL,
    vehicle_id BIGINT NOT NULL,
    driver_id BIGINT,
    inspected_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    odometer_km NUMERIC(12,1) CHECK (odometer_km IS NULL OR odometer_km >= 0),
    result VARCHAR(8) NOT NULL CHECK (result IN ('pass', 'fail')),
    checklist JSONB NOT NULL DEFAULT '[]'::jsonb
        CHECK (jsonb_typeof(checklist) = 'array'),
    notes VARCHAR(2000),
    follow_up_required BOOLEAN NOT NULL DEFAULT FALSE,
    created_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT fk_inspection_vehicle_same_business
        FOREIGN KEY (business_id, vehicle_id)
        REFERENCES business_vehicles (business_id, id) ON DELETE RESTRICT,
    CONSTRAINT fk_inspection_driver_same_business
        FOREIGN KEY (business_id, driver_id)
        REFERENCES business_drivers (business_id, id) ON DELETE SET NULL (driver_id),
    CONSTRAINT ck_inspection_follow_up
        CHECK (result <> 'fail' OR follow_up_required = TRUE)
);

CREATE INDEX ix_business_inspections_vehicle_date
    ON business_vehicle_inspections (business_id, vehicle_id, inspected_at DESC, id DESC);

CREATE INDEX ix_business_inspections_follow_up
    ON business_vehicle_inspections (business_id, follow_up_required, inspected_at DESC)
    WHERE follow_up_required = TRUE;

CREATE TABLE business_vehicle_expenses (
    id BIGSERIAL PRIMARY KEY,
    business_id BIGINT NOT NULL REFERENCES business_accounts(id) ON DELETE CASCADE,
    vehicle_id BIGINT,
    driver_id BIGINT,
    category VARCHAR(24) NOT NULL
        CHECK (category IN ('fuel', 'tolls_parking', 'repairs_maintenance',
                            'insurance_licensing', 'cleaning', 'other')),
    expense_date DATE NOT NULL,
    vendor VARCHAR(160),
    amount NUMERIC(12,2) NOT NULL CHECK (amount > 0),
    currency_code CHAR(3) NOT NULL CHECK (currency_code ~ '^[A-Z]{3}$'),
    reference VARCHAR(100),
    notes VARCHAR(2000),
    fuel_litres NUMERIC(10,2) CHECK (fuel_litres IS NULL OR fuel_litres > 0),
    fuel_unit_price NUMERIC(12,4) CHECK (fuel_unit_price IS NULL OR fuel_unit_price > 0),
    odometer_km NUMERIC(12,1) CHECK (odometer_km IS NULL OR odometer_km >= 0),
    created_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT fk_expense_vehicle_same_business
        FOREIGN KEY (business_id, vehicle_id)
        REFERENCES business_vehicles (business_id, id) ON DELETE RESTRICT,
    CONSTRAINT fk_expense_driver_same_business
        FOREIGN KEY (business_id, driver_id)
        REFERENCES business_drivers (business_id, id) ON DELETE SET NULL (driver_id),
    CONSTRAINT ck_expense_fuel_fields
        CHECK ((category = 'fuel' AND fuel_litres IS NOT NULL AND fuel_unit_price IS NOT NULL)
            OR (category <> 'fuel' AND fuel_litres IS NULL AND fuel_unit_price IS NULL))
);

CREATE INDEX ix_business_expenses_vehicle_date
    ON business_vehicle_expenses (business_id, vehicle_id, expense_date DESC, id DESC);

CREATE INDEX ix_business_expenses_date
    ON business_vehicle_expenses (business_id, expense_date DESC, id DESC);

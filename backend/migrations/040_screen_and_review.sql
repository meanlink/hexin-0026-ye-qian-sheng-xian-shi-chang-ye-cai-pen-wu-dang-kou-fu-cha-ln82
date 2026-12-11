CREATE TABLE shift_screens (
    shift_id bigint PRIMARY KEY REFERENCES patrol_shifts(id),
    job_id bigint NOT NULL UNIQUE REFERENCES jobs(id),
    reference_ids bigint[] NOT NULL CHECK (cardinality(reference_ids) >= 24),
    scored_count integer CHECK (scored_count >= 0),
    excluded_count integer CHECK (excluded_count >= 0),
    outlier_count integer CHECK (outlier_count >= 0)
);

CREATE TABLE spray_followups (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    reading_id bigint NOT NULL UNIQUE REFERENCES patrol_readings(id),
    state text NOT NULL DEFAULT 'open' CHECK (state IN ('open', 'claimed', 'resolved')),
    claimed_by bigint REFERENCES users(id),
    outcome text CHECK (outcome IN ('probe_drift', 'nozzle_cleaned', 'normal_on_site')),
    resolution_note text,
    meter_rh double precision CHECK (meter_rh BETWEEN 1 AND 100),
    probe_rh double precision CHECK (probe_rh BETWEEN 1 AND 100),
    resolved_at timestamptz,
    CHECK ((state = 'open') = (claimed_by IS NULL)),
    CHECK ((state = 'resolved') = (outcome IS NOT NULL AND resolution_note IS NOT NULL AND resolved_at IS NOT NULL)),
    CHECK ((meter_rh IS NULL) = (probe_rh IS NULL)),
    CHECK ((outcome IS NOT DISTINCT FROM 'probe_drift') = (meter_rh IS NOT NULL)),
    CHECK (meter_rh IS NULL OR abs(meter_rh - probe_rh) <= 3)
);

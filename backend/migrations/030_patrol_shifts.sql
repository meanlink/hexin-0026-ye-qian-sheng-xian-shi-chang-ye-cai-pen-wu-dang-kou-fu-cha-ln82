CREATE TABLE patrol_shifts (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    zone_id bigint NOT NULL REFERENCES spray_zones(id),
    shift_code text NOT NULL UNIQUE,
    starts_at timestamptz NOT NULL,
    ends_at timestamptz NOT NULL CHECK (ends_at > starts_at),
    state text NOT NULL DEFAULT 'collecting' CHECK (state IN ('collecting', 'screening', 'review', 'closed')),
    closed_by bigint REFERENCES users(id),
    closed_at timestamptz,
    CHECK ((state = 'closed') = (closed_by IS NOT NULL AND closed_at IS NOT NULL))
);
CREATE INDEX patrol_shifts_by_zone ON patrol_shifts(zone_id, starts_at);

CREATE TABLE patrol_readings (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    shift_id bigint NOT NULL REFERENCES patrol_shifts(id),
    captured_at timestamptz NOT NULL,
    temp_c double precision NOT NULL CHECK (temp_c BETWEEN -10 AND 45),
    relative_humidity double precision NOT NULL CHECK (relative_humidity BETWEEN 1 AND 100),
    pressure_kpa double precision NOT NULL CHECK (pressure_kpa BETWEEN 0 AND 600),
    disposition text NOT NULL DEFAULT 'pending'
        CHECK (disposition IN ('pending', 'wash_excluded', 'normal', 'outlier')),
    wash_id bigint REFERENCES wash_windows(id),
    model_margin double precision,
    CHECK ((disposition = 'wash_excluded') = (wash_id IS NOT NULL)),
    CHECK ((disposition IN ('normal','outlier')) = (model_margin IS NOT NULL)),
    UNIQUE (shift_id, captured_at)
);

CREATE TABLE wash_windows (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    zone_id bigint NOT NULL REFERENCES spray_zones(id),
    starts_at timestamptz NOT NULL,
    ends_at timestamptz NOT NULL CHECK (ends_at > starts_at),
    reason text NOT NULL,
    UNIQUE (zone_id, starts_at)
);
CREATE INDEX wash_windows_by_zone_and_time ON wash_windows(zone_id, starts_at, ends_at);

CREATE TABLE reference_samples (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    zone_id bigint NOT NULL REFERENCES spray_zones(id),
    captured_at timestamptz NOT NULL,
    temp_c double precision NOT NULL CHECK (temp_c BETWEEN -10 AND 45),
    relative_humidity double precision NOT NULL CHECK (relative_humidity BETWEEN 1 AND 100),
    pressure_kpa double precision NOT NULL CHECK (pressure_kpa BETWEEN 0 AND 600),
    UNIQUE (zone_id, captured_at)
);

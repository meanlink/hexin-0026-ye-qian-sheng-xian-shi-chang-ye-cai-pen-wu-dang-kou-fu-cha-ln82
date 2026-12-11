CREATE TABLE spray_zones (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    code text NOT NULL UNIQUE,
    stall_group text NOT NULL,
    target_pressure_kpa double precision NOT NULL CHECK (target_pressure_kpa BETWEEN 40 AND 500)
);

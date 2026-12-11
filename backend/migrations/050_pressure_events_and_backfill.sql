-- 压力事件筛查与冲洗补登
-- 同一班次最多保留两个可领取的复查名额：
--   1) 断压（压力归零）永远入选；
--   2) 其余名额按压降的深度×时长排序，给最严重的一处。
-- 事后补登的冲洗窗口会撤回尚未领取的复查、补发替补单，并用回执键保证幂等。

-- 040 中的匿名 CHECK 由 PostgreSQL 自动命名，按定义定位后删除。
DO $$
DECLARE
    constraint_record record;
BEGIN
    FOR constraint_record IN
        SELECT conname
        FROM pg_constraint
        WHERE conrelid = 'patrol_readings'::regclass
          AND contype = 'c'
          AND (
              pg_get_constraintdef(oid) LIKE '%wash_excluded%wash_id%'
              OR pg_get_constraintdef(oid) LIKE '%model_margin IS NOT NULL%'
          )
    LOOP
        EXECUTE format('ALTER TABLE patrol_readings DROP CONSTRAINT %I', constraint_record.conname);
    END LOOP;

    FOR constraint_record IN
        SELECT conname
        FROM pg_constraint
        WHERE conrelid = 'spray_followups'::regclass
          AND contype = 'c'
          AND (
              pg_get_constraintdef(oid) LIKE '%state = ''open''%claimed_by%'
              OR pg_get_constraintdef(oid) LIKE '%state = ''resolved''%outcome%'
          )
    LOOP
        EXECUTE format('ALTER TABLE spray_followups DROP CONSTRAINT %I', constraint_record.conname);
    END LOOP;
END $$;

ALTER TABLE patrol_readings
    DROP CONSTRAINT IF EXISTS patrol_readings_disposition_check;
ALTER TABLE patrol_readings
    ADD CONSTRAINT patrol_readings_disposition_check
    CHECK (disposition IN ('pending', 'wash_excluded', 'normal', 'outlier',
                           'pressure_cutoff', 'pressure_dip'));

-- 只有冲洗排除的读数挂冲洗窗口；其他处置不得挂。
ALTER TABLE patrol_readings DROP CONSTRAINT IF EXISTS patrol_readings_wash_check;
ALTER TABLE patrol_readings ADD CONSTRAINT patrol_readings_wash_check
    CHECK ((disposition = 'wash_excluded') = (wash_id IS NOT NULL));

-- 待筛与冲洗排除的读数没有模型边际；其余处置都必须有。
ALTER TABLE patrol_readings DROP CONSTRAINT IF EXISTS patrol_readings_margin_check;
ALTER TABLE patrol_readings ADD CONSTRAINT patrol_readings_margin_check
    CHECK (model_margin IS NULL OR disposition NOT IN ('pending', 'wash_excluded'));

ALTER TABLE spray_followups
    ADD COLUMN IF NOT EXISTS event_kind text
        CHECK (event_kind IS NULL OR event_kind IN ('cutoff', 'dip', 'model')),
    ADD COLUMN IF NOT EXISTS severity double precision,
    ADD COLUMN IF NOT EXISTS state_reason text
        CHECK (state_reason IS NULL OR state_reason IN ('screen', 'wash_backfill')),
    ADD COLUMN IF NOT EXISTS wash_id bigint REFERENCES wash_windows(id),
    ADD COLUMN IF NOT EXISTS superseded_by bigint REFERENCES spray_followups(id);

ALTER TABLE spray_followups
    DROP CONSTRAINT IF EXISTS spray_followups_state_check;
ALTER TABLE spray_followups
    ADD CONSTRAINT spray_followups_state_check
    CHECK (state IN ('open', 'claimed', 'resolved', 'withdrawn'));

-- 只有已领取/已办结的单据有领单人；开放单与撤单单没有。
ALTER TABLE spray_followups DROP CONSTRAINT IF EXISTS spray_followups_owner_check;
ALTER TABLE spray_followups ADD CONSTRAINT spray_followups_owner_check
    CHECK ((state IN ('claimed', 'resolved')) = (claimed_by IS NOT NULL));

-- 办结必须同时有结论、说明和时间。
ALTER TABLE spray_followups DROP CONSTRAINT IF EXISTS spray_followups_resolved_check;
ALTER TABLE spray_followups ADD CONSTRAINT spray_followups_resolved_check
    CHECK (
        (state = 'resolved') =
        (outcome IS NOT NULL AND resolution_note IS NOT NULL AND resolved_at IS NOT NULL)
    );

-- 撤单必须记录撤单原因与冲洗窗口（替补单同样可挂冲洗窗口，但状态为 open）。
ALTER TABLE spray_followups DROP CONSTRAINT IF EXISTS spray_followups_withdrawn_check;
ALTER TABLE spray_followups ADD CONSTRAINT spray_followups_withdrawn_check
    CHECK (
        state <> 'withdrawn'
        OR (state_reason = 'wash_backfill' AND wash_id IS NOT NULL)
    );

-- 撤单记录要保留同一读数的历史，旧的全表唯一约束改为只约束在场单据。
ALTER TABLE spray_followups DROP CONSTRAINT IF EXISTS spray_followups_reading_id_key;
DROP INDEX IF EXISTS spray_followups_reading_active_ux;
CREATE UNIQUE INDEX spray_followups_reading_active_ux
    ON spray_followups(reading_id) WHERE state <> 'withdrawn';

CREATE TABLE wash_backfill_receipts (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    shift_id bigint NOT NULL REFERENCES patrol_shifts(id),
    wash_id bigint NOT NULL REFERENCES wash_windows(id),
    receipt_key text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (shift_id, receipt_key)
);

CREATE INDEX patrol_readings_shift_disposition ON patrol_readings(shift_id, disposition)
    WHERE disposition IN ('pressure_cutoff', 'pressure_dip');

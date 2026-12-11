from datetime import datetime, timedelta, timezone

SHIFT_DATE = datetime(2026, 11, 29, 0, 0, tzinfo=timezone.utc)


def seed(conn):
    zone = conn.execute(
        "INSERT INTO spray_zones(code,stall_group,target_pressure_kpa) "
        "VALUES ('W3-LEAF','西三巷 31–36 号叶菜摊',180) ON CONFLICT DO NOTHING RETURNING id",
    ).fetchone()
    if zone is None:
        return
    zone_id = zone["id"]
    start = SHIFT_DATE - timedelta(days=1)
    reference = [
        (zone_id, start + timedelta(minutes=12*i), 18.0 + 0.3*(i%7), 79 + i%9, 170 + (5*i)%23)
        for i in range(36)
    ]
    with conn.cursor() as batch:
        batch.executemany(
            "INSERT INTO reference_samples(zone_id,captured_at,temp_c,relative_humidity,pressure_kpa) "
            "VALUES (%s,%s,%s,%s,%s)",
            reference,
        )
    conn.execute(
        "INSERT INTO wash_windows(zone_id,starts_at,ends_at,reason) VALUES (%s,%s,%s,'西三巷开市前地面冲洗')",
        (zone_id, SHIFT_DATE + timedelta(minutes=12), SHIFT_DATE + timedelta(minutes=22)),
    )
    conn.execute(
        "INSERT INTO patrol_shifts(zone_id,shift_code,starts_at,ends_at) VALUES (%s,'W3-AM-1129',%s,%s)",
        (zone_id, SHIFT_DATE, SHIFT_DATE + timedelta(hours=4)),
    )

import json
import urllib.request
from datetime import datetime, timedelta, timezone

BASE = "http://127.0.0.1:18099"
T0 = datetime(2026, 12, 11, 8, 0, tzinfo=timezone.utc)


def call(method, path, token=None, body=None):
    data = None if body is None else json.dumps(body).encode()
    req = urllib.request.Request(BASE + path, data=data, method=method)
    req.add_header("Content-Type", "application/json")
    if token:
        req.add_header("Authorization", "Bearer " + token)
    try:
        with urllib.request.urlopen(req) as resp:
            return resp.status, json.loads(resp.read().decode() or "null")
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read().decode())


import psycopg
from core.config import DATABASE_URL
from core.passwords import encode_password

with psycopg.connect(DATABASE_URL, autocommit=True) as db:
    db.execute("TRUNCATE spray_followups, shift_screens, patrol_readings, patrol_shifts, "
               "wash_backfill_receipts, wash_windows, reference_samples, spray_zones, jobs, "
               "audit_events, users RESTART IDENTITY CASCADE")
    db.execute("INSERT INTO users(username,password,role) VALUES ('operator',%s,'operator')",
               (encode_password("operator-pw"),))

status, payload = call("POST", "/auth/login", body={"username": "operator", "password": "operator-pw"})
assert status == 200, payload
token = payload["access_token"]

status, zone = call("POST", "/zones", token, {
    "code": "W3-HTTP", "stall_group": "HTTP 冒烟摊", "target_pressure_kpa": 180,
})
# admin only -> expect 403 for operator
assert status == 403, status
print("operator cannot register zone (403): ok")

# Seed zone directly, then use operator endpoints.
with psycopg.connect(DATABASE_URL, autocommit=True) as db:
    zid = db.execute("INSERT INTO spray_zones(code,stall_group,target_pressure_kpa) "
                     "VALUES ('W3-HTTP','HTTP 冒烟摊',180) RETURNING id").fetchone()[0]

# References: 40 sparse warm-dry rows (enough with extra dense rows).
refs = []
for i in range(40):
    refs.append({"captured_at": (T0 - timedelta(hours=4) + timedelta(minutes=i)).isoformat(),
                 "temp_c": 26.0 + (i % 5) * 0.4,
                 "relative_humidity": 58 + (i % 9), "pressure_kpa": 182.0})
for i in range(800):
    refs.append({"captured_at": (T0 - timedelta(hours=8) + timedelta(seconds=3 * i)).isoformat(),
                 "temp_c": 15.0 + (i % 6) * 0.3,
                 "relative_humidity": 78 + (i % 8), "pressure_kpa": 178.0})
status, res = call("POST", f"/zones/{zid}/reference", token, {"samples": refs[:500]})
assert status == 201, res
status, res = call("POST", f"/zones/{zid}/reference", token, {"samples": refs[500:]})
assert status == 201, res

status, shift = call("POST", f"/zones/{zid}/shifts", token, {
    "shift_code": "W3-HTTP-SHIFT", "starts_at": T0.isoformat(),
    "ends_at": (T0 + timedelta(hours=4)).isoformat(),
})
assert status == 201, shift
sid = shift["id"]

# Patrol readings: normal grid plus the three pressure events.
used = set()
anomalies = {60: [0, 0, 0], 300: [70], 600: [145] * 6}
for sec, vals in anomalies.items():
    for i in range(len(vals)):
        used.add(sec + i)
batch = []
for sec in range(0, 1990 * 3, 3):
    if sec not in used:
        batch.append({"captured_at": (T0 + timedelta(seconds=sec)).isoformat(),
                      "temp_c": 22.0, "relative_humidity": 65.0, "pressure_kpa": 180.0})
extra = 0
while len(batch) < 1990:
    cand = 1990 * 3 + extra * 3
    if cand not in used:
        batch.append({"captured_at": (T0 + timedelta(seconds=cand)).isoformat(),
                      "temp_c": 22.0, "relative_humidity": 65.0, "pressure_kpa": 180.0})
    extra += 1
for sec, vals in anomalies.items():
    for i, p in enumerate(vals):
        batch.append({"captured_at": (T0 + timedelta(seconds=sec + i)).isoformat(),
                      "temp_c": 22.0, "relative_humidity": 65.0, "pressure_kpa": p})
for i in range(0, len(batch), 500):
    status, res = call("POST", f"/shifts/{sid}/readings", token, {"samples": batch[i:i + 500]})
    assert status == 201, res

status, screen = call("POST", f"/shifts/{sid}/screen", token)
assert status == 202, screen
job_id = screen["job_id"]

# No worker in this process: run the job inline via the same code path.
from core.db import transaction
from domain.tasks import run as run_job
with transaction() as conn:
    job = conn.execute("SELECT payload FROM jobs WHERE id=%s", (job_id,)).fetchone()
    run_job(conn, "screen_mist_shift", job["payload"])

status, followups = call("GET", f"/shifts/{sid}/followups", token)
assert status == 200, followups
active = [f for f in followups if f["state"] != "withdrawn"]
assert len(active) == 2, followups
kinds = sorted(f["event_kind"] for f in active)
assert kinds == ["cutoff", "dip"], kinds
cutoff = next(f for f in active if f["event_kind"] == "cutoff")
dip = next(f for f in active if f["event_kind"] == "dip")
print("screen produced cutoff+dip tickets: ok")

# Claim the cutoff ticket over HTTP.
status, claimed = call("POST", f"/followups/{cutoff['id']}/claim", token)
assert status == 200 and claimed["state"] == "claimed", claimed

# Backfill a wash window covering the unclaimed dip.
status, bf = call("POST", f"/shifts/{sid}/wash-backfills", token, {
    "starts_at": (T0 + timedelta(seconds=599)).isoformat(),
    "ends_at": (T0 + timedelta(seconds=607)).isoformat(),
    "reason": "晚到的地面冲洗补登", "receipt_key": "http-rcpt-0001",
})
assert status == 201, bf
assert bf["withdrawn_followup_ids"] == [dip["id"]]
assert bf["replacement_followup_id"] is not None
replacement_id = bf["replacement_followup_id"]

# Idempotent replay over HTTP.
status, replay = call("POST", f"/shifts/{sid}/wash-backfills", token, {
    "starts_at": (T0 + timedelta(seconds=599)).isoformat(),
    "ends_at": (T0 + timedelta(seconds=607)).isoformat(),
    "reason": "晚到的地面冲洗补登", "receipt_key": "http-rcpt-0001",
})
assert status == 201 and replay["replayed"] is True, replay

# The old ticket id still resolves and exposes the wash period.
status, old = call("GET", f"/followups/{dip['id']}", token)
assert status == 200, old
assert old["state"] == "withdrawn"
assert old["wash_reason"] == "晚到的地面冲洗补登"
assert old["superseded_by"] == replacement_id

# The claimed cutoff ticket is still owned by the operator.
status, cutoff_view = call("GET", f"/followups/{cutoff['id']}", token)
assert cutoff_view["state"] == "claimed" and cutoff_view["claimed_by"] == claimed["claimed_by"]

# Withdrawn ticket cannot be claimed over HTTP.
status, denied = call("POST", f"/followups/{dip['id']}/claim", token)
assert status == 409, denied

# Bad receipt key pattern rejected by validation.
status, bad = call("POST", f"/shifts/{sid}/wash-backfills", token, {
    "starts_at": (T0 + timedelta(seconds=1000)).isoformat(),
    "ends_at": (T0 + timedelta(seconds=1010)).isoformat(),
    "reason": "x", "receipt_key": "bad key!",
})
assert status == 422, bad
print("HTTP smoke flow: all assertions passed")

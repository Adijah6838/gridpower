import asyncio, math, random
from datetime import datetime, timedelta, timezone
from sqlalchemy import text
from app.db import SessionLocal

SRC = [("Solar Farm", "SOLAR"), ("Wind Park", "WIND"), ("Hydro Dam", "HYDRO"),
       ("Gas Plant", "GAS"), ("Nuclear Unit", "NUCLEAR"), ("Biomass Plant", "BIOMASS")]
TYPES = ["RESIDENTIAL"] * 3 + ["COMMERCIAL"] + ["INDUSTRIAL"]
CINS = "INSERT INTO consumption_readings(event_uid,meter_id,region_id,recorded_at,kwh) VALUES(:u,:m,:r,:t,:k) ON CONFLICT DO NOTHING"
GINS = "INSERT INTO generation_readings(event_uid,station_id,region_id,recorded_at,mwh) VALUES(:u,:s,:r,:t,:w) ON CONFLICT DO NOTHING"


def demand_kwh(rng, base, h, dow, ctype):
    daily = 1 + 0.4 * math.sin((h - 8) / 24 * 2 * math.pi) + (0.25 if 17 <= h <= 21 else 0)
    weekly = 0.85 if dow >= 5 else 1.0
    mult = {"RESIDENTIAL": 1.0, "COMMERCIAL": 1.6, "INDUSTRIAL": 3.0}[ctype]
    return max(0.0, base * mult * daily * weekly * rng.uniform(0.92, 1.08) * 100.0)

async def main():
    rng = random.Random(42)
    async with SessionLocal() as db:
        n = (await db.execute(text("SELECT count(*) FROM regions"))).scalar_one()
        if n:
            print("already seeded")
            return
        src_ids = []
        for name, kind in SRC:
            r = await db.execute(text("INSERT INTO energy_sources(name,kind,carbon_g_per_kwh) VALUES(:n,:k,:c) RETURNING id"),
                                 {"n": name, "k": kind, "c": {"GAS": 450, "BIOMASS": 230}.get(kind, 10)})
            src_ids.append(r.scalar_one())
        regions = []
        for i in range(20):
            peak = rng.choice([60, 80, 100, 120, 150])
            r = await db.execute(text("INSERT INTO regions(code,name,lat,lon,peak_capacity_mw,reserve_pct) VALUES(:c,:n,:la,:lo,:p,:r) RETURNING id"),
                                 {"c": f"R{i+1:02d}", "n": f"Region {i+1}", "la": 40 + (i // 5) * 2.0, "lo": -100 + (i % 5) * 2.5, "p": peak, "r": rng.choice([5, 10, 15])})
            regions.append((r.scalar_one(), peak))
        for rid, peak in regions:
            for k in rng.sample(range(6), 2):
                await db.execute(text("INSERT INTO generation_stations(region_id,source_id,name,capacity_mw,status) VALUES(:r,:s,:n,:c,'ONLINE')"),
                                 {"r": rid, "s": src_ids[k], "n": f"{SRC[k][0]} {str(rid)[:4]}", "c": round(peak * rng.uniform(0.4, 0.8), 1)})
            cap = round(peak * rng.uniform(0.5, 1.5), 1)
            await db.execute(text("INSERT INTO storage_units(region_id,name,capacity_mwh,current_mwh,max_charge_mw,max_discharge_mw,min_soc_pct,efficiency) VALUES(:r,:n,:c,:cur,:mc,:md,10,0.9)"),
                             {"r": rid, "n": f"Battery {str(rid)[:4]}", "c": cap, "cur": round(cap * 0.6, 1), "mc": round(peak * 0.2, 1), "md": round(peak * 0.2, 1)})
        for i in range(20):
            for j in ((i + 1) % 20, (i + 5) % 20):
                await db.execute(text("INSERT INTO distribution_connections(from_region_id,to_region_id,capacity_mw,loss_pct) VALUES(:a,:b,:c,2) ON CONFLICT DO NOTHING"),
                                 {"a": regions[i][0], "b": regions[j][0], "c": rng.choice([20, 30, 40])})
        meters = []
        for m in range(100):
            rid = regions[m % 20][0]
            ct = rng.choice(TYPES)
            r = await db.execute(text("INSERT INTO smart_meters(region_id,meter_code,customer_type) VALUES(:r,:c,:t) RETURNING id"),
                                 {"r": rid, "c": f"M{m+1:03d}", "t": ct})
            meters.append((r.scalar_one(), rid, ct, rng.uniform(0.8, 1.2)))
        await db.commit()

        start = datetime(2026, 11, 1, tzinfo=timezone.utc)
        hours = 30 * 24
        rows = []
        for mid, rid, ct, base in meters:
            for h in range(hours):
                t = start + timedelta(hours=h)
                if rng.random() < 0.01:
                    continue
                rows.append({"u": f"seed-{mid}-{h}", "m": mid, "r": rid, "t": t,
                             "k": round(demand_kwh(rng, base, t.hour, t.weekday(), ct), 3)})
                if len(rows) >= 5000:
                    await db.execute(text(CINS), rows)
                    rows = []
        if rows:
            await db.execute(text(CINS), rows)
        await db.commit()

        st = (await db.execute(text("SELECT s.id, s.region_id, s.capacity_mw::float, e.kind FROM generation_stations s JOIN energy_sources e ON e.id=s.source_id"))).all()
        rows = []
        for sid, rid, cap, kind in st:
            for h in range(hours):
                t = start + timedelta(hours=h)
                f = {"SOLAR": max(0, math.sin((t.hour - 6) / 12 * math.pi)), "WIND": rng.uniform(0.2, 0.9)}.get(kind, rng.uniform(0.7, 0.95))
                rows.append({"u": f"seedg-{sid}-{h}", "s": sid, "r": rid, "t": t, "w": round(cap * f, 3)})
                if len(rows) >= 5000:
                    await db.execute(text(GINS), rows)
                    rows = []
        if rows:
            await db.execute(text(GINS), rows)
        await db.commit()
        print("seeded")


asyncio.run(main())
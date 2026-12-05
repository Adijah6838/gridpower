from datetime import datetime, timedelta, timezone
from typing import Optional
from uuid import UUID

from fastapi import APIRouter, Depends
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from ..db import get_db

router = APIRouter(prefix="/api/analytics", tags=["analytics"])

async def get_latest(db: AsyncSession):
    q = await db.execute(text("SELECT max(recorded_at) FROM consumption_readings"))
    latest = q.scalar_one_or_none()
    return latest if latest else datetime.now(timezone.utc)

@router.get("/consumption")
async def consumption(hours: int = 720, region_id: Optional[UUID] = None, db: AsyncSession = Depends(get_db)):
    end = await get_latest(db)
    start = end - timedelta(hours=hours)
    q = await db.execute(text("""
        SELECT r.code, date_trunc('day', c.recorded_at) d, sum(c.kwh)/1000.0 total_mwh
        FROM consumption_readings c JOIN regions r ON r.id=c.region_id
        WHERE c.recorded_at >= :s AND c.recorded_at <= :e AND (CAST(:r AS uuid) IS NULL OR c.region_id = CAST(:r AS uuid))
        GROUP BY r.code, d ORDER BY r.code, d"""),
        {"s": start, "e": end, "r": region_id})
    return [{"region": x[0], "day": x[1].isoformat(), "mwh": round(float(x[2]), 3)} for x in q]

@router.get("/generation")
async def generation(hours: int = 720, region_id: Optional[UUID] = None, db: AsyncSession = Depends(get_db)):
    end = await get_latest(db)
    start = end - timedelta(hours=hours)
    q = await db.execute(text("""
        SELECT r.code, e.kind, sum(g.mwh)::float total_mwh
        FROM generation_readings g
        JOIN regions r ON r.id=g.region_id
        JOIN generation_stations s ON s.id=g.station_id
        JOIN energy_sources e ON e.id=s.source_id
        WHERE g.recorded_at >= :s AND g.recorded_at <= :e AND (CAST(:r AS uuid) IS NULL OR g.region_id = CAST(:r AS uuid))
        GROUP BY r.code, e.kind ORDER BY r.code, e.kind"""),
        {"s": start, "e": end, "r": region_id})
    return [{"region": x[0], "source": x[1], "mwh": round(x[2], 3)} for x in q]

@router.get("/regional-balance")
async def regional_balance(hours: int = 24, db: AsyncSession = Depends(get_db)):
    end = await get_latest(db)
    start = end - timedelta(hours=hours)
    cons = (await db.execute(text("""
        SELECT region_id::text, sum(kwh)/1000.0 FROM consumption_readings
        WHERE recorded_at >= :s AND recorded_at <= :e GROUP BY region_id"""), {"s": start, "e": end})).all()
    gen = (await db.execute(text("""
        SELECT region_id::text, sum(mwh)::float FROM generation_readings
        WHERE recorded_at >= :s AND recorded_at <= :e GROUP BY region_id"""), {"s": start, "e": end})).all()
    cm = {x[0]: float(x[1]) for x in cons}
    gm = {x[0]: float(x[1]) for x in gen}
    regions = (await db.execute(text("SELECT id::text, code, name FROM regions ORDER BY code"))).all()
    out = []
    for rid, code, name in regions:
        c, g = cm.get(rid, 0.0), gm.get(rid, 0.0)
        out.append({"region": code, "name": name, "consumption_mwh": round(c, 2),
                    "generation_mwh": round(g, 2), "balance_mwh": round(g - c, 2)})
    return out

@router.get("/forecast-accuracy")
async def forecast_accuracy(db: AsyncSession = Depends(get_db)):
    q = await db.execute(text("""
        SELECT f.method, count(*) n, avg(e.mae)::float mae, avg(e.rmse)::float rmse, avg(e.mape)::float mape
        FROM forecast_evaluations e JOIN forecasts f ON f.id=e.forecast_id
        GROUP BY f.method ORDER BY f.method"""))
    return [{"method": x[0], "count": x[1], "avg_mae": round(x[2], 4) if x[2] else None,
             "avg_rmse": round(x[3], 4) if x[3] else None, "avg_mape": round(x[4], 2) if x[4] else None} for x in q]
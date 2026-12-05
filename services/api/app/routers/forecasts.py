import json
from datetime import datetime, timedelta, timezone
from typing import Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from ..db import get_db
from ..services.forecast import METHODS, run, metrics
from .core import audit

router = APIRouter(prefix="/api", tags=["forecasts"])


class ForecastIn(BaseModel):
    region_id: UUID
    method: str
    train_start: datetime
    train_end: datetime
    horizon_hours: int = Field(24, gt=0, le=720)
    params: dict = {}
    seed: int = 42


async def hourly(db, region_id, start, end):
    q = await db.execute(
        text("""SELECT date_trunc('hour', recorded_at) h, sum(kwh)::float v
                FROM consumption_readings
                WHERE region_id=:r AND recorded_at >= :s AND recorded_at < :e
                GROUP BY 1 ORDER BY 1"""),
        {"r": region_id, "s": start, "e": end},
    )
    return [(row[0], row[1]) for row in q]


@router.post("/forecasts", status_code=201)
async def create_forecast(b: ForecastIn, db: AsyncSession = Depends(get_db)):
    if b.method not in METHODS:
        raise HTTPException(422, f"method must be one of {sorted(METHODS)}")
    if b.train_end <= b.train_start:
        raise HTTPException(422, "train_end must be after train_start")
    series = await hourly(db, b.region_id, b.train_start, b.train_end)
    if len(series) < 24:
        raise HTTPException(422, "not enough history (need >= 24 hourly points)")
    pred, used = run(b.method, series, b.horizon_hours, b.params)
    v = (await db.execute(
        text("SELECT coalesce(max(version),0)+1 FROM forecasts WHERE region_id=:r AND method=:m"),
        {"r": b.region_id, "m": b.method})).scalar_one()
    payload = [{"t": t.isoformat(), "value": round(x, 4)} for t, x in pred]
    fid = (await db.execute(
        text("""INSERT INTO forecasts(region_id,method,params,version,seed,train_start,train_end,horizon_hours,predictions)
                VALUES(:r,:m,CAST(:p AS jsonb),:v,:sd,:ts,:te,:h,CAST(:pr AS jsonb)) RETURNING id"""),
        {"r": b.region_id, "m": b.method, "p": json.dumps(used), "v": v, "sd": b.seed,
         "ts": b.train_start, "te": b.train_end, "h": b.horizon_hours, "pr": json.dumps(payload)})).scalar_one()
    await audit(db, "forecast", fid, "CREATE", {"method": b.method, "version": v, "params": used})
    await db.commit()
    return {"id": str(fid), "method": b.method, "version": v, "params": used, "predictions": payload}


@router.get("/forecasts")
async def list_forecasts(region_id: Optional[UUID] = None, db: AsyncSession = Depends(get_db)):
    q = await db.execute(
        text("""SELECT f.id::text, f.region_id::text, f.method, f.version, f.params, f.horizon_hours, f.created_at,
                       e.mae::float, e.rmse::float, e.mape::float
                FROM forecasts f LEFT JOIN forecast_evaluations e ON e.forecast_id=f.id
                WHERE (CAST(:r AS uuid) IS NULL OR f.region_id = CAST(:r AS uuid))
                ORDER BY f.created_at DESC LIMIT 100"""),
        {"r": region_id})
    return [dict(x._mapping) for x in q]


@router.get("/forecasts/{fid}")
async def get_forecast(fid: UUID, db: AsyncSession = Depends(get_db)):
    q = await db.execute(text("""SELECT id::text, region_id::text, method, params, version, seed,
        train_start, train_end, horizon_hours, predictions, created_at FROM forecasts WHERE id=:i"""), {"i": fid})
    row = q.first()
    if not row:
        raise HTTPException(404, "forecast not found")
    return dict(row._mapping)


@router.get("/forecasts/{fid}/evaluation")
async def evaluate(fid: UUID, db: AsyncSession = Depends(get_db)):
    f = (await db.execute(text("SELECT region_id, train_end, horizon_hours, predictions FROM forecasts WHERE id=:i"), {"i": fid})).first()
    if not f:
        raise HTTPException(404, "forecast not found")
    end = f.train_end + timedelta(hours=f.horizon_hours)
    actual = {t: v for t, v in await hourly(db, f.region_id, f.train_end, end)}
    pred = {}
    for p in f.predictions:
        t = datetime.fromisoformat(p["t"])
        pred[t] = p["value"]
    # predictions are keyed on the hour after train_end's last point; align on hour
    m = metrics(pred, actual)
    if m["n_points"] == 0:
        raise HTTPException(422, "no actual readings overlap the forecast horizon")
    await db.execute(text("""INSERT INTO forecast_evaluations(forecast_id,mae,rmse,mape,n_points,mape_skipped_zero)
        VALUES(:f,:a,:r,:p,:n,:z)
        ON CONFLICT (forecast_id) DO UPDATE SET mae=:a, rmse=:r, mape=:p, n_points=:n, mape_skipped_zero=:z"""),
        {"f": fid, "a": m["mae"], "r": m["rmse"], "p": m["mape"], "n": m["n_points"], "z": m["mape_skipped_zero"]})
    await audit(db, "forecast", fid, "EVALUATE", m)
    await db.commit()
    return {"forecast_id": str(fid), **m}
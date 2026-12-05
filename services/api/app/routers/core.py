import math
from datetime import datetime
from typing import Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from ..db import get_db

router = APIRouter(prefix="/api", tags=["core"])


async def audit(db, entity, entity_id, action, detail=None):
    import json
    await db.execute(
        text("INSERT INTO audit_records(entity,entity_id,action,detail) VALUES(:e,:i,:a,CAST(:d AS jsonb))"),
        {"e": entity, "i": str(entity_id), "a": action, "d": json.dumps(detail or {})},
    )


class RegionIn(BaseModel):
    code: str
    name: str
    lat: Optional[float] = None
    lon: Optional[float] = None
    peak_capacity_mw: float = Field(100, ge=0)
    reserve_pct: float = Field(10, ge=0, le=100)


@router.post("/regions", status_code=201)
async def create_region(b: RegionIn, db: AsyncSession = Depends(get_db)):
    r = await db.execute(
        text("INSERT INTO regions(code,name,lat,lon,peak_capacity_mw,reserve_pct) VALUES(:code,:name,:lat,:lon,:p,:r) RETURNING id"),
        {"code": b.code, "name": b.name, "lat": b.lat, "lon": b.lon, "p": b.peak_capacity_mw, "r": b.reserve_pct},
    )
    rid = r.scalar_one()
    await audit(db, "region", rid, "CREATE", b.model_dump())
    await db.commit()
    return {"id": str(rid), **b.model_dump()}


@router.get("/regions")
async def list_regions(db: AsyncSession = Depends(get_db)):
    r = await db.execute(text("SELECT id::text,code,name,lat,lon,peak_capacity_mw::float,reserve_pct::float FROM regions ORDER BY code"))
    return [dict(x._mapping) for x in r]


class StationIn(BaseModel):
    region_id: UUID
    source_id: UUID
    name: str
    capacity_mw: float = Field(..., ge=0)
    status: str = "ONLINE"


@router.post("/generation-stations", status_code=201)
async def create_station(b: StationIn, db: AsyncSession = Depends(get_db)):
    if b.status not in {"ONLINE", "OFFLINE", "MAINTENANCE"}:
        raise HTTPException(422, "invalid status")
    r = await db.execute(
        text("INSERT INTO generation_stations(region_id,source_id,name,capacity_mw,status) VALUES(:r,:s,:n,:c,:st) RETURNING id"),
        {"r": b.region_id, "s": b.source_id, "n": b.name, "c": b.capacity_mw, "st": b.status},
    )
    sid = r.scalar_one()
    await audit(db, "station", sid, "CREATE", {"name": b.name, "capacity_mw": b.capacity_mw})
    await db.commit()
    return {"id": str(sid)}


@router.get("/generation-stations")
async def list_stations(db: AsyncSession = Depends(get_db)):
    r = await db.execute(text("SELECT s.id::text,s.region_id::text,s.name,s.capacity_mw::float,s.status,e.kind FROM generation_stations s JOIN energy_sources e ON e.id=s.source_id ORDER BY s.name"))
    return [dict(x._mapping) for x in r]


@router.get("/energy-sources")
async def list_sources(db: AsyncSession = Depends(get_db)):
    r = await db.execute(text("SELECT id::text,name,kind FROM energy_sources ORDER BY name"))
    return [dict(x._mapping) for x in r]


class MeterIn(BaseModel):
    region_id: UUID
    meter_code: str
    customer_type: str = "RESIDENTIAL"


@router.post("/meters", status_code=201)
async def create_meter(b: MeterIn, db: AsyncSession = Depends(get_db)):
    if b.customer_type not in {"RESIDENTIAL", "COMMERCIAL", "INDUSTRIAL"}:
        raise HTTPException(422, "invalid customer_type")
    r = await db.execute(
        text("INSERT INTO smart_meters(region_id,meter_code,customer_type) VALUES(:r,:c,:t) RETURNING id"),
        {"r": b.region_id, "c": b.meter_code, "t": b.customer_type},
    )
    mid = r.scalar_one()
    await audit(db, "meter", mid, "CREATE", b.model_dump(mode="json"))
    await db.commit()
    return {"id": str(mid)}


@router.get("/meters")
async def list_meters(db: AsyncSession = Depends(get_db)):
    r = await db.execute(text("SELECT id::text,region_id::text,meter_code,customer_type,status FROM smart_meters ORDER BY meter_code"))
    return [dict(x._mapping) for x in r]


class ReadingIn(BaseModel):
    event_uid: str
    meter_id: UUID
    recorded_at: datetime
    kwh: Optional[float] = None


class BatchIn(BaseModel):
    readings: list[ReadingIn]


@router.post("/readings/batch")
async def readings_batch(b: BatchIn, db: AsyncSession = Depends(get_db)):
    ids = {x.meter_id for x in b.readings}
    q = await db.execute(text("SELECT id, region_id FROM smart_meters WHERE id = ANY(:ids)"), {"ids": list(ids)})
    meters = {r[0]: r[1] for r in q}
    accepted = dup = rejected = missing = 0
    errors = []
    for i, x in enumerate(b.readings):
        if x.meter_id not in meters:
            rejected += 1; errors.append({"index": i, "error": "unknown meter"}); continue
        if x.kwh is None:
            missing += 1; continue
        if not math.isfinite(x.kwh) or x.kwh < 0:
            rejected += 1; errors.append({"index": i, "error": "kwh must be finite and >= 0"}); continue
        r = await db.execute(
            text("INSERT INTO consumption_readings(event_uid,meter_id,region_id,recorded_at,kwh) VALUES(:u,:m,:r,:t,:k) ON CONFLICT (meter_id,event_uid) DO NOTHING"),
            {"u": x.event_uid, "m": x.meter_id, "r": meters[x.meter_id], "t": x.recorded_at, "k": x.kwh},
        )
        if r.rowcount: accepted += 1
        else: dup += 1
    await audit(db, "readings", "batch", "INGEST", {"accepted": accepted, "duplicates": dup, "rejected": rejected, "missing": missing})
    await db.commit()
    return {"received": len(b.readings), "accepted": accepted, "duplicates": dup, "rejected": rejected, "missing": missing, "errors": errors}
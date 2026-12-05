import json
from typing import Optional
from uuid import UUID

import httpx
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from ..db import get_db
from .core import audit

router = APIRouter(prefix="/api", tags=["allocation"])
OPTIMIZER = "http://127.0.0.1:8181"


class OutageIn(BaseModel):
    name: str
    kind: str
    target_id: Optional[UUID] = None
    severity_pct: float = Field(100, ge=0, le=100)
    duration_hours: int = Field(4, gt=0)
    seed: int = 42
    params: dict = {}


@router.post("/outage-scenarios", status_code=201)
async def create_outage(b: OutageIn, db: AsyncSession = Depends(get_db)):
    if b.kind not in {"STATION_OUTAGE", "LINE_OUTAGE", "STORAGE_OUTAGE", "DEMAND_SURGE"}:
        raise HTTPException(422, "invalid kind")
    r = await db.execute(
        text("""INSERT INTO outage_scenarios(name,seed,kind,target_id,severity_pct,duration_hours,params)
                VALUES(:n,:s,:k,:t,:sev,:d,CAST(:p AS jsonb)) RETURNING id"""),
        {"n": b.name, "s": b.seed, "k": b.kind, "t": b.target_id, "sev": b.severity_pct,
         "d": b.duration_hours, "p": json.dumps(b.params)},
    )
    oid = r.scalar_one()
    await audit(db, "outage", oid, "CREATE", b.model_dump(mode="json"))
    await db.commit()
    return {"id": str(oid)}


@router.get("/outage-scenarios")
async def list_outages(db: AsyncSession = Depends(get_db)):
    r = await db.execute(text("""SELECT id::text,name,kind,severity_pct::float,duration_hours,seed,params,created_at
        FROM outage_scenarios ORDER BY created_at DESC LIMIT 50"""))
    return [dict(x._mapping) for x in r]


async def build_input(db, outage_id: Optional[UUID] = None):
    regs = (await db.execute(text("""SELECT r.id::text, r.reserve_pct::float,
            coalesce(sum(distinct g.capacity_mw),0)::float gen,
            coalesce(max(st.capacity_mwh),0)::float stor,
            coalesce(max(st.max_discharge_mw),0)::float disch
        FROM regions r
        LEFT JOIN generation_stations g ON g.region_id=r.id AND g.status='ONLINE'
        LEFT JOIN storage_units st ON st.region_id=r.id
        GROUP BY r.id, r.reserve_pct"""))).all()
    demand = (await db.execute(text("""SELECT region_id::text, (sum(kwh)/1000.0)::float d
        FROM consumption_readings
        WHERE recorded_at >= (SELECT max(recorded_at)-interval '1 hour' FROM consumption_readings)
        GROUP BY region_id"""))).all()
    dm = {r[0]: r[1] for r in demand}
    links = (await db.execute(text("""SELECT from_region_id::text, to_region_id::text, capacity_mw::float, loss_pct::float
        FROM distribution_connections"""))).all()
    regions = [{"id": r[0], "demand_mw": dm.get(r[0], 0.0), "generation_mw": r[2],
                "reserve_pct": r[1], "storage_mwh": r[3], "max_discharge_mw": r[4],
                "priority": 1, "cost_per_mw": 5.0} for r in regs]

    if outage_id:
        o = (await db.execute(text("SELECT kind,target_id::text,severity_pct::float,params FROM outage_scenarios WHERE id=:i"),
                              {"i": outage_id})).first()
        if not o:
            raise HTTPException(404, "outage not found")
        kind, tid, sev, params = o
        f = 1.0 - sev / 100.0
        for rg in regions:
            if kind == "DEMAND_SURGE":
                rg["demand_mw"] *= 1.0 + sev / 100.0
            elif kind == "STATION_OUTAGE" and rg["id"] == params.get("region_id", tid):
                rg["generation_mw"] *= f
            elif kind == "STORAGE_OUTAGE" and rg["id"] == params.get("region_id", tid):
                rg["storage_mwh"] *= f
        if kind == "LINE_OUTAGE":
            links = [(a, b, c * f, d) for a, b, c, d in links]

    return {"regions": regions,
            "links": [{"from": a, "to": b, "capacity_mw": c, "loss_pct": d} for a, b, c, d in links],
            "step_hours": 1.0}


class RunIn(BaseModel):
    strategy: str = "PROPORTIONAL"
    outage_scenario_id: Optional[UUID] = None


@router.post("/allocation-runs", status_code=201)
async def run_allocation(b: RunIn, db: AsyncSession = Depends(get_db)):
    if b.strategy not in {"PROPORTIONAL", "PRIORITY", "COST_OPTIMIZED"}:
        raise HTTPException(422, "invalid strategy")
    inp = await build_input(db, b.outage_scenario_id)
    inp["strategy"] = b.strategy
    try:
        async with httpx.AsyncClient(timeout=30) as c:
            out = (await c.post(f"{OPTIMIZER}/api/optimize", json=inp)).json()
    except Exception as e:
        raise HTTPException(502, f"optimizer unreachable: {e}")
    rid = (await db.execute(text("""INSERT INTO allocation_runs(strategy,outage_scenario_id,input,result,
        total_demand_mw,total_allocated_mw,unmet_mw,explanation)
        VALUES(:s,:o,CAST(:i AS jsonb),CAST(:r AS jsonb),:td,:ta,:um,:ex) RETURNING id"""),
        {"s": b.strategy, "o": b.outage_scenario_id, "i": json.dumps(inp), "r": json.dumps(out),
         "td": out["total_demand_mw"], "ta": out["total_allocated_mw"], "um": out["unmet_mw"],
         "ex": out["explanation"]})).scalar_one()
    await audit(db, "allocation_run", rid, "CREATE", {"strategy": b.strategy, "unmet": out["unmet_mw"]})
    await db.commit()
    return {"id": str(rid), **out}


@router.get("/allocation-runs")
async def list_runs(db: AsyncSession = Depends(get_db)):
    r = await db.execute(text("""SELECT id::text,strategy,total_demand_mw::float,total_allocated_mw::float,
        unmet_mw::float,created_at FROM allocation_runs ORDER BY created_at DESC LIMIT 50"""))
    return [dict(x._mapping) for x in r]


@router.get("/allocation-runs/{rid}")
async def get_run(rid: UUID, db: AsyncSession = Depends(get_db)):
    r = (await db.execute(text("SELECT id::text,strategy,input,result,explanation,created_at FROM allocation_runs WHERE id=:i"),
                          {"i": rid})).first()
    if not r:
        raise HTTPException(404, "not found")
    return dict(r._mapping)


@router.get("/allocation-strategies")
async def compare_strategies(db: AsyncSession = Depends(get_db)):
    inp = await build_input(db)
    try:
        async with httpx.AsyncClient(timeout=30) as c:
            return (await c.post(f"{OPTIMIZER}/api/optimize/compare", json=inp)).json()
    except Exception as e:
        raise HTTPException(502, f"optimizer unreachable: {e}")
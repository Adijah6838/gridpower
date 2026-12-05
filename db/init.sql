CREATE EXTENSION IF NOT EXISTS pgcrypto;

CREATE TABLE regions (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  code TEXT UNIQUE NOT NULL,
  name TEXT NOT NULL,
  lat DOUBLE PRECISION, lon DOUBLE PRECISION,
  peak_capacity_mw NUMERIC NOT NULL DEFAULT 100 CHECK (peak_capacity_mw >= 0),
  reserve_pct NUMERIC NOT NULL DEFAULT 10 CHECK (reserve_pct >= 0 AND reserve_pct <= 100),
  created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE energy_sources (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  name TEXT UNIQUE NOT NULL,
  kind TEXT NOT NULL CHECK (kind IN ('SOLAR','WIND','HYDRO','GAS','NUCLEAR','BIOMASS')),
  carbon_g_per_kwh NUMERIC NOT NULL DEFAULT 0
);

CREATE TABLE generation_stations (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  region_id UUID NOT NULL REFERENCES regions(id),
  source_id UUID NOT NULL REFERENCES energy_sources(id),
  name TEXT NOT NULL,
  capacity_mw NUMERIC NOT NULL CHECK (capacity_mw >= 0),
  status TEXT NOT NULL DEFAULT 'ONLINE' CHECK (status IN ('ONLINE','OFFLINE','MAINTENANCE')),
  created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE storage_units (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  region_id UUID NOT NULL REFERENCES regions(id),
  name TEXT NOT NULL,
  capacity_mwh NUMERIC NOT NULL CHECK (capacity_mwh >= 0),
  current_mwh NUMERIC NOT NULL DEFAULT 0 CHECK (current_mwh >= 0),
  max_charge_mw NUMERIC NOT NULL CHECK (max_charge_mw >= 0),
  max_discharge_mw NUMERIC NOT NULL CHECK (max_discharge_mw >= 0),
  min_soc_pct NUMERIC NOT NULL DEFAULT 10 CHECK (min_soc_pct BETWEEN 0 AND 100),
  efficiency NUMERIC NOT NULL DEFAULT 0.9 CHECK (efficiency > 0 AND efficiency <= 1),
  CHECK (current_mwh <= capacity_mwh)
);

CREATE TABLE distribution_connections (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  from_region_id UUID NOT NULL REFERENCES regions(id),
  to_region_id UUID NOT NULL REFERENCES regions(id),
  capacity_mw NUMERIC NOT NULL CHECK (capacity_mw >= 0),
  loss_pct NUMERIC NOT NULL DEFAULT 2 CHECK (loss_pct BETWEEN 0 AND 100),
  CHECK (from_region_id <> to_region_id),
  UNIQUE (from_region_id, to_region_id)
);

CREATE TABLE smart_meters (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  region_id UUID NOT NULL REFERENCES regions(id),
  meter_code TEXT UNIQUE NOT NULL,
  customer_type TEXT NOT NULL DEFAULT 'RESIDENTIAL' CHECK (customer_type IN ('RESIDENTIAL','COMMERCIAL','INDUSTRIAL')),
  status TEXT NOT NULL DEFAULT 'ACTIVE' CHECK (status IN ('ACTIVE','INACTIVE','FAULTY')),
  created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE consumption_readings (
  id BIGSERIAL PRIMARY KEY,
  event_uid TEXT NOT NULL,
  meter_id UUID NOT NULL REFERENCES smart_meters(id),
  region_id UUID NOT NULL REFERENCES regions(id),
  recorded_at TIMESTAMPTZ NOT NULL,
  kwh NUMERIC NOT NULL CHECK (kwh >= 0),
  ingested_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  UNIQUE (meter_id, event_uid)
);
CREATE INDEX ix_cons_region_time ON consumption_readings (region_id, recorded_at);
CREATE INDEX ix_cons_meter_time ON consumption_readings (meter_id, recorded_at);

CREATE TABLE generation_readings (
  id BIGSERIAL PRIMARY KEY,
  event_uid TEXT NOT NULL,
  station_id UUID NOT NULL REFERENCES generation_stations(id),
  region_id UUID NOT NULL REFERENCES regions(id),
  recorded_at TIMESTAMPTZ NOT NULL,
  mwh NUMERIC NOT NULL CHECK (mwh >= 0),
  ingested_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  UNIQUE (station_id, event_uid)
);
CREATE INDEX ix_gen_region_time ON generation_readings (region_id, recorded_at);
CREATE INDEX ix_gen_station_time ON generation_readings (station_id, recorded_at);

CREATE TABLE outage_scenarios (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  name TEXT NOT NULL,
  seed INTEGER NOT NULL DEFAULT 42,
  kind TEXT NOT NULL CHECK (kind IN ('STATION_OUTAGE','LINE_OUTAGE','STORAGE_OUTAGE','DEMAND_SURGE')),
  target_id UUID,
  severity_pct NUMERIC NOT NULL DEFAULT 100 CHECK (severity_pct BETWEEN 0 AND 100),
  start_at TIMESTAMPTZ,
  duration_hours INTEGER NOT NULL DEFAULT 4 CHECK (duration_hours > 0),
  params JSONB NOT NULL DEFAULT '{}',
  created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE allocation_runs (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  strategy TEXT NOT NULL CHECK (strategy IN ('PROPORTIONAL','PRIORITY','COST_OPTIMIZED')),
  outage_scenario_id UUID REFERENCES outage_scenarios(id),
  input JSONB NOT NULL,
  result JSONB NOT NULL,
  total_demand_mw NUMERIC NOT NULL,
  total_allocated_mw NUMERIC NOT NULL,
  unmet_mw NUMERIC NOT NULL CHECK (unmet_mw >= 0),
  explanation TEXT NOT NULL,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE forecasts (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  region_id UUID NOT NULL REFERENCES regions(id),
  method TEXT NOT NULL CHECK (method IN ('MOVING_AVERAGE','EXP_SMOOTHING','HISTORICAL_BASELINE')),
  params JSONB NOT NULL DEFAULT '{}',
  version INTEGER NOT NULL DEFAULT 1,
  seed INTEGER NOT NULL DEFAULT 42,
  train_start TIMESTAMPTZ NOT NULL,
  train_end TIMESTAMPTZ NOT NULL,
  horizon_hours INTEGER NOT NULL CHECK (horizon_hours > 0),
  predictions JSONB NOT NULL,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX ix_fc_region ON forecasts (region_id, created_at);

CREATE TABLE forecast_evaluations (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  forecast_id UUID UNIQUE NOT NULL REFERENCES forecasts(id),
  mae NUMERIC, rmse NUMERIC, mape NUMERIC,
  n_points INTEGER NOT NULL,
  mape_skipped_zero INTEGER NOT NULL DEFAULT 0,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE audit_records (
  id BIGSERIAL PRIMARY KEY,
  entity TEXT NOT NULL,
  entity_id TEXT,
  action TEXT NOT NULL,
  detail JSONB NOT NULL DEFAULT '{}',
  created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
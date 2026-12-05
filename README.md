# GridPower: Smart Energy Distribution & Demand Forecasting

A synthetic energy simulation platform managing generation, storage, consumption, and regional distribution. It forecasts demand and simulates energy allocation across regions.

**Note:** This is a simulation platform, not a controller for real electrical infrastructure.

## Architecture
- **Frontend:** React + TypeScript + Recharts (Port 5174)
- **Backend API:** Python + FastAPI (Port 8101)
- **Event Ingestion:** Go (Port 8183)
- **Optimization Engine:** Rust (Port 8181)
- **Reporting Service:** Java Spring Boot (Port 8182)
- **Database:** PostgreSQL (Port 55434)

## Key Features
- **Synthetic Data:** 20 regions, 100 meters, 30 days of hourly readings.
- **Forecasting:** Moving Average, Exponential Smoothing, Historical Baseline. Evaluated using MAE, RMSE, and MAPE.
- **Allocation Engine:** Rust-based optimizer with 3 strategies (Proportional, Priority, Cost-Optimized) respecting capacity and storage limits.
- **Outage Simulation:** Simulate station, line, or storage outages.
- **Analytics:** Regional balance, generation mix, and consumption trends.

## Quick Start
1. **Database:** `docker compose up -d`
2. **Seed:** `cd services/api` -> `python seed.py`
3. **API:** `uvicorn app.main:app --port 8101`
4. **Rust:** `cd services/optimizer` -> `cargo run`
5. **Go:** `cd services/ingest` -> `.\ingest.exe`
6. **Java:** `cd services/reporting` -> `mvn spring-boot:run`
7. **Frontend:** `cd web` -> `npm run dev -- --port 5174`

## Endpoints
- `POST /api/forecasts` / `GET /api/forecasts/{id}/evaluation`
- `POST /api/allocation-runs` / `GET /api/allocation-strategies`
- `POST /api/outage-scenarios`
- `GET /api/analytics/regional-balance`
- `POST /ingest/readings` (Go)
- `GET /api/reports/summary` (Java)
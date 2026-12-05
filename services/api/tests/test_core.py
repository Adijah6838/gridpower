from fastapi.testclient import TestClient
from app.main import app

c = TestClient(app)


def test_health():
    assert c.get("/health").json()["status"] == "ok"


def test_region_validation():
    r = c.post("/api/regions", json={"code": "X", "name": "X", "reserve_pct": 150})
    assert r.status_code == 422


def test_ws_hello():
    with c.websocket_connect("/ws/events") as ws:
        assert ws.receive_json()["type"] == "hello"
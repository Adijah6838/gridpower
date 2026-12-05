import json
from fastapi import APIRouter, WebSocket, WebSocketDisconnect

router = APIRouter()

class Manager:
    def __init__(self):
        self.conns = set()

    async def broadcast(self, msg: dict):
        for ws in list(self.conns):
            try:
                await ws.send_text(json.dumps(msg, default=str))
            except Exception:
                self.conns.discard(ws)

manager = Manager()

@router.websocket("/ws/events")
async def events(ws: WebSocket):
    await ws.accept()
    manager.conns.add(ws)
    await ws.send_text(json.dumps({"type": "hello"}))
    try:
        while True:
            await ws.receive_text()
    except WebSocketDisconnect:
        manager.conns.discard(ws)
"""
Уборка рядом — публичный API.

Два режима:
  demo — отдаёт встроенные данные, без Traccar и без Postgres;
  live — читает план из Postgres и позиции из Traccar.
"""
import os
from datetime import date, datetime
from typing import List, Optional

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

DATA_MODE = os.getenv("DATA_MODE", "demo").lower()
TRACCAR_URL = os.getenv("TRACCAR_URL", "")
TRACCAR_USER = os.getenv("TRACCAR_USER", "admin")
TRACCAR_PASSWORD = os.getenv("TRACCAR_PASSWORD", "admin")

app = FastAPI(title="Уборка рядом", version="0.1.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


# ---------- модели ----------
class Vehicle(BaseModel):
    id: str
    kind: str = "snowplow"
    name: str
    lat: float
    lon: float
    heading: float = 0
    speed: float = 0
    status: str = "working"


class PlanItem(BaseModel):
    date: str
    time_from: str = ""
    time_to: str = ""
    brigade: Optional[int] = None
    status: str = "planned"


class HistoryItem(BaseModel):
    date: str
    time: str = ""
    brigade: str = ""
    done: bool = True
    note: str = ""


class Street(BaseModel):
    id: str
    name: str
    district: str = ""
    coords: List[List[float]] = []
    plan: Optional[PlanItem] = None
    history: List[HistoryItem] = []


class Brigades(BaseModel):
    total: int = 5
    busy: int = 4
    # Процент загрузки — главный показатель для жителя: «работают все или
    # половина». Взято из CompassAVL: администрация показывает не только
    # где техника, но и насколько загружен парк.
    utilization_pct: int = 80


class Summary(BaseModel):
    """Публичная сводка «за сутки» — что видит житель на первом экране."""
    streets_total: int = 0
    streets_done: int = 0
    streets_planned: int = 0
    streets_missed: int = 0
    vehicles_on_line: int = 0
    complaints_open: int = 0


class MapData(BaseModel):
    mode: str = "demo"
    city: str = "Коломна"
    vehicles: List[Vehicle] = []
    streets: List[Street] = []
    brigades: Brigades = Brigades()
    summary: Optional[Summary] = None


class ReportIn(BaseModel):
    street: Optional[str] = None
    text: str = Field(min_length=3, max_length=2000)
    lat: Optional[float] = None
    lon: Optional[float] = None


class ReportOut(BaseModel):
    id: int
    status: str = "new"


# ---------- демо-данные ----------
DEMO = MapData(
    mode="demo",
    vehicles=[
        Vehicle(id="v1", kind="snowplow", name="Снегоуборщик №3", lat=55.0812, lon=38.7801, heading=240, speed=12),
        Vehicle(id="v2", kind="loader", name="Погрузчик №7", lat=55.0771, lon=38.7745, heading=80, speed=4, status="loading"),
        Vehicle(id="v3", kind="snowplow", name="Снегоуборщик №12", lat=55.0833, lon=38.7855, heading=15, speed=9),
    ],
    streets=[
        Street(
            id="st1", name="ул. Ленина", district="Центр",
            coords=[[55.0808, 38.7790], [55.0812, 38.7815]],
            plan=PlanItem(date="2026-12-05", time_from="10:00", time_to="12:00", brigade=3, status="in_progress"),
            history=[
                HistoryItem(date="2026-12-04", time="07:20", brigade="№3"),
                HistoryItem(date="2026-12-02", time="06:50", brigade="№5"),
                HistoryItem(date="2026-11-30", time="19:10", brigade="№2", done=False, note="перенесено"),
            ],
        ),
        Street(
            id="st2", name="ул. Гагарина", district="Центр",
            coords=[[55.0790, 38.7755], [55.0801, 38.7767]],
            plan=PlanItem(date="2026-12-05", time_from="13:00", time_to="15:00", brigade=1, status="planned"),
            history=[HistoryItem(date="2026-12-03", time="16:40", brigade="№1")],
        ),
        Street(
            id="st3", name="ул. Октябрьской Революции", district="Заречье",
            coords=[[55.0760, 38.7700], [55.0778, 38.7722]],
            plan=PlanItem(date="2026-12-05", time_from="08:00", time_to="09:30", brigade=4, status="planned"),
            history=[
                HistoryItem(date="2026-12-03", time="08:15", brigade="№4"),
                HistoryItem(date="2026-12-01", time="07:05", brigade="№4"),
            ],
        ),
    ],
    brigades=Brigades(total=5, busy=4, utilization_pct=80),
    summary=Summary(
        streets_total=3,
        streets_done=1,
        streets_planned=2,
        streets_missed=1,
        vehicles_on_line=3,
        complaints_open=1,
    ),
)

_REPORTS: List[dict] = []


# ---------- публичный API ----------
@app.get("/health")
def health():
    return {"status": "ok", "mode": DATA_MODE, "time": datetime.now().isoformat()}


@app.get("/api/public/map", response_model=MapData)
def public_map():
    if DATA_MODE == "live":
        return _live_map()
    return DEMO


@app.get("/api/public/summary", response_model=Summary)
def public_summary():
    """Публичная сводка: сколько улиц в плане, сколько убрано, загрузка парка.
    Отдельным эндпоинтом, чтобы витрина могла обновлять цифры без карты.
    """
    if DATA_MODE == "live":
        # В live считаем по плану из БД; пока — демо-цифры.
        return DEMO.summary or Summary()
    return DEMO.summary or Summary()


@app.get("/api/public/street", response_model=Street)
def public_street(name: str):
    for s in (DEMO.streets if DATA_MODE != "live" else []):
        if name.lower() in s.name.lower():
            return s
    raise HTTPException(404, "street not found")


@app.post("/api/public/report", response_model=ReportOut)
def public_report(payload: ReportIn):
    rid = len(_REPORTS) + 1
    _REPORTS.append({
        "id": rid,
        "created_at": datetime.now().isoformat(),
        "status": "new",
        **payload.model_dump(),
    })
    return ReportOut(id=rid)


@app.get("/api/public/reports")
def public_reports():
    return {"items": _REPORTS[-50:]}


# ---------- live: Traccar ----------
def _live_map() -> MapData:
    """Позиции из Traccar + план из БД (пока заглушка, план — из DEMO)."""
    vehicles = DEMO.vehicles
    if TRACCAR_URL:
        try:
            import urllib.request
            import base64
            import json

            auth = base64.b64encode(f"{TRACCAR_USER}:{TRACCAR_PASSWORD}".encode()).decode()
            req = urllib.request.Request(
                TRACCAR_URL.rstrip("/") + "/api/positions",
                headers={"Authorization": "Basic " + auth},
            )
            raw = json.loads(urllib.request.urlopen(req, timeout=10).read().decode())
            vehicles = [
                Vehicle(
                    id=str(p.get("deviceId")),
                    kind="snowplow",
                    name=str(p.get("deviceId")),
                    lat=float(p["latitude"]),
                    lon=float(p["longitude"]),
                    heading=float(p.get("course", 0) or 0),
                    speed=float(p.get("speed", 0) or 0),
                )
                for p in raw
            ]
        except Exception:
            pass
    return MapData(
        mode="live",
        city=DEMO.city,
        vehicles=vehicles,
        streets=DEMO.streets,
        brigades=DEMO.brigades,
    )

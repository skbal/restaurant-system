from fastapi import FastAPI, Depends, HTTPException, Request
from fastapi.responses import RedirectResponse
from fastapi.templating import Jinja2Templates
from fastapi.staticfiles import StaticFiles
from sqlalchemy.orm import Session
import os

from backend import models
from backend import schemas
from backend import crud
from backend.database import engine, get_db, SessionLocal

models.Base.metadata.create_all(bind=engine)

# Seed the default menu once on startup.
_db = SessionLocal()
crud.seed_menu(_db)
crud.ensure_order_columns(_db)
_db.close()

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
templates = Jinja2Templates(directory=os.path.join(BASE_DIR, "templates"))

STATIC_DIR = os.path.join(BASE_DIR, "static")
os.makedirs(STATIC_DIR, exist_ok=True)  # empty dirs can vanish from zip/git; recreate if missing

app = FastAPI(title="Restaurant Live Counter")
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

REFRESH_SECONDS = 5
ALL_STATUSES = models.ALL_STATUSES
STATUS_FLOW = models.STATUS_FLOW


@app.get("/")
def root():
    return RedirectResponse(url="/frontdesk")


# ---------- Pages ----------

@app.get("/frontdesk")
def frontdesk_page(request: Request):
    return templates.TemplateResponse(
        request,
        "frontdesk.html",
        {"refresh_seconds": REFRESH_SECONDS, "statuses": STATUS_FLOW},
    )


@app.get("/kitchen")
def kitchen_page(request: Request):
    return templates.TemplateResponse(
        request,
        "kitchen.html",
        {"refresh_seconds": REFRESH_SECONDS},
    )


@app.get("/orderpage")
def order_page(request: Request):
    response = templates.TemplateResponse(
        request,
        "orderpage.html",
        {"refresh_seconds": REFRESH_SECONDS},
    )
    response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
    response.headers["Pragma"] = "no-cache"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["Permissions-Policy"] = "geolocation=(), microphone=(), camera=()"
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; script-src 'self' 'unsafe-inline'; "
        "style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
        "connect-src 'self'; base-uri 'self'; form-action 'self'"
    )
    return response


# ---------- API: menu ----------

@app.get("/api/menu", response_model=list[schemas.MenuItemOut])
def api_get_menu(db: Session = Depends(get_db)):
    return crud.get_menu(db)


# ---------- API: orders ----------

@app.get("/api/orders", response_model=list[schemas.OrderOut])
def api_list_orders(db: Session = Depends(get_db)):
    """Active orders only — closed/cancelled orders are excluded so they
    disappear from both the front desk and kitchen screens automatically."""
    return crud.get_active_orders(db)


@app.post("/api/orders", response_model=schemas.OrderOut)
def api_create_order(order_in: schemas.OrderCreate, db: Session = Depends(get_db)):
    if not order_in.items:
        raise HTTPException(status_code=400, detail="Order must contain at least one item")
    return crud.create_order(db, order_in, initial_status=order_in.initial_status)


@app.post("/api/online-orders", response_model=schemas.OrderOut)
def api_create_online_order(order_in: schemas.OrderCreate, db: Session = Depends(get_db)):
    if not order_in.items:
        raise HTTPException(status_code=400, detail="Order must contain at least one item")
    return crud.create_order(
        db,
        order_in,
        initial_status="PAYMENT",
        order_number_offset=crud.ONLINE_ORDER_NUMBER_OFFSET,
    )


@app.patch("/api/orders/{order_id}/status", response_model=schemas.OrderOut)
def api_update_status(order_id: int, payload: schemas.StatusUpdate, db: Session = Depends(get_db)):
    updated = crud.update_status(db, order_id, payload.status)
    if not updated:
        raise HTTPException(status_code=404, detail="Order not found or invalid status")
    return updated


@app.post("/api/orders/{order_id}/close", response_model=schemas.OrderOut)
def api_close_order(order_id: int, db: Session = Depends(get_db)):
    updated = crud.update_status(db, order_id, "CLOSED")
    if not updated:
        raise HTTPException(status_code=404, detail="Order not found")
    return updated


@app.get("/reports")
def reports_page(request: Request):
    return templates.TemplateResponse(request, "reports.html", {})


@app.get("/api/reports/daily")
def api_daily_report(date: str, db: Session = Depends(get_db)):
    """date must be YYYY-MM-DD. Returns all orders for that day plus a summary."""
    return crud.build_daily_report(db, date)


@app.get("/api/statuses")
def api_statuses():
    return {"flow": STATUS_FLOW, "closed": models.CLOSED_STATUSES, "all": ALL_STATUSES}

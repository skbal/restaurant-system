from fastapi import FastAPI, Depends, HTTPException, Request
from fastapi.responses import RedirectResponse
from fastapi.templating import Jinja2Templates
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from sqlalchemy.orm import Session
import os
import re
import requests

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


class ChatMessageRequest(BaseModel):
    message: str


def _get_hf_api_key() -> str | None:
    return os.getenv("HUGGINGFACE_API_KEY") or os.getenv("HF_API_KEY")


def _menu_summary(menu_items) -> str:
    if not menu_items:
        return "No menu items available yet."
    lines = []
    for item in menu_items:
        lines.append(f"- {item.name}: ${item.price:.2f}")
    return "Current menu and prices:\n" + "\n".join(lines)


def _extract_order_items(message: str, menu_items) -> list[dict]:
    normalized_items = []
    for item in menu_items:
        normalized_items.append((item.name.lower(), item))

    items: list[dict] = []
    for name, item in normalized_items:
        if name in message.lower():
            quantity = 1
            q_match = re.search(rf"(\d+)\s*(?:x|times)?\s*{re.escape(name)}", message.lower())
            if q_match:
                quantity = max(1, int(q_match.group(1)))
            elif re.search(rf"\b(one|two|three|four|five)\s+{re.escape(name)}\b", message.lower()):
                word_to_num = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5}
                word = re.search(rf"\b(one|two|three|four|five)\s+{re.escape(name)}\b", message.lower()).group(1)
                quantity = word_to_num.get(word, 1)
            items.append({"name": item.name, "qty": quantity})

    return items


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


@app.post("/api/chatbot/message")
def api_chatbot_message(payload: ChatMessageRequest, db: Session = Depends(get_db)):
    message = (payload.message or "").strip()
    if not message:
        raise HTTPException(status_code=400, detail="Message cannot be empty")

    menu_items = crud.get_menu(db)
    menu_context = _menu_summary(menu_items)
    lower_message = message.lower()

    if any(keyword in lower_message for keyword in ["menu", "price", "pricing", "cost", "what do you have", "available"]):
        reply = (
            "Here is our current menu and prices:\n"
            + menu_context.replace("Current menu and prices:\n", "")
            + "\nYou can ask for a dish by name or say 'order 2 burgers'."
        )
        return {"reply": reply}

    order_items = _extract_order_items(message, menu_items)
    order_intent = any(keyword in lower_message for keyword in ["order", "place", "add", "buy", "get me"])
    if order_intent and order_items:
        created = crud.create_order(
            db,
            schemas.OrderCreate(
                table_no="Online Chat",
                items=order_items,
                payment_type="cash",
                notes=None,
            ),
            initial_status="PAYMENT",
            order_number_offset=crud.ONLINE_ORDER_NUMBER_OFFSET,
        )
        item_summary = ", ".join(f"{item['qty']} {item['name']}" for item in order_items)
        reply = (
            f"Your order has been placed as {created.order_number}. "
            f"I added {item_summary}. "
            "Please pay at the counter when you arrive."
        )
        return {"reply": reply}

    api_key = _get_hf_api_key()
    if not api_key:
        return {
            "reply": "Chatbot is not configured yet. Set HUGGINGFACE_API_KEY or HF_API_KEY in the environment to enable AI replies."
        }

    model = os.getenv("HUGGINGFACE_MODEL", "microsoft/DialoGPT-medium")
    prompt = (
        "You are a restaurant ordering assistant for this cafe. "
        "Only answer questions about the restaurant menu, prices, and placing orders. "
        "Be brief, warm, and helpful. Never talk about unrelated topics. "
        f"Menu context:\n{menu_context}\n"
        f"Customer question: {message}"
    )

    try:
        response = requests.post(
            f"https://api-inference.huggingface.co/models/{model}",
            headers={"Authorization": f"Bearer {api_key}"},
            json={
                "inputs": prompt,
                "parameters": {"max_new_tokens": 160, "temperature": 0.7, "top_p": 0.9},
            },
            timeout=40,
        )
    except requests.RequestException as exc:
        raise HTTPException(status_code=502, detail=f"Hugging Face request failed: {exc}") from exc

    if response.status_code != 200:
        raise HTTPException(status_code=502, detail=f"Hugging Face error: {response.text[:180]}")

    data = response.json()
    if isinstance(data, list) and data:
        generated_text = data[0].get("generated_text") if isinstance(data[0], dict) else None
    elif isinstance(data, dict):
        generated_text = data.get("generated_text") or data.get("text")
    else:
        generated_text = None

    reply = (generated_text or "I can help with menu items, prices, and taking your order.").strip()
    if reply.startswith(prompt):
        reply = reply[len(prompt):].strip()

    return {"reply": reply}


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

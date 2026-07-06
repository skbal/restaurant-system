import json
from sqlalchemy.orm import Session
from sqlalchemy import or_, text

from backend import models
from backend import schemas
from backend import notifications

ORDER_NUMBER_OFFSET = 1000  # so orders read as ORD-1001, ORD-1002 ...
ONLINE_ORDER_NUMBER_OFFSET = 4999  # so online orders start in the ORD-5000 range

DEFAULT_MENU = [
    ("Pav Bhali", "Main", 10),
    ("Debeli", "Main", 8),
    ("Noodles", "Main", 10),
    ("Manchurian", "Main", 10),
    ("Fried Rice", "Main", 10),
    ("Biryani", "Main", 15),	
    ("Pani Puri", "Main", 8),
    ("PeriPari Masala Corn", "Main", 5),
    ("Cheese Pizza", "Main", 5),
    ("Pop", "Main", 2),
    ("Water", "Main", 1),
    ("Juice", "Main", 1),
    ("Chips", "Main", 1),

	("PAV Bhaji Combo", "Combo", 18),
	("Nood7les Combo", "Combo", 12),
	("Fried Rice Combo", "Combo", 20),
	("Biryani Combo", "Combo", 24),
	("Pizza Combo", "Combo", 12),
]


def seed_menu(db: Session):
    if db.query(models.MenuItem).count() == 0:
        for name, category, price in DEFAULT_MENU:
            db.add(models.MenuItem(name=name, category=category, price=price, available=True))
        db.commit()


def get_menu(db: Session):
    return (
        db.query(models.MenuItem)
        .filter(models.MenuItem.available == True)  # noqa: E712
        .order_by(models.MenuItem.category, models.MenuItem.name)
        .all()
    )


def _serialize_order(order: models.Order, db: Session) -> schemas.OrderOut:
    items = json.loads(order.items)
    menu_prices = {m.name: m.price for m in db.query(models.MenuItem).all()}
    subtotal = round(sum(menu_prices.get(item["name"], 0.0) * item["qty"] for item in items), 2)
    discount = max(0.0, float(order.discount or 0.0))
    discount_amount = round(subtotal * discount / 100.0, 2)
    taxable_base = max(0.0, subtotal - discount_amount)
    tax = round(taxable_base * 0.13, 2) if (order.payment_type or "cash").lower() == "credit" else 0.0
    total = round(taxable_base + tax, 2)
    cash_paid = max(0.0, float(order.cash_paid or 0.0))
    change_due = round(max(0.0, cash_paid - total), 2)

    return schemas.OrderOut(
        id=order.id,
        order_number=order.order_number,
        table_no=order.table_no,
        is_mobile=models.looks_like_phone_number(order.table_no),
        items=items,
        status=order.status,
        payment_type=(order.payment_type or "cash").lower(),
        discount=discount,
        cash_paid=cash_paid,
        change_due=change_due,
        subtotal=subtotal,
        tax=tax,
        total=total,
        notes=order.notes,
        created_at=order.created_at,
        updated_at=order.updated_at,
    )


def create_order(
    db: Session,
    order_in: schemas.OrderCreate,
    initial_status: str = "PENDING",
    order_number_offset: int = ORDER_NUMBER_OFFSET,
) -> schemas.OrderOut:
    payment_type = (order_in.payment_type or "cash").lower()
    order = models.Order(
        order_number="TEMP",
        table_no=order_in.table_no,
        items=json.dumps([item.model_dump() for item in order_in.items]),
        status=(initial_status or "PENDING").upper(),
        notes=order_in.notes,
        payment_type=payment_type,
        discount=max(0.0, float(order_in.discount or 0.0)),
        cash_paid=max(0.0, float(order_in.cash_paid or 0.0)) if payment_type == "cash" else 0.0,
    )
    db.add(order)
    db.flush()  # get the auto-increment id without committing yet
    order.order_number = f"ORD-{order.id + order_number_offset}"
    db.commit()
    db.refresh(order)
    return _serialize_order(order, db)


def get_active_orders(db: Session):
    orders = (
        db.query(models.Order)
        .filter(~models.Order.status.in_(models.CLOSED_STATUSES))
        .order_by(models.Order.created_at.asc())
        .all()
    )
    return [_serialize_order(o, db) for o in orders]


def get_order(db: Session, order_id: int):
    return db.query(models.Order).filter(models.Order.id == order_id).first()


def get_orders_by_date(db: Session, date_str: str):
    """All orders (any status) created on the given date (YYYY-MM-DD, server-local)."""
    from sqlalchemy import func as sql_func
    orders = (
        db.query(models.Order)
        .filter(sql_func.date(models.Order.created_at) == date_str)
        .order_by(models.Order.created_at.asc())
        .all()
    )
    return [_serialize_order(o, db) for o in orders]


def build_daily_report(db: Session, date_str: str):
    orders = get_orders_by_date(db, date_str)

    # price lookup from current menu (historical price changes aren't tracked)
    menu_prices = {m.name: m.price for m in db.query(models.MenuItem).all()}

    status_counts = {}
    item_counts = {}
    revenue = 0.0

    for o in orders:
        status_counts[o.status] = status_counts.get(o.status, 0) + 1
        for it in o.items:
            item_counts[it.name] = item_counts.get(it.name, 0) + it.qty
        revenue += o.total

    item_breakdown = sorted(
        [{"name": name, "qty": qty} for name, qty in item_counts.items()],
        key=lambda x: -x["qty"],
    )

    return {
        "date": date_str,
        "total_orders": len(orders),
        "status_counts": status_counts,
        "item_breakdown": item_breakdown,
        "estimated_revenue": round(revenue, 2),
        "orders": orders,
    }


def ensure_order_columns(db: Session):
    if db.bind.dialect.name == "sqlite":
        result = db.execute(text("PRAGMA table_info(orders)"))
        columns = [row[1] for row in result.fetchall()]
        if "payment_type" not in columns:
            db.execute(text("ALTER TABLE orders ADD COLUMN payment_type TEXT DEFAULT 'cash'"))
        if "discount" not in columns:
            db.execute(text("ALTER TABLE orders ADD COLUMN discount FLOAT DEFAULT 0.0"))
        if "cash_paid" not in columns:
            db.execute(text("ALTER TABLE orders ADD COLUMN cash_paid FLOAT DEFAULT 0.0"))
        db.commit()


def update_status(db: Session, order_id: int, status: str):
    status = status.upper()
    if status not in models.ALL_STATUSES:
        return None
    order = get_order(db, order_id)
    if not order:
        return None
    order.status = status
    if status in models.CLOSED_STATUSES:
        order.closed_at = models.utcnow()

    # Notify the customer once, the first time this order becomes READY —
    # only if the Table Number field was actually used to enter a mobile number.
    if status == "READY" and not order.sms_sent and models.looks_like_phone_number(order.table_no):
        message = f"Your order {order.order_number} is ready! Please collect it."
        sent = notifications.send_sms(order.table_no, message)
        if sent:
            order.sms_sent = True

    db.commit()
    db.refresh(order)
    return _serialize_order(order, db)

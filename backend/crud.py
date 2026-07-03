import json
from sqlalchemy.orm import Session
from sqlalchemy import or_

import models
import schemas
import notifications

ORDER_NUMBER_OFFSET = 1000  # so orders read as ORD-1001, ORD-1002 ...

DEFAULT_MENU = [
    ("Paneer Butter Masala", "Main", 9.5),
    ("Butter Chicken", "Main", 10.5),
    ("Veg Biryani", "Main", 8.0),
    ("Chicken Biryani", "Main", 9.5),
    ("Dal Makhani", "Main", 7.5),
    ("Tandoori Roti", "Bread", 1.5),
    ("Butter Naan", "Bread", 2.0),
    ("Garlic Naan", "Bread", 2.5),
    ("Steamed Rice", "Sides", 3.0),
    ("Spring Rolls", "Starters", 5.5),
    ("Chicken 65", "Starters", 6.5),
    ("Paneer Tikka", "Starters", 6.5),
    ("Gulab Jamun", "Dessert", 3.5),
    ("Ice Cream", "Dessert", 3.0),
    ("Masala Chai", "Beverages", 2.0),
    ("Cold Coffee", "Beverages", 3.0),
    ("Soft Drink", "Beverages", 2.0),
    ("Bottled Water", "Beverages", 1.0),
    ("Pasta Alfredo", "Main", 8.5),
    ("Margherita Pizza", "Main", 9.0),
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


def _serialize_order(order: models.Order) -> schemas.OrderOut:
    return schemas.OrderOut(
        id=order.id,
        order_number=order.order_number,
        table_no=order.table_no,
        is_mobile=models.looks_like_phone_number(order.table_no),
        items=json.loads(order.items),
        status=order.status,
        notes=order.notes,
        created_at=order.created_at,
        updated_at=order.updated_at,
    )


def create_order(db: Session, order_in: schemas.OrderCreate) -> schemas.OrderOut:
    order = models.Order(
        order_number="TEMP",
        table_no=order_in.table_no,
        items=json.dumps([item.model_dump() for item in order_in.items]),
        status="PENDING",
        notes=order_in.notes,
    )
    db.add(order)
    db.flush()  # get the auto-increment id without committing yet
    order.order_number = f"ORD-{order.id + ORDER_NUMBER_OFFSET}"
    db.commit()
    db.refresh(order)
    return _serialize_order(order)


def get_active_orders(db: Session):
    orders = (
        db.query(models.Order)
        .filter(~models.Order.status.in_(models.CLOSED_STATUSES))
        .order_by(models.Order.created_at.asc())
        .all()
    )
    return [_serialize_order(o) for o in orders]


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
    return [_serialize_order(o) for o in orders]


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
            revenue += menu_prices.get(it.name, 0.0) * it.qty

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
    return _serialize_order(order)

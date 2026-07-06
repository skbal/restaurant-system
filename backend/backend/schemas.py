from typing import List, Optional
from datetime import datetime
from pydantic import BaseModel, Field


class OrderItemIn(BaseModel):
    name: str
    qty: int = Field(gt=0)
    notes: Optional[str] = None


class OrderCreate(BaseModel):
    table_no: str = "1"
    items: List[OrderItemIn]
    payment_type: str = "cash"
    discount: float = 0.0
    cash_paid: float = 0.0
    notes: Optional[str] = None
    initial_status: Optional[str] = None


class StatusUpdate(BaseModel):
    status: str


class OrderOut(BaseModel):
    id: int
    order_number: str
    table_no: str
    is_mobile: bool = False
    items: List[OrderItemIn]
    status: str
    payment_type: str
    discount: float
    cash_paid: float
    change_due: float
    subtotal: float
    tax: float
    total: float
    notes: Optional[str] = None
    created_at: datetime
    updated_at: datetime

    class Config:
        from_attributes = True


class MenuItemOut(BaseModel):
    id: int
    name: str
    category: str
    price: float
    available: bool

    class Config:
        from_attributes = True

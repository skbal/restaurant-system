# Restaurant Live Order Counter

A live, two-screen order coordination system for a restaurant counter:

- **Front Desk** (`/frontdesk`) — take new orders from a menu, auto-generates an
  order number, and can change any order to any status (including cancel/close).
- **Kitchen** (`/kitchen`) — a live ticket board (Pending / Preparing / Ready)
  that kitchen staff use to advance orders through prep.

Both screens **auto-refresh every 5 seconds** by polling the backend, so
either screen reflects changes made on the other within 5 seconds — no
manual reload needed.

Once an order is marked **Closed** or **Cancelled** from the Front Desk, it is
immediately removed from both the Front Desk board and the Kitchen board
(it stays in the database for history, it just no longer shows as "active").

## Project structure

```
restaurant-system/
│
├── backend/
│   ├── main.py            FastAPI app: pages + REST API
│   ├── database.py        SQLAlchemy engine/session
│   ├── models.py          Order + MenuItem tables, status constants
│   ├── schemas.py         Pydantic request/response models
│   ├── crud.py            DB operations + default menu seed data
│   ├── templates/
│   │   ├── frontdesk.html Front desk UI (order form + status board)
│   │   └── kitchen.html   Kitchen ticket board UI
│   └── static/            (reserved for future assets)
│
├── requirements.txt
├── docker-compose.yml
├── Dockerfile
└── README.md
```

## How ordering works

1. **Front Desk** picks a table number, taps items from the menu (with +/− quantity
   steppers), optionally adds a note, and places the order.
2. The backend assigns an **order number automatically** (`ORD-1001`, `ORD-1002`, ...).
3. The order appears immediately (within 5s) on the **Kitchen** board under **Pending**.
4. Kitchen taps **Start Preparing** → order moves to **Preparing**, then
   **Mark Ready** → order moves to **Ready**. These changes show up on the
   Front Desk board automatically.
5. Front Desk can also directly set an order to any status
   (`PENDING`, `PREPARING`, `READY`, `SERVED`) using the status buttons on
   each ticket, or **Cancel** it.
6. When the order is done, Front Desk taps **Close Order** — it disappears
   from both screens instantly.

## Order statuses

| Status      | Set by            | Meaning                          |
|-------------|-------------------|-----------------------------------|
| PENDING     | auto on creation  | Just placed, not started          |
| PREPARING   | Kitchen / Front Desk | Kitchen is cooking it           |
| READY       | Kitchen / Front Desk | Ready to serve/pick up          |
| SERVED      | Front Desk         | Delivered to the table            |
| CLOSED      | Front Desk ("Close Order") | Done — removed from both boards |
| CANCELLED   | Front Desk ("Cancel")      | Cancelled — removed from both boards |

## SMS notification when an order is ready

There's no separate phone number field. Instead, the **Table Number** field
doubles as the destination: enter a normal table number as usual (e.g. `5`),
or enter a customer's mobile number instead (e.g. `+15551234567`) — the app
automatically detects which one it is (7+ digits = mobile number, optional
leading `+`).

If a mobile number was entered, the customer automatically gets a text the
moment the order's status becomes **READY** — whether that happens via the
Kitchen "Mark Ready" button or a Front Desk status button. Each order only
sends this SMS once, even if its status changes back and forth. Tickets
show `MOBILE <number> · 📱 SMS on ready` instead of `TABLE <n>` so staff can
tell at a glance which orders will trigger a text.

This uses [Twilio](https://www.twilio.com) to actually send the text message.

### One-time setup

1. Create a free Twilio account at twilio.com and get a Twilio phone number
   (trial accounts get a free number and some free credit).
2. From the [Twilio Console](https://console.twilio.com), copy your **Account SID**
   and **Auth Token**.
3. Copy `.env.example` to `.env` in the project root and fill in your values:
   ```bash
   cp .env.example .env
   ```
   ```
   TWILIO_ACCOUNT_SID=ACxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx
   TWILIO_AUTH_TOKEN=your_auth_token_here
   TWILIO_FROM_NUMBER=+15551234567
   ```
4. Restart the app (`docker compose up --build -d` picks up `.env` automatically).

If these variables aren't set, order status changes still work exactly the
same — the app just logs `[SMS] Not configured — would have sent to ...`
instead of actually sending, so nothing breaks if you don't set this up.

### Running without Docker

Export the same three variables before starting uvicorn:
```bash
export TWILIO_ACCOUNT_SID=ACxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx
export TWILIO_AUTH_TOKEN=your_auth_token_here
export TWILIO_FROM_NUMBER=+15551234567
uvicorn main:app --host 0.0.0.0 --port 8000
```

### Trial account note

Twilio trial accounts can only send SMS to phone numbers you've **verified**
in the Twilio Console (Console → Phone Numbers → Verified Caller IDs) until
you upgrade to a paid account. This is a Twilio restriction, not something
in this app.

## Menu

A default menu is seeded automatically on first run (see `DEFAULT_MENU` in
`backend/crud.py`). Edit that list (name, category, price) to match your
restaurant, or extend `models.MenuItem` / add an admin endpoint if you want
to manage the menu from the UI later.

## Running with Docker (recommended)

```bash
docker compose up --build
```

Then visit:
- Front Desk: `http://<host-ip>:8000/frontdesk`
- Kitchen: `http://<host-ip>:8000/kitchen`

The SQLite database (`restaurant.db`) is mounted as a volume so data
persists across container restarts.

## Running without Docker

```bash
sudo apt update
sudo apt install python3 python3-pip git -y

pip3 install -r requirements.txt

cd backend
uvicorn main:app --host 0.0.0.0 --port 8000
```

Then visit the same URLs as above.

## API reference

| Method | Path                          | Purpose                          |
|--------|--------------------------------|-----------------------------------|
| GET    | `/api/menu`                   | List available menu items         |
| GET    | `/api/orders`                 | List active (non-closed) orders   |
| POST   | `/api/orders`                 | Create a new order                |
| PATCH  | `/api/orders/{id}/status`     | Change an order's status          |
| POST   | `/api/orders/{id}/close`      | Close an order (shortcut)         |

## Notes / next steps

- This version uses simple polling (every 5s) rather than WebSockets, per the
  "refresh every 5 sec" requirement — it's simpler to deploy and debug on a
  single EC2 box. If you want instant (sub-second) sync instead, a WebSocket
  broadcast (`ws.py`) can be added later without changing the UI structure much.
- The database schema in this version differs from any earlier version you
  may have had — it now includes `order_number`, `items` (JSON), `notes`,
  `sms_sent`, and timestamps. If you have an old `restaurant.db`, delete it
  before first run so the new schema/tables get created cleanly.

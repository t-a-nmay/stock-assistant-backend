# Stock Assistant — Backend

FastAPI backend for the AI-powered stock market chat assistant. Handles authentication, LLM intent parsing via Grok, live stock data fetching from Alpha Vantage, chat session management via Supabase, and real-time streaming responses over SSE.

---

## Table of Contents

- [Tech Stack](#tech-stack)
- [Architecture](#architecture)
- [Project Structure](#project-structure)
- [Prerequisites](#prerequisites)
- [Local Setup](#local-setup)
- [Environment Variables](#environment-variables)
- [Supabase Setup](#supabase-setup)
- [Running the Server](#running-the-server)
- [Testing](#testing)
- [API Reference](#api-reference)
- [SSE Streaming Protocol](#sse-streaming-protocol)
- [Design Decisions](#design-decisions)
- [Deployment](#deployment)
- [Contributing](#contributing)

---

## Tech Stack

| Layer | Technology |
|---|---|
| Framework | FastAPI 0.111 |
| Language | Python 3.11+ |
| LLM | xAI Grok (`grok-3` / `grok-3-mini`) |
| Stock Data | Alpha Vantage REST API |
| Database / Auth | Supabase (PostgreSQL + Auth) |
| HTTP Client | httpx (async) |
| Data Validation | Pydantic v2 |
| Server | Uvicorn with ASGI |

---

## Architecture

```
Client (Next.js)
      │
      │  POST /api/chat/stream  (SSE)
      │  POST /api/chat         (REST)
      ▼
┌─────────────────────────────────────────┐
│              FastAPI App                │
│                                         │
│  /api/auth/*   →  auth router           │
│  /api/*        →  chat router           │
│  /api/chat/stream → streaming endpoint  │
└────────────┬────────────────────────────┘
             │
     ┌───────┼───────────────┐
     ▼       ▼               ▼
  Grok    Alpha Vantage   Supabase
  (intent  (price/history  (sessions +
  parsing)  /company data)  messages +
                            auth)
```

**Critical design constraint:** The LLM (Grok) is used **only** to parse intent and extract ticker symbols from natural language. It never returns financial figures. All stock data is fetched independently by the backend from Alpha Vantage. This guarantees data accuracy and prevents hallucinated prices.

---

## Project Structure

```
backend/
├── main.py                      # App entry point, CORS, SSE streaming endpoint
├── auth.py                      # Supabase auth logic (register, login, JWT dependency)
├── schemas.py                   # All Pydantic models (request/response shapes)
├── requirements.txt
├── .env.example                 # Environment variable template
├── test_integration.py          # Integration tests (run before starting server)
│
├── routers/
│   ├── auth.py                  # POST /api/auth/register, /api/auth/login
│   └── chat.py                  # POST /api/chat, GET /api/history/{id},
│                                #   session CRUD endpoints
│
└── services/
    ├── llm_service.py           # Grok API — parse_intent(), generate_summary()
    ├── stock_service.py         # Alpha Vantage — price, history, company info
    └── supabase_service.py      # Session + message persistence
```

---

## Prerequisites

- Python **3.11 or higher**
- A [Supabase](https://supabase.com) project (free tier works)
- An [xAI Grok API key](https://console.x.ai) (for LLM)
- An [Alpha Vantage API key](https://www.alphavantage.co/support/#api-key) (free tier: 25 requests/day)

---

## Local Setup

### 1. Clone the repository

```bash
git clone https://github.com/your-username/stock-assistant.git
cd stock-assistant/backend
```

### 2. Create a virtual environment

```bash
python -m venv venv

# macOS / Linux
source venv/bin/activate

# Windows
venv\Scripts\activate
```

### 3. Install dependencies

```bash
pip install -r requirements.txt
```

### 4. Configure environment variables

```bash
cp .env.example .env
```

Open `.env` and fill in your keys (see [Environment Variables](#environment-variables) below).

### 5. Set up Supabase tables

Run the SQL migration in your Supabase project (see [Supabase Setup](#supabase-setup) below).

### 6. Run integration tests

Before starting the server, verify all external services are connected:

```bash
python test_integration.py
```

All tests should show green checkmarks. Fix any failures before proceeding.

### 7. Start the server

```bash
uvicorn main:app --reload --port 8000
```

The API is now available at `http://localhost:8000`. Interactive docs at `http://localhost:8000/docs`.

---

## Environment Variables

Copy `.env.example` to `.env` and fill in each value:

```env
# LLM — xAI Grok
GROK_API_KEY=your_grok_api_key_here

# Stock data — Alpha Vantage
ALPHA_VANTAGE_API_KEY=your_alphavantage_key_here

# Supabase
SUPABASE_URL=https://your-project.supabase.co
SUPABASE_KEY=your_supabase_anon_key_here
```

| Variable | Where to get it | Required |
|---|---|---|
| `GROK_API_KEY` | [console.x.ai](https://console.x.ai) → API Keys | Yes |
| `ALPHA_VANTAGE_API_KEY` | [alphavantage.co](https://www.alphavantage.co/support/#api-key) | Yes |
| `SUPABASE_URL` | Supabase dashboard → Settings → API → Project URL | Yes |
| `SUPABASE_KEY` | Supabase dashboard → Settings → API → `anon` `public` key | Yes |

> **Never commit your `.env` file.** It is already listed in `.gitignore`.

---

## Supabase Setup

### 1. Enable Email Auth

In your Supabase dashboard go to **Authentication → Providers → Email** and make sure it is enabled.

### 2. Run the database migration

Go to **SQL Editor** in your Supabase dashboard and run the following:

```sql
-- Chat sessions (one per conversation thread)
CREATE TABLE IF NOT EXISTS chat_sessions (
  id          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  user_id     UUID NOT NULL REFERENCES auth.users(id) ON DELETE CASCADE,
  title       TEXT NOT NULL DEFAULT 'New Analysis',
  created_at  TIMESTAMPTZ DEFAULT now()
);

-- Chat messages (belongs to a session)
CREATE TABLE IF NOT EXISTS chat_messages (
  id          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  session_id  UUID NOT NULL REFERENCES chat_sessions(id) ON DELETE CASCADE,
  role        TEXT NOT NULL CHECK (role IN ('user', 'assistant')),
  content     TEXT NOT NULL,
  created_at  TIMESTAMPTZ DEFAULT now()
);

-- Indexes for fast lookups
CREATE INDEX ON chat_sessions (user_id, created_at DESC);
CREATE INDEX ON chat_messages (session_id, created_at);
```

### 3. Row Level Security (RLS)

Enable RLS so users can only access their own data:

```sql
-- Enable RLS on both tables
ALTER TABLE chat_sessions  ENABLE ROW LEVEL SECURITY;
ALTER TABLE chat_messages  ENABLE ROW LEVEL SECURITY;

-- Sessions: users can only see/modify their own sessions
CREATE POLICY "Users can manage their own sessions"
  ON chat_sessions FOR ALL
  USING (auth.uid() = user_id);

-- Messages: users can only see messages in their own sessions
CREATE POLICY "Users can manage messages in their sessions"
  ON chat_messages FOR ALL
  USING (
    session_id IN (
      SELECT id FROM chat_sessions WHERE user_id = auth.uid()
    )
  );
```

> If you are testing without a logged-in user (e.g. during development), you can temporarily disable RLS with `ALTER TABLE chat_sessions DISABLE ROW LEVEL SECURITY;` and re-enable it before deploying.

---

## Running the Server

### Development (with hot reload)

```bash
uvicorn main:app --reload --port 8000
```

### Production

```bash
uvicorn main:app --host 0.0.0.0 --port 8000 --workers 4
```

### With Docker

```bash
# Build image
docker build -t stock-assistant-backend .

# Run container
docker run -p 8000:8000 --env-file .env stock-assistant-backend
```

> A `Dockerfile` is not included yet. See [Deployment](#deployment) for a template.

---

### Manual endpoint testing with curl

**Health check:**
```bash
curl http://localhost:8000/health
```

**Register a user:**
```bash
curl -X POST http://localhost:8000/api/auth/register \
  -H "Content-Type: application/json" \
  -d '{"email": "test@example.com", "password": "yourpassword123"}'
```

**Login:**
```bash
curl -X POST http://localhost:8000/api/auth/login \
  -H "Content-Type: application/json" \
  -d '{"email": "test@example.com", "password": "yourpassword123"}'
```

**Non-streaming chat:**
```bash
curl -X POST http://localhost:8000/api/chat \
  -H "Content-Type: application/json" \
  -d '{"message": "What is the price of AAPL?"}'
```

**Streaming chat (SSE):**
```bash
curl -N -X POST http://localhost:8000/api/chat/stream \
  -H "Content-Type: application/json" \
  -d '{"message": "Compare Apple and Microsoft for the last 7 days"}'
```

**Interactive API docs:**

Open `http://localhost:8000/docs` in your browser for the full Swagger UI.

---

## API Reference

### Auth

| Method | Endpoint | Body | Description |
|---|---|---|---|
| `POST` | `/api/auth/register` | `{ email, password }` | Register a new user |
| `POST` | `/api/auth/login` | `{ email, password }` | Login, returns JWT |

**Login response:**
```json
{
  "access_token": "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9...",
  "user": {
    "id": "uuid",
    "email": "user@example.com"
  }
}
```

---

### Sessions

| Method | Endpoint | Description |
|---|---|---|
| `POST` | `/api/sessions` | Create a new session |
| `GET` | `/api/sessions/{user_id}` | List all sessions for a user |
| `PATCH` | `/api/sessions/{session_id}` | Rename a session |
| `DELETE` | `/api/sessions/{session_id}` | Delete a session and all its messages |

**Create session — request:**
```json
{ "user_id": "uuid", "title": "My Analysis" }
```

**List sessions — response:**
```json
[
  { "id": "uuid", "title": "Apple vs Tesla", "created_at": "2024-05-01T10:00:00Z" }
]
```

---

### Chat

| Method | Endpoint | Description |
|---|---|---|
| `POST` | `/api/chat` | Standard REST chat (full response at once) |
| `POST` | `/api/chat/stream` | Streaming SSE chat (recommended) |
| `GET` | `/api/history/{session_id}` | Fetch message history for a session |

**Chat request body (both endpoints):**
```json
{
  "message": "Compare TCS and Infosys for the last 14 days",
  "session_id": "uuid-optional",
  "user_id": "uuid-optional"
}
```

**Chat REST response:**
```json
{
  "session_id": "uuid",
  "message_id": "uuid",
  "intent": "compare",
  "render_type": "table",
  "text": "Comparing **TCS.BSE and INFY.BSE** over 14 days:",
  "stocks": [
    {
      "symbol": "TCS.BSE",
      "price": 3842.50,
      "change": 12.30,
      "change_percent": 0.32,
      "volume": 1204500,
      "name": null
    }
  ],
  "historical": {
    "TCS.BSE": [
      { "date": "2024-04-18", "open": 3810.0, "high": 3855.0, "low": 3800.0, "close": 3842.5, "volume": 1204500 }
    ]
  },
  "company": null,
  "created_at": "2024-05-01T10:00:00Z"
}
```

**`render_type` values and what they mean:**

| `render_type` | Intent | Frontend renders |
|---|---|---|
| `"price"` | price | Price cards with change badges |
| `"chart"` | history | Line chart of closing prices |
| `"table"` | compare | Comparison table + multi-line chart |
| `"company"` | summary | Company info card + stats |
| `"text"` | unknown | Plain text only |

---

### Health

| Method | Endpoint | Description |
|---|---|---|
| `GET` | `/health` | Returns `{ "status": "ok" }` |

---

## SSE Streaming Protocol

The `/api/chat/stream` endpoint streams newline-delimited Server-Sent Events. Each event is a JSON object with a `type` and `payload` field.

**Event sequence for a typical request:**

```
data: {"type":"intent",    "payload":{"intent":"compare","symbols":["AAPL","MSFT"],"render_type":"table"}}

data: {"type":"token",     "payload":"Comparing "}
data: {"type":"token",     "payload":"**AAPL "}
data: {"type":"token",     "payload":"and MSFT** "}
... (more tokens)

data: {"type":"stocks",    "payload":[{"symbol":"AAPL","price":189.5,...}]}
data: {"type":"historical","payload":{"AAPL":[...],"MSFT":[...]}}

data: {"type":"done",      "payload":{"session_id":"uuid","message_id":"uuid"}}
```

**All event types:**

| Type | Payload | When it fires |
|---|---|---|
| `intent` | `{ intent, symbols, render_type }` | Immediately after LLM parses intent — lets the UI show the right skeleton before data arrives |
| `token` | `"partial string"` | One word at a time as the text response is built |
| `stocks` | `[StockPrice, ...]` | After all price data is fetched |
| `historical` | `{ symbol: [HistoricalPoint] }` | After historical data is fetched |
| `company` | `CompanyInfo` | Summary intent only |
| `done` | `{ session_id, message_id }` | Stream complete, data persisted |
| `error` | `"error message string"` | On any failure — always check for this |

**Consuming the stream in JavaScript:**
```javascript
const res = await fetch("/api/chat/stream", {
  method: "POST",
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify({ message: "Price of AAPL" }),
});

const reader = res.body.getReader();
const decoder = new TextDecoder();

while (true) {
  const { done, value } = await reader.read();
  if (done) break;

  const lines = decoder.decode(value).split("\n");
  for (const line of lines) {
    if (!line.startsWith("data: ")) continue;
    const { type, payload } = JSON.parse(line.slice(6));
    // handle type: "intent" | "token" | "stocks" | "historical" | "company" | "done" | "error"
  }
}
```

---

## Design Decisions

**LLM as intent parser only** — Grok is constrained to outputting structured JSON (`intent` + `symbols` + `days` + `summary_requested`). It has no access to financial figures at any point. This means the system is immune to hallucinated prices, is fully auditable, and the LLM can be swapped without changing the rest of the codebase.

**SSE over WebSockets** — Server-Sent Events are unidirectional (server → client) and work natively with FastAPI's `StreamingResponse`. They require no additional library, reconnect automatically in browsers, and are simpler to debug than WebSocket connections. Since the client only sends one message and the server streams back, SSE is the right fit.

**`render_type` emitted as the first SSE event** — The frontend receives the `intent` event before any tokens or data. This lets the UI immediately render the correct skeleton/placeholder (price card outline, chart placeholder, etc.) while data is still being fetched, making the experience feel faster.

**Parallel data fetching for compare and summary** — For `compare`, price fetches and all historical fetches run concurrently with `asyncio.create_task`. For `summary`, company info, current price, and historical data are all fetched in parallel. This cuts latency significantly compared to sequential calls.

**Supabase is non-blocking** — All `supabase_service` calls are fire-and-forget (return `bool`). A Supabase failure never raises an exception that would break the chat response. The app works in read-only/stateless mode if Supabase is not configured.

**`render_type` not `data_type`** — The field was intentionally named `render_type` to make it clear this is a frontend rendering instruction, not a description of the underlying data format.

---

## Deployment

### Environment variables for production

Set the same variables from `.env.example` in your hosting platform's environment config. Additionally, update the CORS origin in `main.py`:

```python
app.add_middleware(
    CORSMiddleware,
    allow_origins=["https://your-frontend-domain.com"],  # change this
    ...
)
```

### Dockerfile

```dockerfile
FROM python:3.11-slim

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

EXPOSE 8000

CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "2"]
```

### Recommended platforms

- **Railway** — connect GitHub repo, set env vars, auto-deploys on push
- **Render** — free tier available, set start command to `uvicorn main:app --host 0.0.0.0 --port $PORT`
- **Fly.io** — good for low-latency global deployments

### Alpha Vantage rate limits

The free tier allows 25 API calls per day and 5 per minute. For production:
- Cache stock responses in Supabase or Redis with a 5–15 minute TTL
- Upgrade to a paid Alpha Vantage plan, or switch to a higher-limit provider like Polygon.io or Yahoo Finance

---

## .gitignore

Make sure your `.gitignore` includes:

```
.env
venv/
__pycache__/
*.pyc
*.pyo
```

from dotenv import load_dotenv
load_dotenv()

import json
import uuid
import asyncio
from fastapi import FastAPI, Depends
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from routers import chat as chat_router
from routers import auth as auth_router
from schemas import ChatRequest
from services import llm_service, stock_service, supabase_service

app = FastAPI(title="Stock Assistant API", version="2.0.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3000"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth_router.router, prefix="/api/auth", tags=["auth"])
app.include_router(chat_router.router, prefix="/api", tags=["chat"])


# ── Streaming SSE endpoint ────────────────────────────────────────────────────

@app.post("/api/chat/stream")
async def chat_stream(req: ChatRequest):
    """
    Streaming version of /api/chat.
    Emits Server-Sent Events (SSE):

      data: {"type":"intent",   "payload": { intent, symbols, render_type }}
      data: {"type":"token",    "payload": "partial text..."}
      data: {"type":"stocks",   "payload": [...]}
      data: {"type":"historical","payload": {...}}
      data: {"type":"company",  "payload": {...}}
      data: {"type":"done",     "payload": { session_id, message_id }}
      data: {"type":"error",    "payload": "message"}
    """

    async def event_stream():
        def sse(type_: str, payload) -> str:
            return f"data: {json.dumps({'type': type_, 'payload': payload})}\n\n"

        session_id = req.session_id
        if not session_id:
            session_id = supabase_service.create_session(req.user_id or "anonymous") or str(uuid.uuid4())

        supabase_service.save_message(session_id, "user", req.message)

        # 1. Parse intent
        try:
            intent = await llm_service.parse_intent(req.message)
        except ValueError as e:
            yield sse("error", str(e))
            return

        # Map intent → render_type
        RENDER_MAP = {
            "price": "price",
            "history": "chart",
            "compare": "table",
            "summary": "company",
            "unknown": "text",
        }
        render_type = RENDER_MAP.get(intent.intent, "text")

        # 2. Emit intent immediately so frontend can show the right skeleton
        yield sse("intent", {
            "intent": intent.intent,
            "symbols": intent.symbols,
            "render_type": render_type,
        })

        if intent.intent == "unknown" or not intent.symbols:
            fallback = (
                "I can help with stock prices, historical trends, comparisons, and company summaries.\n\n"
                "Try asking:\n"
                "- *What is the price of AAPL?*\n"
                "- *Show me Tesla for the last 7 days*\n"
                "- *Compare MSFT and GOOGL*\n"
                "- *Give me a summary of Reliance*"
            )
            for word in fallback.split(" "):
                yield sse("token", word + " ")
                await asyncio.sleep(0.015)
            yield sse("done", {"session_id": session_id, "message_id": str(uuid.uuid4())})
            return

        # 3. Fetch stock data (parallel where possible) and stream tokens + structured data
        message_id = str(uuid.uuid4())
        full_text = ""

        try:
            if intent.intent == "price":
                stocks = await stock_service.get_multiple_prices(intent.symbols)
                if not stocks:
                    yield sse("error", "Could not fetch price data.")
                    return
                text = f"Current price for **{', '.join(s.symbol for s in stocks)}**:\n" + "\n".join(
                    f"- **{s.symbol}**: ${s.price:.2f} ({s.change_percent:+.2f}%)" for s in stocks
                )
                # Stream text tokens
                for word in text.split(" "):
                    yield sse("token", word + " ")
                    await asyncio.sleep(0.015)
                # Then push structured data
                yield sse("stocks", [s.dict() for s in stocks])
                full_text = text

            elif intent.intent == "history":
                symbol = intent.symbols[0]
                historical = await stock_service.get_historical(symbol, intent.days or 7)
                base_text = f"Here is the **{intent.days}-day** price history for **{symbol}**."

                for word in base_text.split(" "):
                    yield sse("token", word + " ")
                    await asyncio.sleep(0.015)

                # Stream LLM summary tokens if requested
                if intent.summary_requested:
                    price_data = {"price": historical[-1].close, "change_percent": 0}
                    hist_dicts = [h.dict() for h in historical]
                    summary = await llm_service.generate_summary(symbol, price_data, hist_dicts)
                    yield sse("token", "\n\n")
                    for word in summary.split(" "):
                        yield sse("token", word + " ")
                        await asyncio.sleep(0.02)
                    base_text += "\n\n" + summary

                yield sse("historical", {symbol: [h.dict() for h in historical]})
                full_text = base_text

            elif intent.intent == "compare":
                # Fetch prices and history in parallel
                price_task = asyncio.create_task(stock_service.get_multiple_prices(intent.symbols))
                hist_tasks = {
                    sym: asyncio.create_task(stock_service.get_historical(sym, intent.days or 7))
                    for sym in intent.symbols
                }
                stocks = await price_task
                historical = {}
                for sym, task in hist_tasks.items():
                    hist = await task
                    historical[sym] = [h.dict() for h in hist]

                text = f"Comparing **{', '.join(s.symbol for s in stocks)}** over {intent.days} days:"
                if intent.summary_requested:
                    for s in stocks:
                        text += f"\n- **{s.symbol}**: ${s.price:.2f} ({s.change_percent:+.2f}%)"

                for word in text.split(" "):
                    yield sse("token", word + " ")
                    await asyncio.sleep(0.015)

                yield sse("stocks", [s.dict() for s in stocks])
                yield sse("historical", historical)
                full_text = text

            elif intent.intent == "summary":
                symbol = intent.symbols[0]
                # Fetch company info + price + history in parallel
                company_task = asyncio.create_task(stock_service.get_company_info(symbol))
                price_task = asyncio.create_task(stock_service.get_current_price(symbol))
                hist_task = asyncio.create_task(stock_service.get_historical(symbol, 30))

                company = await company_task
                price_obj = await price_task
                historical = await hist_task

                price_dict = {"price": price_obj.price, "change_percent": price_obj.change_percent}
                hist_dicts = [h.dict() for h in historical]
                summary = await llm_service.generate_summary(symbol, price_dict, hist_dicts)

                text = f"**{company.name} ({company.symbol})**\n\n{summary}"
                if company.sector:
                    text += f"\n\n**Sector:** {company.sector} | **Industry:** {company.industry}"

                for word in text.split(" "):
                    yield sse("token", word + " ")
                    await asyncio.sleep(0.02)

                yield sse("stocks", [price_obj.dict()])
                yield sse("company", company.dict())
                full_text = text

        except Exception as e:
            yield sse("error", f"Error fetching stock data: {str(e)}")
            return

        # 4. Persist + finalize
        supabase_service.save_message(session_id, "assistant", full_text)
        if not req.session_id:
            supabase_service.update_session_title(session_id, req.message[:50].strip())

        yield sse("done", {"session_id": session_id, "message_id": message_id})

    return StreamingResponse(event_stream(), media_type="text/event-stream")


@app.get("/health")
async def health():
    return {"status": "ok"}
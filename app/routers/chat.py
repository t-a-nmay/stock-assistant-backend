import uuid
from fastapi import APIRouter, HTTPException
from schemas import (
    ChatRequest, ChatResponse,
    CreateSessionRequest, UpdateSessionRequest,
    SessionOut, MessageOut,
)
from services import llm_service, stock_service, supabase_service

router = APIRouter()


# ── Session endpoints ─────────────────────────────────────────────────────────

@router.post("/sessions", response_model=SessionOut)
async def create_session(req: CreateSessionRequest):
    """Create a new chat session for a user."""
    session_id = supabase_service.create_session(req.user_id, req.title)
    if not session_id:
        raise HTTPException(status_code=500, detail="Failed to create session.")
    sessions = supabase_service.get_sessions(req.user_id)
    session = next((s for s in sessions if s["id"] == session_id), None)
    if not session:
        raise HTTPException(status_code=500, detail="Session created but not retrievable.")
    return SessionOut(**session)


@router.get("/sessions/{user_id}", response_model=list[SessionOut])
async def list_sessions(user_id: str):
    """List all sessions for a user, newest first."""
    sessions = supabase_service.get_sessions(user_id)
    return [SessionOut(**s) for s in sessions]


@router.patch("/sessions/{session_id}", response_model=dict)
async def rename_session(session_id: str, req: UpdateSessionRequest):
    """Rename a session title."""
    success = supabase_service.update_session_title(session_id, req.title)
    if not success:
        raise HTTPException(status_code=500, detail="Failed to update session title.")
    return {"ok": True}


@router.delete("/sessions/{session_id}", response_model=dict)
async def delete_session(session_id: str):
    """
    Delete a session and all its messages.
    ON DELETE CASCADE in Supabase handles message cleanup automatically.
    """
    success = supabase_service.delete_session(session_id)
    if not success:
        raise HTTPException(status_code=500, detail="Failed to delete session.")
    return {"ok": True}


# ── Chat endpoint ─────────────────────────────────────────────────────────────

@router.post("/chat", response_model=ChatResponse)
async def chat(req: ChatRequest):
    # 1. Resolve or create session
    session_id = req.session_id
    if not session_id:
        session_id = supabase_service.create_session(req.user_id)
        if not session_id:
            # Supabase not configured — generate an in-memory ID
            session_id = str(uuid.uuid4())

    # 2. Persist user message
    supabase_service.save_message(session_id, "user", req.message)

    # 3. Parse intent via Grok
    try:
        intent = await llm_service.parse_intent(req.message)
    except ValueError as e:
        raise HTTPException(status_code=502, detail=str(e))

    # 4. Handle unknown intent — render as plain text
    if intent.intent == "unknown" or not intent.symbols:
        reply = ChatResponse(
            session_id=session_id,
            message_id=str(uuid.uuid4()),
            intent="unknown",
            render_type="text",
            text=(
                "I can help with stock prices, historical trends, comparisons, and company summaries.\n\n"
                "Try asking:\n"
                "- *What is the price of AAPL?*\n"
                "- *Show me Tesla for the last 7 days*\n"
                "- *Compare MSFT and GOOGL*\n"
                "- *Give me a summary of Reliance*"
            ),
        )
        supabase_service.save_message(session_id, "assistant", reply.text)
        return reply

    # 5. Fetch stock data and build response based on intent
    try:
        if intent.intent == "price":
            # render_type = "price" → frontend shows price cards with change badges
            stocks = await stock_service.get_multiple_prices(intent.symbols)
            if not stocks:
                raise ValueError("Could not fetch price data.")
            text = f"Current price for **{', '.join(s.symbol for s in stocks)}**:\n" + "\n".join(
                f"- **{s.symbol}**: ${s.price:.2f} ({s.change_percent:+.2f}%)" for s in stocks
            )
            reply = ChatResponse(
                session_id=session_id,
                message_id=str(uuid.uuid4()),
                intent="price",
                render_type="price",
                text=text,
                stocks=stocks,
            )

        elif intent.intent == "history":
            # render_type = "chart" → frontend renders a line chart
            symbol = intent.symbols[0]
            historical = await stock_service.get_historical(symbol, intent.days or 7)
            text = f"Here is the **{intent.days}-day** price history for **{symbol}**."
            if intent.summary_requested:
                price_data = {"price": historical[-1].close, "change_percent": 0}
                hist_dicts = [h.dict() for h in historical]
                text += "\n\n" + await llm_service.generate_summary(symbol, price_data, hist_dicts)
            reply = ChatResponse(
                session_id=session_id,
                message_id=str(uuid.uuid4()),
                intent="history",
                render_type="chart",
                text=text,
                historical={symbol: [h.dict() for h in historical]},
            )

        elif intent.intent == "compare":
            # render_type = "table" → frontend renders a comparison table + multi-line chart
            stocks = await stock_service.get_multiple_prices(intent.symbols)
            historical: dict = {}
            for sym in intent.symbols:
                hist = await stock_service.get_historical(sym, intent.days or 7)
                historical[sym] = [h.dict() for h in hist]

            text = f"Comparing **{', '.join(s.symbol for s in stocks)}** over {intent.days} days:"
            if intent.summary_requested:
                for s in stocks:
                    text += f"\n- **{s.symbol}**: ${s.price:.2f} ({s.change_percent:+.2f}%)"

            reply = ChatResponse(
                session_id=session_id,
                message_id=str(uuid.uuid4()),
                intent="compare",
                render_type="table",
                text=text,
                stocks=stocks,
                historical=historical,
            )

        elif intent.intent == "summary":
            # render_type = "company" → frontend shows company card + description + stats
            symbol = intent.symbols[0]
            company = await stock_service.get_company_info(symbol)
            price_data_obj = await stock_service.get_current_price(symbol)
            historical = await stock_service.get_historical(symbol, 30)
            price_dict = {
                "price": price_data_obj.price,
                "change_percent": price_data_obj.change_percent,
            }
            hist_dicts = [h.dict() for h in historical]
            summary_text = await llm_service.generate_summary(symbol, price_dict, hist_dicts)
            text = f"**{company.name} ({company.symbol})**\n\n{summary_text}"
            if company.sector:
                text += f"\n\n**Sector:** {company.sector} | **Industry:** {company.industry}"

            reply = ChatResponse(
                session_id=session_id,
                message_id=str(uuid.uuid4()),
                intent="summary",
                render_type="company",
                text=text,
                stocks=[price_data_obj],
                company=company,
            )

        else:
            raise ValueError(f"Unhandled intent: {intent.intent}")

    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Error fetching stock data: {str(e)}")

    # 6. Persist assistant reply
    supabase_service.save_message(session_id, "assistant", reply.text)

    # 7. Auto-title session from first user message (best-effort)
    if not req.session_id:
        title = req.message[:50].strip()
        supabase_service.update_session_title(session_id, title)

    return reply


# ── History endpoint ──────────────────────────────────────────────────────────

@router.get("/history/{session_id}", response_model=dict)
async def get_history(session_id: str):
    """Fetch all messages for a session, oldest first."""
    messages = supabase_service.get_history(session_id)
    return {"session_id": session_id, "messages": messages}
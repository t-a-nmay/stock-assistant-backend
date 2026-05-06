import os
import json
import httpx
from schemas import ParsedIntent

GROK_API_KEY = os.getenv("GROK_API_KEY")
GROK_BASE_URL = "https://api.x.ai/v1/chat/completions"
GROK_MODEL = "grok-3"  # or "grok-3-mini" for faster/cheaper responses

INTENT_PROMPT = """You are an intent parser for a stock market assistant.
Parse the user's query and return ONLY a JSON object with these fields:
- intent: one of "price", "history", "compare", "summary", "unknown"
- symbols: list of uppercase stock ticker symbols (e.g. ["AAPL", "TSLA"])
- days: number of days for historical data (default 7, only relevant for history/compare intent)
- summary_requested: true if user wants a text explanation/summary

Rules:
- "price"   → current price query         e.g. "what is Apple stock price"
- "history" → historical/trend query      e.g. "show me Tesla last 30 days"
- "compare" → comparing 2+ stocks         e.g. "compare AAPL and MSFT"
- "summary" → company overview            e.g. "tell me about Reliance"
- "unknown" → anything not stock-related
- For Indian stocks append .BSE suffix    e.g. RELIANCE.BSE, TCS.BSE, INFY.BSE
- Return ONLY the raw JSON object — no markdown fences, no explanation.

Examples:
User: "What is the current price of Tesla?"
{"intent":"price","symbols":["TSLA"],"days":7,"summary_requested":false}

User: "Show me Apple stock for the last 14 days"
{"intent":"history","symbols":["AAPL"],"days":14,"summary_requested":false}

User: "Compare Infosys and TCS with a summary"
{"intent":"compare","symbols":["INFY.BSE","TCS.BSE"],"days":7,"summary_requested":true}

User: "Give me a summary of Reliance stock"
{"intent":"summary","symbols":["RELIANCE.BSE"],"days":7,"summary_requested":true}
"""


async def _call_grok(system: str, user: str, max_tokens: int = 300, temperature: float = 0.1) -> str:
    """Low-level Grok API call. Returns the raw text content."""
    if not GROK_API_KEY:
        raise ValueError("GROK_API_KEY is not set in environment variables.")

    headers = {
        "Authorization": f"Bearer {GROK_API_KEY}",
        "Content-Type": "application/json",
    }
    payload = {
        "model": GROK_MODEL,
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
        "temperature": temperature,
        "max_tokens": max_tokens,
    }
    async with httpx.AsyncClient(timeout=20) as client:
        resp = await client.post(GROK_BASE_URL, headers=headers, json=payload)
        resp.raise_for_status()
        return resp.json()["choices"][0]["message"]["content"].strip()


async def parse_intent(user_message: str) -> ParsedIntent:
    """
    Ask Grok to classify the user's message into a structured intent.
    Raises ValueError if the LLM returns malformed JSON or is unconfigured.
    """
    try:
        raw = await _call_grok(
            system=INTENT_PROMPT,
            user=user_message,
            max_tokens=200,
            temperature=0.1,
        )
        # Strip any accidental markdown fences
        raw = raw.replace("```json", "").replace("```", "").strip()
        data = json.loads(raw)
        return ParsedIntent(**data)
    except (json.JSONDecodeError, KeyError) as e:
        raise ValueError(f"Grok returned malformed JSON: {e}")


async def generate_summary(symbol: str, price_data: dict, historical_data: list) -> str:
    """
    Ask Grok to write a short human-readable summary of a stock's recent movement.
    Falls back to a plain string if the API call fails.
    """
    recent = historical_data[-7:] if len(historical_data) >= 7 else historical_data
    closes = [p["close"] for p in recent]
    change_pct = ((closes[-1] - closes[0]) / closes[0] * 100) if len(closes) >= 2 else 0

    prompt = f"""Summarize this stock data for {symbol} in 2-3 concise sentences.
Current price: ${price_data.get('price', 'N/A')}
Change today: {price_data.get('change_percent', 0):.2f}%
{len(recent)}-day trend: {change_pct:+.2f}%
Recent closes: {[round(c, 2) for c in closes[-5:]]}
Be factual and brief. Do not give financial advice."""

    try:
        return await _call_grok(
            system="You are a concise financial data analyst. Summarize stock data factually in 2-3 sentences. Never give financial advice.",
            user=prompt,
            max_tokens=150,
            temperature=0.7,
        )
    except Exception:
        # Graceful fallback — never crash the whole response over a summary
        return (
            f"{symbol} is currently trading at ${price_data.get('price', 'N/A')} "
            f"with a {change_pct:+.2f}% change over the past {len(recent)} days."
        )
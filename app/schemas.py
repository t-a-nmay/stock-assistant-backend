from pydantic import BaseModel, EmailStr
from typing import Optional, List, Literal
from datetime import datetime


# ── Auth ──────────────────────────────────────────────────────────────────────

class UserAuth(BaseModel):
    email: EmailStr
    password: str


# ── Sessions ──────────────────────────────────────────────────────────────────

class CreateSessionRequest(BaseModel):
    user_id: str
    title: str = "New Analysis"


class UpdateSessionRequest(BaseModel):
    title: str


class SessionOut(BaseModel):
    id: str
    title: str
    created_at: datetime


# ── Messages ──────────────────────────────────────────────────────────────────

class MessageOut(BaseModel):
    role: str
    content: str
    created_at: datetime


# ── Stock data ────────────────────────────────────────────────────────────────

class StockPrice(BaseModel):
    symbol: str
    price: float
    change: float
    change_percent: float
    volume: int
    name: Optional[str] = None


class HistoricalPoint(BaseModel):
    date: str
    open: float
    high: float
    low: float
    close: float
    volume: int


class CompanyInfo(BaseModel):
    symbol: str
    name: str
    sector: Optional[str] = None
    industry: Optional[str] = None
    description: Optional[str] = None
    pe_ratio: Optional[float] = None
    week_52_high: Optional[float] = None
    week_52_low: Optional[float] = None



class ParsedIntent(BaseModel):
    intent: Literal["price", "history", "compare", "summary", "unknown"]
    symbols: List[str]
    days: Optional[int] = 7
    summary_requested: bool = False


class ChatRequest(BaseModel):
    message: str
    session_id: Optional[str] = None
    user_id: Optional[str] = None   # optional when Supabase not configured


class ChatResponse(BaseModel):
    session_id: str
    message_id: str
    intent: str
    render_type: Literal["text", "price", "chart", "table", "company"]
    text: str
    stocks: Optional[List[StockPrice]] = None
    historical: Optional[dict] = None   # { symbol: [HistoricalPoint dicts] }
    company: Optional[CompanyInfo] = None
    created_at: datetime = datetime.utcnow()
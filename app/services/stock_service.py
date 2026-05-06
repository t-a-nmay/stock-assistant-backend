import os
import asyncio
import httpx
from typing import List
from schemas import StockPrice, HistoricalPoint, CompanyInfo

AV_KEY = os.getenv("ALPHA_VANTAGE_API_KEY")
BASE_URL = "https://www.alphavantage.co/query"


async def get_current_price(symbol: str) -> StockPrice:
    async with httpx.AsyncClient(timeout=15) as client:
        resp = await client.get(BASE_URL, params={
            "function": "GLOBAL_QUOTE",
            "symbol": symbol,
            "apikey": AV_KEY,
        })
        resp.raise_for_status()
        data = resp.json().get("Global Quote", {})

        if not data or "05. price" not in data:
            raise ValueError(f"No price data found for '{symbol}'. Check the ticker.")

        return StockPrice(
            symbol=data.get("01. symbol", symbol),
            price=float(data.get("05. price", 0)),
            change=float(data.get("09. change", 0)),
            change_percent=float(data.get("10. change percent", "0").replace("%", "")),
            volume=int(data.get("06. volume", 0)),
        )


async def get_historical(symbol: str, days: int = 30) -> List[HistoricalPoint]:
    output_size = "compact" if days <= 100 else "full"
    async with httpx.AsyncClient(timeout=20) as client:
        resp = await client.get(BASE_URL, params={
            "function": "TIME_SERIES_DAILY",
            "symbol": symbol,
            "outputsize": output_size,
            "apikey": AV_KEY,
        })
        resp.raise_for_status()
        ts = resp.json().get("Time Series (Daily)", {})

        if not ts:
            raise ValueError(f"No historical data for '{symbol}'.")

        points: List[HistoricalPoint] = []
        for date, vals in sorted(ts.items())[-days:]:
            points.append(HistoricalPoint(
                date=date,
                open=float(vals["1. open"]),
                high=float(vals["2. high"]),
                low=float(vals["3. low"]),
                close=float(vals["4. close"]),
                volume=int(vals["5. volume"]),
            ))
        return points


async def get_company_info(symbol: str) -> CompanyInfo:
    async with httpx.AsyncClient(timeout=15) as client:
        resp = await client.get(BASE_URL, params={
            "function": "OVERVIEW",
            "symbol": symbol,
            "apikey": AV_KEY,
        })
        resp.raise_for_status()
        d = resp.json()

        if not d or "Symbol" not in d:
            raise ValueError(f"No company data for '{symbol}'.")

        return CompanyInfo(
            symbol=d.get("Symbol", symbol),
            name=d.get("Name", symbol),
            sector=d.get("Sector"),
            industry=d.get("Industry"),
            description=d.get("Description"),
            pe_ratio=float(d["PERatio"]) if d.get("PERatio", "None") not in ("None", "-", "") else None,
            week_52_high=float(d["52WeekHigh"]) if d.get("52WeekHigh", "None") not in ("None", "-", "") else None,
            week_52_low=float(d["52WeekLow"]) if d.get("52WeekLow", "None") not in ("None", "-", "") else None,
        )


async def get_multiple_prices(symbols: List[str]) -> List[StockPrice]:
    tasks = [get_current_price(s) for s in symbols]
    results = await asyncio.gather(*tasks, return_exceptions=True)
    return [r for r in results if isinstance(r, StockPrice)]
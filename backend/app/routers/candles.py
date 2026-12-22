import asyncio

from fastapi import APIRouter, Response
from app.schemas import Candle
from app.data.market import fetch_candles_with_source

router = APIRouter(prefix='/api', tags=['trading'])


@router.get('/candles/{symbol}', response_model=list[Candle])
async def get_candles(symbol: str, response: Response = None) -> list[Candle]:
    # Off the event loop (TRADIER-GOVERNOR T3): a sync Tradier fetch.
    sym = symbol.upper()
    rows, adjusted = await asyncio.to_thread(fetch_candles_with_source, sym)
    rows = rows or []
    # CHART-LEVELS-ATR T0: report whether the returned bars are dividend-adjusted
    # (yfinance fallback) or raw (Tradier), captured atomically with `rows`.
    # Absent when no bars were returned or the source is unknown.
    if rows and adjusted is not None and response is not None:
        response.headers['X-Candles-Adjusted'] = 'true' if adjusted else 'false'
    return rows

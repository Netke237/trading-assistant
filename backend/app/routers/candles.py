import asyncio

from fastapi import APIRouter, Response
from app.schemas import Candle
from app.data.market import fetch_candles, candles_adjusted

router = APIRouter(prefix='/api', tags=['trading'])


@router.get('/candles/{symbol}', response_model=list[Candle])
async def get_candles(symbol: str, response: Response = None) -> list[Candle]:
    # Off the event loop (TRADIER-GOVERNOR T3): a sync Tradier fetch.
    sym = symbol.upper()
    rows = await asyncio.to_thread(fetch_candles, sym) or []
    # CHART-LEVELS-ATR T0: say whether the bars are dividend-adjusted (yfinance
    # fallback) or raw (Tradier). Absent when nothing was cached to tag.
    adjusted = candles_adjusted(sym)
    if adjusted is not None and response is not None:
        response.headers['X-Candles-Adjusted'] = 'true' if adjusted else 'false'
    return rows

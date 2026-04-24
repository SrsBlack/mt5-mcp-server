"""
MT5 MCP Server — Full-featured MetaTrader 5 control for Claude Code.

Provides account info, positions, trade history, OHLCV data,
order execution, SL/TP modification, position closing, and visual
chart screenshots (Windows-only).

Runs as a stdio MCP server alongside the TradingView MCP.
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import MetaTrader5 as mt5
from mcp.server.fastmcp import FastMCP

# Screenshot support — optional; only loaded if available (Windows-only deps)
try:
    import win32gui  # type: ignore
    import win32ui  # type: ignore
    from ctypes import windll  # stdlib
    from PIL import Image  # type: ignore
    _SCREENSHOT_AVAILABLE = True
except ImportError:
    _SCREENSHOT_AVAILABLE = False

# ── Symbol mapping (matches bridge/config.py) ────────────────────────────────

SYMBOL_MAP: dict[str, str] = {
    "EURUSD": "EURUSD", "GBPUSD": "GBPUSD", "USDJPY": "USDJPY",
    "AUDUSD": "AUDUSD", "NZDUSD": "NZDUSD",
    "XAUUSD": "XAUUSD", "XAGUSD": "XAGUSD", "UKOIL": "UKOIL",
    "YM1!": "US30", "YM": "US30", "ES1!": "US500", "ES": "US500",
    "NQ1!": "US100", "NQ": "US100", "NAS100": "US100",
    "US100": "US100", "US500": "US500", "US30": "US30",
    "SPX500": "US500", "GER40": "GER40",
    "BTCUSD": "BTCUSD", "ETHUSD": "ETHUSD",
    "SOLUSD": "SOLUSD", "DOGEUSD": "DOGEUSD",
}

TV_TO_FTMO: dict[str, str] = {
    "EURUSD": "EURUSD", "GBPUSD": "GBPUSD", "USDJPY": "USDJPY",
    "AUDUSD": "AUDUSD", "NZDUSD": "NZDUSD",
    "XAUUSD": "XAUUSD", "XAGUSD": "XAGUSD", "UKOIL": "UKOIL.cash",
    "YM1!": "US30.cash", "US30": "US30.cash",
    "US500": "US500.cash", "US100": "US100.cash", "GER40": "GER40.cash",
    "BTCUSD": "BTCUSD", "ETHUSD": "ETHUSD",
    "SOLUSD": "SOLUSD", "DOGEUSD": "DOGEUSD",
}

FTMO_TO_TV: dict[str, str] = {v: k for k, v in TV_TO_FTMO.items()}

TF_MAP: dict[str, int] = {}


def _resolve_symbol(symbol: str) -> str:
    """Convert any symbol format (TV, internal, raw) to FTMO/MT5 broker symbol."""
    base = symbol.split(":")[-1] if ":" in symbol else symbol
    internal = SYMBOL_MAP.get(base, base)
    return TV_TO_FTMO.get(internal, TV_TO_FTMO.get(base, base))


def _init_tf_map() -> None:
    global TF_MAP
    if TF_MAP:
        return
    TF_MAP.update({
        "M1": mt5.TIMEFRAME_M1, "M5": mt5.TIMEFRAME_M5,
        "M15": mt5.TIMEFRAME_M15, "M30": mt5.TIMEFRAME_M30,
        "H1": mt5.TIMEFRAME_H1, "H4": mt5.TIMEFRAME_H4,
        "D1": mt5.TIMEFRAME_D1, "W1": mt5.TIMEFRAME_W1,
        "1": mt5.TIMEFRAME_M1, "5": mt5.TIMEFRAME_M5,
        "15": mt5.TIMEFRAME_M15, "30": mt5.TIMEFRAME_M30,
        "60": mt5.TIMEFRAME_H1, "240": mt5.TIMEFRAME_H4,
        "D": mt5.TIMEFRAME_D1, "W": mt5.TIMEFRAME_W1,
    })


# ── MT5 connection ────────────────────────────────────────────────────────────

def _ensure_connected() -> bool:
    """Ensure MT5 terminal is initialized and connected."""
    try:
        info = mt5.terminal_info()
        if info is not None:
            return True
        if mt5.initialize():
            _init_tf_map()
            return True
        return False
    except Exception:
        if mt5.initialize():
            _init_tf_map()
            return True
        return False


# ── MCP Server ────────────────────────────────────────────────────────────────

mcp = FastMCP(
    "mt5",
    description="MetaTrader 5 — account, positions, history, charts, and trade execution",
)


# ═══════════════════════════════════════════════════════════════════════════════
# ACCOUNT & TERMINAL
# ═══════════════════════════════════════════════════════════════════════════════


@mcp.tool()
def mt5_health_check() -> dict:
    """Check MT5 connection status and terminal info."""
    if not _ensure_connected():
        return {"connected": False, "error": mt5.last_error()}

    info = mt5.terminal_info()
    return {
        "connected": True,
        "company": info.company,
        "server": info.name,
        "build": info.build,
        "connected_to_server": info.connected,
        "trade_allowed": info.trade_allowed,
        "path": info.path,
    }


@mcp.tool()
def mt5_account_info() -> dict:
    """Get account balance, equity, margin, profit, and key metrics."""
    if not _ensure_connected():
        return {"error": "MT5 not connected"}

    acc = mt5.account_info()
    if acc is None:
        return {"error": "Failed to get account info"}

    return {
        "login": acc.login,
        "server": acc.server,
        "name": acc.name,
        "currency": acc.currency,
        "balance": round(acc.balance, 2),
        "equity": round(acc.equity, 2),
        "margin": round(acc.margin, 2),
        "free_margin": round(acc.margin_free, 2),
        "profit": round(acc.profit, 2),
        "margin_level": round(acc.margin_level, 2) if acc.margin_level else 0,
        "leverage": acc.leverage,
    }


# ═══════════════════════════════════════════════════════════════════════════════
# SYMBOL INFO & MARKET DATA
# ═══════════════════════════════════════════════════════════════════════════════


@mcp.tool()
def mt5_symbol_info(symbol: str) -> dict:
    """Get symbol specifications: spread, tick size, lot size, trading hours.

    Args:
        symbol: Any format — "EURUSD", "OANDA:EURUSD", "NQ1!", "US100.cash"
    """
    if not _ensure_connected():
        return {"error": "MT5 not connected"}

    broker_sym = _resolve_symbol(symbol)
    info = mt5.symbol_info(broker_sym)
    if info is None:
        return {"error": f"Symbol {broker_sym} not found"}

    return {
        "symbol": info.name,
        "description": info.description,
        "bid": info.bid,
        "ask": info.ask,
        "spread": info.spread,
        "spread_float": round(info.spread * info.point, 6),
        "point": info.point,
        "digits": info.digits,
        "volume_min": info.volume_min,
        "volume_max": info.volume_max,
        "volume_step": info.volume_step,
        "trade_mode": info.trade_mode,
        "trade_allowed": bool(info.visible),
    }


@mcp.tool()
def mt5_tick(symbol: str) -> dict:
    """Get live bid/ask price for a symbol.

    Args:
        symbol: Any format — "EURUSD", "OANDA:EURUSD", "NQ1!"
    """
    if not _ensure_connected():
        return {"error": "MT5 not connected"}

    broker_sym = _resolve_symbol(symbol)
    tick = mt5.symbol_info_tick(broker_sym)
    if tick is None:
        return {"error": f"No tick data for {broker_sym}"}

    return {
        "symbol": broker_sym,
        "bid": tick.bid,
        "ask": tick.ask,
        "last": tick.last,
        "volume": tick.volume,
        "time": datetime.fromtimestamp(tick.time, tz=timezone.utc).isoformat(),
    }


@mcp.tool()
def mt5_ohlcv(
    symbol: str,
    timeframe: str = "H1",
    count: int = 100,
    summary: bool = False,
) -> dict:
    """Get OHLCV candle data from MT5.

    Args:
        symbol: Any format — "EURUSD", "NQ1!", "BTCUSD"
        timeframe: M1, M5, M15, M30, H1, H4, D1, W1
        count: Number of bars (max 500)
        summary: If true, return compact stats instead of all bars
    """
    if not _ensure_connected():
        return {"error": "MT5 not connected"}
    _init_tf_map()

    broker_sym = _resolve_symbol(symbol)
    mt5_tf = TF_MAP.get(timeframe)
    if mt5_tf is None:
        return {"error": f"Unknown timeframe: {timeframe}. Use M1/M5/M15/M30/H1/H4/D1/W1"}

    # Ensure symbol is in Market Watch
    mt5.symbol_select(broker_sym, True)

    count = min(count, 500)
    rates = mt5.copy_rates_from_pos(broker_sym, mt5_tf, 0, count)
    if rates is None or len(rates) == 0:
        return {"error": f"No data for {broker_sym} {timeframe}", "last_error": mt5.last_error()}

    bars = []
    for r in rates:
        bars.append({
            "time": datetime.fromtimestamp(int(r["time"]), tz=timezone.utc).isoformat(),
            "open": float(r["open"]),
            "high": float(r["high"]),
            "low": float(r["low"]),
            "close": float(r["close"]),
            "volume": int(r["tick_volume"]),
        })

    if summary:
        closes = [b["close"] for b in bars]
        highs = [b["high"] for b in bars]
        lows = [b["low"] for b in bars]
        volumes = [b["volume"] for b in bars]
        last = bars[-1]
        prev = bars[-2] if len(bars) > 1 else bars[-1]
        change_pct = ((last["close"] - prev["close"]) / prev["close"]) * 100 if prev["close"] else 0

        return {
            "symbol": broker_sym,
            "timeframe": timeframe,
            "bars_count": len(bars),
            "period_high": max(highs),
            "period_low": min(lows),
            "period_range": round(max(highs) - min(lows), 6),
            "current_close": last["close"],
            "prev_close": prev["close"],
            "change_pct": round(change_pct, 3),
            "avg_volume": round(sum(volumes) / len(volumes), 1),
            "first_bar": bars[0]["time"],
            "last_bar": last["time"],
            "last_5_bars": bars[-5:],
        }

    return {
        "symbol": broker_sym,
        "timeframe": timeframe,
        "count": len(bars),
        "bars": bars,
    }


@mcp.tool()
def mt5_symbols_list(filter_str: str = "") -> dict:
    """List available symbols on the broker.

    Args:
        filter_str: Optional filter string (e.g. "USD", "cash", "BTC")
    """
    if not _ensure_connected():
        return {"error": "MT5 not connected"}

    if filter_str:
        symbols = mt5.symbols_get(filter_str)
    else:
        symbols = mt5.symbols_get()

    if symbols is None:
        return {"error": "Failed to get symbols"}

    result = []
    for s in symbols[:100]:  # Cap at 100
        result.append({
            "name": s.name,
            "description": s.description,
            "visible": s.visible,
            "spread": s.spread,
        })

    return {"count": len(symbols), "symbols": result}


# ═══════════════════════════════════════════════════════════════════════════════
# POSITIONS
# ═══════════════════════════════════════════════════════════════════════════════


@mcp.tool()
def mt5_positions_get(symbol: str = "", ticket: int = 0) -> dict:
    """Get open positions. Optionally filter by symbol or ticket.

    Args:
        symbol: Filter by symbol (empty = all positions)
        ticket: Filter by specific ticket number (0 = ignore)
    """
    if not _ensure_connected():
        return {"error": "MT5 not connected"}

    if ticket > 0:
        positions = mt5.positions_get(ticket=ticket)
    elif symbol:
        broker_sym = _resolve_symbol(symbol)
        positions = mt5.positions_get(symbol=broker_sym)
    else:
        positions = mt5.positions_get()

    if positions is None:
        return {"positions": [], "count": 0}

    result = []
    for p in positions:
        result.append({
            "ticket": p.ticket,
            "symbol": p.symbol,
            "type": "BUY" if p.type == 0 else "SELL",
            "volume": p.volume,
            "price_open": p.price_open,
            "price_current": p.price_current,
            "sl": p.sl,
            "tp": p.tp,
            "profit": round(p.profit, 2),
            "swap": round(p.swap, 2),
            "magic": p.magic,
            "comment": p.comment,
            "time_open": datetime.fromtimestamp(p.time, tz=timezone.utc).isoformat(),
        })

    return {"positions": result, "count": len(result)}


# ═══════════════════════════════════════════════════════════════════════════════
# TRADE EXECUTION
# ═══════════════════════════════════════════════════════════════════════════════


@mcp.tool()
def mt5_order_send(
    symbol: str,
    action: str,
    volume: float,
    sl: float = 0.0,
    tp: float = 0.0,
    comment: str = "ICT_MCP",
    magic: int = 99003,
) -> dict:
    """Open a new market order (BUY or SELL).

    Args:
        symbol: Any format — "EURUSD", "NQ1!", "BTCUSD"
        action: "BUY" or "SELL"
        volume: Lot size (e.g. 0.01, 0.1, 1.0)
        sl: Stop loss price (0 = no SL)
        tp: Take profit price (0 = no TP)
        comment: Order comment tag
        magic: Magic number for identification
    """
    if not _ensure_connected():
        return {"success": False, "error": "MT5 not connected"}

    broker_sym = _resolve_symbol(symbol)
    info = mt5.symbol_info(broker_sym)
    if info is None:
        return {"success": False, "error": f"Symbol {broker_sym} not found"}

    if not info.visible:
        mt5.symbol_select(broker_sym, True)

    # Normalize volume
    vol_step = info.volume_step or 0.01
    steps = round(volume / vol_step)
    norm_volume = max(info.volume_min, min(info.volume_max, steps * vol_step))

    tick = mt5.symbol_info_tick(broker_sym)
    if tick is None:
        return {"success": False, "error": f"No price for {broker_sym}"}

    order_type = mt5.ORDER_TYPE_BUY if action.upper() == "BUY" else mt5.ORDER_TYPE_SELL
    price = tick.ask if action.upper() == "BUY" else tick.bid

    request = {
        "action": mt5.TRADE_ACTION_DEAL,
        "symbol": broker_sym,
        "volume": norm_volume,
        "type": order_type,
        "price": price,
        "sl": float(sl),
        "tp": float(tp),
        "magic": magic,
        "comment": comment,
        "type_time": mt5.ORDER_TIME_GTC,
        "type_filling": mt5.ORDER_FILLING_IOC,
    }

    result = mt5.order_send(request)
    if result is None:
        return {"success": False, "error": f"order_send returned None: {mt5.last_error()}"}

    if result.retcode == mt5.TRADE_RETCODE_DONE:
        return {
            "success": True,
            "ticket": result.order,
            "deal": result.deal,
            "volume": result.volume,
            "price": result.price,
            "symbol": broker_sym,
            "action": action.upper(),
            "comment": comment,
        }

    return {
        "success": False,
        "retcode": result.retcode,
        "comment": result.comment,
        "error": f"Order rejected: {result.comment} (retcode={result.retcode})",
    }


@mcp.tool()
def mt5_position_modify(
    ticket: int,
    sl: float = 0.0,
    tp: float = 0.0,
) -> dict:
    """Modify SL and/or TP on an open position.

    Args:
        ticket: Position ticket number
        sl: New stop loss price (0 = keep current)
        tp: New take profit price (0 = keep current)
    """
    if not _ensure_connected():
        return {"success": False, "error": "MT5 not connected"}

    positions = mt5.positions_get(ticket=ticket)
    if not positions:
        return {"success": False, "error": f"Position #{ticket} not found"}

    pos = positions[0]
    new_sl = sl if sl > 0 else pos.sl
    new_tp = tp if tp > 0 else pos.tp

    request = {
        "action": mt5.TRADE_ACTION_SLTP,
        "position": ticket,
        "symbol": pos.symbol,
        "sl": float(new_sl),
        "tp": float(new_tp),
    }

    result = mt5.order_send(request)
    if result is None:
        return {"success": False, "error": f"order_send returned None: {mt5.last_error()}"}

    if result.retcode == mt5.TRADE_RETCODE_DONE:
        return {
            "success": True,
            "ticket": ticket,
            "symbol": pos.symbol,
            "sl": new_sl,
            "tp": new_tp,
        }

    return {
        "success": False,
        "retcode": result.retcode,
        "error": f"Modify rejected: {result.comment} (retcode={result.retcode})",
    }


@mcp.tool()
def mt5_position_close(
    ticket: int,
    volume: float = 0.0,
) -> dict:
    """Close an open position (full or partial).

    Args:
        ticket: Position ticket number
        volume: Lots to close (0 = close entire position)
    """
    if not _ensure_connected():
        return {"success": False, "error": "MT5 not connected"}

    positions = mt5.positions_get(ticket=ticket)
    if not positions:
        return {"success": False, "error": f"Position #{ticket} not found"}

    pos = positions[0]
    close_volume = volume if volume > 0 else pos.volume

    # Opposite direction to close
    close_type = mt5.ORDER_TYPE_SELL if pos.type == 0 else mt5.ORDER_TYPE_BUY
    tick = mt5.symbol_info_tick(pos.symbol)
    if tick is None:
        return {"success": False, "error": f"No price for {pos.symbol}"}

    price = tick.bid if pos.type == 0 else tick.ask  # Sell at bid for longs, buy at ask for shorts

    request = {
        "action": mt5.TRADE_ACTION_DEAL,
        "symbol": pos.symbol,
        "volume": close_volume,
        "type": close_type,
        "position": ticket,
        "price": price,
        "magic": pos.magic,
        "comment": "MCP_close",
        "type_time": mt5.ORDER_TIME_GTC,
        "type_filling": mt5.ORDER_FILLING_IOC,
    }

    result = mt5.order_send(request)
    if result is None:
        return {"success": False, "error": f"order_send returned None: {mt5.last_error()}"}

    if result.retcode == mt5.TRADE_RETCODE_DONE:
        return {
            "success": True,
            "ticket": ticket,
            "symbol": pos.symbol,
            "closed_volume": close_volume,
            "close_price": result.price,
            "profit": round(pos.profit, 2),
        }

    return {
        "success": False,
        "retcode": result.retcode,
        "error": f"Close rejected: {result.comment} (retcode={result.retcode})",
    }


@mcp.tool()
def mt5_pending_order(
    symbol: str,
    action: str,
    order_type: str,
    volume: float,
    price: float,
    sl: float = 0.0,
    tp: float = 0.0,
    comment: str = "ICT_MCP",
    magic: int = 99003,
) -> dict:
    """Place a pending limit or stop order.

    Args:
        symbol: Any format — "EURUSD", "NQ1!", "BTCUSD"
        action: "BUY" or "SELL"
        order_type: "LIMIT" or "STOP"
        volume: Lot size
        price: Trigger/limit price
        sl: Stop loss price (0 = none)
        tp: Take profit price (0 = none)
        comment: Order comment
        magic: Magic number
    """
    if not _ensure_connected():
        return {"success": False, "error": "MT5 not connected"}

    broker_sym = _resolve_symbol(symbol)
    info = mt5.symbol_info(broker_sym)
    if info is None:
        return {"success": False, "error": f"Symbol {broker_sym} not found"}

    if not info.visible:
        mt5.symbol_select(broker_sym, True)

    # Determine order type
    type_map = {
        ("BUY", "LIMIT"): mt5.ORDER_TYPE_BUY_LIMIT,
        ("BUY", "STOP"): mt5.ORDER_TYPE_BUY_STOP,
        ("SELL", "LIMIT"): mt5.ORDER_TYPE_SELL_LIMIT,
        ("SELL", "STOP"): mt5.ORDER_TYPE_SELL_STOP,
    }
    mt5_order_type = type_map.get((action.upper(), order_type.upper()))
    if mt5_order_type is None:
        return {"success": False, "error": f"Invalid action/type: {action} {order_type}"}

    request = {
        "action": mt5.TRADE_ACTION_PENDING,
        "symbol": broker_sym,
        "volume": volume,
        "type": mt5_order_type,
        "price": float(price),
        "sl": float(sl),
        "tp": float(tp),
        "magic": magic,
        "comment": comment,
        "type_time": mt5.ORDER_TIME_GTC,
        "type_filling": mt5.ORDER_FILLING_IOC,
    }

    result = mt5.order_send(request)
    if result is None:
        return {"success": False, "error": f"order_send returned None: {mt5.last_error()}"}

    if result.retcode == mt5.TRADE_RETCODE_DONE:
        return {
            "success": True,
            "order": result.order,
            "symbol": broker_sym,
            "type": f"{action.upper()}_{order_type.upper()}",
            "price": price,
            "volume": volume,
        }

    return {
        "success": False,
        "retcode": result.retcode,
        "error": f"Pending order rejected: {result.comment} (retcode={result.retcode})",
    }


@mcp.tool()
def mt5_cancel_order(order_ticket: int) -> dict:
    """Cancel a pending order.

    Args:
        order_ticket: The pending order ticket to cancel
    """
    if not _ensure_connected():
        return {"success": False, "error": "MT5 not connected"}

    request = {
        "action": mt5.TRADE_ACTION_REMOVE,
        "order": order_ticket,
    }

    result = mt5.order_send(request)
    if result is None:
        return {"success": False, "error": f"order_send returned None: {mt5.last_error()}"}

    if result.retcode == mt5.TRADE_RETCODE_DONE:
        return {"success": True, "cancelled_order": order_ticket}

    return {
        "success": False,
        "retcode": result.retcode,
        "error": f"Cancel rejected: {result.comment} (retcode={result.retcode})",
    }


@mcp.tool()
def mt5_orders_get() -> dict:
    """Get all pending orders."""
    if not _ensure_connected():
        return {"error": "MT5 not connected"}

    orders = mt5.orders_get()
    if orders is None:
        return {"orders": [], "count": 0}

    result = []
    for o in orders:
        type_names = {
            2: "BUY_LIMIT", 3: "SELL_LIMIT",
            4: "BUY_STOP", 5: "SELL_STOP",
            6: "BUY_STOP_LIMIT", 7: "SELL_STOP_LIMIT",
        }
        result.append({
            "ticket": o.ticket,
            "symbol": o.symbol,
            "type": type_names.get(o.type, str(o.type)),
            "volume": o.volume_current,
            "price": o.price_open,
            "sl": o.sl,
            "tp": o.tp,
            "magic": o.magic,
            "comment": o.comment,
            "time_setup": datetime.fromtimestamp(o.time_setup, tz=timezone.utc).isoformat(),
        })

    return {"orders": result, "count": len(result)}


# ═══════════════════════════════════════════════════════════════════════════════
# TRADE HISTORY
# ═══════════════════════════════════════════════════════════════════════════════


@mcp.tool()
def mt5_history_deals(
    days: int = 7,
    symbol: str = "",
    comment_filter: str = "",
) -> dict:
    """Get closed trade history (deals).

    Args:
        days: How many days back to look (default 7)
        symbol: Filter by symbol (empty = all)
        comment_filter: Filter by comment substring (e.g. "ICT_Bridge")
    """
    if not _ensure_connected():
        return {"error": "MT5 not connected"}

    now = datetime.now(tz=timezone.utc)
    start = now - timedelta(days=days)

    deals = mt5.history_deals_get(start, now)
    if deals is None:
        return {"deals": [], "count": 0}

    result = []
    total_pnl = 0.0
    for d in deals:
        # Filter by symbol if specified
        if symbol:
            broker_sym = _resolve_symbol(symbol)
            if d.symbol != broker_sym:
                continue
        # Filter by comment
        if comment_filter and comment_filter not in (d.comment or ""):
            continue

        entry_type = {0: "BUY", 1: "SELL"}.get(d.type, str(d.type))
        entry_reason = {0: "CLIENT", 1: "MOBILE", 2: "WEB", 3: "MT5", 4: "SL", 5: "TP", 6: "SO"}.get(d.reason, str(d.reason))

        result.append({
            "ticket": d.ticket,
            "order": d.order,
            "position_id": d.position_id,
            "symbol": d.symbol,
            "type": entry_type,
            "volume": d.volume,
            "price": d.price,
            "profit": round(d.profit, 2),
            "swap": round(d.swap, 2),
            "commission": round(d.commission, 2),
            "fee": round(d.fee, 2),
            "magic": d.magic,
            "comment": d.comment,
            "reason": entry_reason,
            "time": datetime.fromtimestamp(d.time, tz=timezone.utc).isoformat(),
        })
        total_pnl += d.profit

    return {
        "deals": result,
        "count": len(result),
        "total_pnl": round(total_pnl, 2),
        "period": f"{days} days",
    }


@mcp.tool()
def mt5_history_orders(days: int = 7) -> dict:
    """Get order history.

    Args:
        days: How many days back to look (default 7)
    """
    if not _ensure_connected():
        return {"error": "MT5 not connected"}

    now = datetime.now(tz=timezone.utc)
    start = now - timedelta(days=days)

    orders = mt5.history_orders_get(start, now)
    if orders is None:
        return {"orders": [], "count": 0}

    result = []
    for o in orders:
        result.append({
            "ticket": o.ticket,
            "symbol": o.symbol,
            "type": o.type,
            "volume": o.volume_initial,
            "price": o.price_open,
            "sl": o.sl,
            "tp": o.tp,
            "state": o.state,
            "magic": o.magic,
            "comment": o.comment,
            "time_setup": datetime.fromtimestamp(o.time_setup, tz=timezone.utc).isoformat(),
            "time_done": datetime.fromtimestamp(o.time_done, tz=timezone.utc).isoformat() if o.time_done else None,
        })

    return {"orders": result, "count": len(result)}


# ═══════════════════════════════════════════════════════════════════════════════
# MULTI-TIMEFRAME ANALYSIS HELPER
# ═══════════════════════════════════════════════════════════════════════════════


@mcp.tool()
def mt5_multi_tf_ohlcv(
    symbol: str,
    timeframes: str = "W1,D1,H4,H1,M15",
    count: int = 100,
) -> dict:
    """Get OHLCV data for multiple timeframes at once (ICT multi-TF analysis).

    Args:
        symbol: Any format — "EURUSD", "NQ1!", "BTCUSD"
        timeframes: Comma-separated timeframes (default "W1,D1,H4,H1,M15")
        count: Bars per timeframe (max 200)
    """
    if not _ensure_connected():
        return {"error": "MT5 not connected"}
    _init_tf_map()

    broker_sym = _resolve_symbol(symbol)
    mt5.symbol_select(broker_sym, True)

    count = min(count, 200)
    results = {}

    for tf in timeframes.split(","):
        tf = tf.strip()
        mt5_tf = TF_MAP.get(tf)
        if mt5_tf is None:
            results[tf] = {"error": f"Unknown timeframe: {tf}"}
            continue

        rates = mt5.copy_rates_from_pos(broker_sym, mt5_tf, 0, count)
        if rates is None or len(rates) == 0:
            results[tf] = {"error": "No data", "bars": []}
            continue

        bars = []
        for r in rates[-20:]:  # Last 20 bars per TF for context
            bars.append({
                "time": datetime.fromtimestamp(int(r["time"]), tz=timezone.utc).isoformat(),
                "open": float(r["open"]),
                "high": float(r["high"]),
                "low": float(r["low"]),
                "close": float(r["close"]),
                "volume": int(r["tick_volume"]),
            })

        all_highs = [float(r["high"]) for r in rates]
        all_lows = [float(r["low"]) for r in rates]

        results[tf] = {
            "total_bars": len(rates),
            "showing_last": len(bars),
            "period_high": max(all_highs),
            "period_low": min(all_lows),
            "current_close": bars[-1]["close"],
            "bars": bars,
        }

    return {"symbol": broker_sym, "timeframes": results}


# ═══════════════════════════════════════════════════════════════════════════════
# SCREENSHOT (Windows-only via PrintWindow — captures MT5 buffer directly,
# bypassing window overlap so we see the actual MT5 content even when other
# windows sit on top)
# ═══════════════════════════════════════════════════════════════════════════════


def _find_mt5_main_hwnd() -> int | None:
    """Return the HWND of the first visible MT5 terminal window, or None."""
    result: list[int] = []

    def _enum(hwnd: int, _lparam: Any) -> bool:
        if not win32gui.IsWindowVisible(hwnd):
            return True
        title = win32gui.GetWindowText(hwnd)
        # MT5 title contains the account number + broker server + chart symbol.
        # Match on the broker-framework keyword instead of a specific broker.
        if "MetaTrader" in title or "MetaQuotes" in title:
            result.append(hwnd)
            return False
        # Fallback: match by class name (terminal64's main class)
        cls = win32gui.GetClassName(hwnd)
        if cls and cls.startswith("MetaQuotes"):
            result.append(hwnd)
            return False
        return True

    win32gui.EnumWindows(_enum, None)
    if result:
        return result[0]
    # Last resort: scan for any process named terminal64's main window.
    # terminal64 main window often has class "MetaQuotes::MetaTrader::Allwin".
    def _enum_class(hwnd: int, _lparam: Any) -> bool:
        if not win32gui.IsWindowVisible(hwnd):
            return True
        cls = win32gui.GetClassName(hwnd)
        if cls and "MetaQuotes" in cls:
            result.append(hwnd)
            return False
        return True

    win32gui.EnumWindows(_enum_class, None)
    return result[0] if result else None


def _find_chart_child_hwnd(parent_hwnd: int, symbol_substr: str) -> int | None:
    """Find an MT5 chart child window whose title contains the given substring.

    MT5 chart sub-windows have titles like 'EURUSD,H1' or 'BTCUSD,M15'.
    Matching is case-insensitive on a substring of the window title.
    """
    result: list[int] = []
    needle = symbol_substr.upper()

    def _enum(hwnd: int, _lparam: Any) -> bool:
        title = win32gui.GetWindowText(hwnd).upper()
        if needle and needle in title:
            result.append(hwnd)
            return False
        return True

    win32gui.EnumChildWindows(parent_hwnd, _enum, None)
    return result[0] if result else None


def _capture_hwnd_to_png(hwnd: int, out_path: str) -> tuple[int, int]:
    """Capture a window by HWND to PNG via PrintWindow. Returns (width, height)."""
    left, top, right, bottom = win32gui.GetWindowRect(hwnd)
    w, h = right - left, bottom - top
    if w <= 0 or h <= 0:
        raise RuntimeError(f"Invalid window rect for hwnd {hwnd}: {(left,top,right,bottom)}")

    hwnd_dc = win32gui.GetWindowDC(hwnd)
    try:
        mfc_dc = win32ui.CreateDCFromHandle(hwnd_dc)
        save_dc = mfc_dc.CreateCompatibleDC()
        save_bitmap = win32ui.CreateBitmap()
        save_bitmap.CreateCompatibleBitmap(mfc_dc, w, h)
        save_dc.SelectObject(save_bitmap)

        # flag 3 = PW_RENDERFULLCONTENT | PW_CLIENTONLY — captures the rendered
        # contents of the window from its internal buffer (works even when
        # minimized or obscured). Flag 0 is also valid but 3 is the robust choice.
        result = windll.user32.PrintWindow(hwnd, save_dc.GetSafeHdc(), 3)
        if result != 1:
            # fall back to flag 0 (PW_CLIENTONLY) — some windows refuse 3
            windll.user32.PrintWindow(hwnd, save_dc.GetSafeHdc(), 0)

        bmpinfo = save_bitmap.GetInfo()
        bmpstr = save_bitmap.GetBitmapBits(True)
        img = Image.frombuffer(
            "RGB",
            (bmpinfo["bmWidth"], bmpinfo["bmHeight"]),
            bmpstr, "raw", "BGRX", 0, 1,
        )
        img.save(out_path)

        win32gui.DeleteObject(save_bitmap.GetHandle())
        save_dc.DeleteDC()
        mfc_dc.DeleteDC()
    finally:
        win32gui.ReleaseDC(hwnd, hwnd_dc)

    return w, h


@mcp.tool()
def mt5_screenshot_chart(
    symbol: str = "",
    output_dir: str = "",
    prefer_child: bool = False,
) -> dict:
    """Capture a screenshot of the MT5 terminal window (or a specific chart).

    Uses the Windows PrintWindow API to capture MT5's rendered buffer directly,
    so the screenshot is clean even if other windows are sitting on top.

    DEFAULT BEHAVIOR (recommended): captures the full MT5 main window. This
    always works and gives a useful view of the active chart + panels.

    CHART CHILD CAPTURE (prefer_child=True): attempts to find a chart sub-window
    whose title matches `symbol` and capture only that. This is fragile —
    MT5's MDI child windows can be minimized thumbnails (a 'USDCHF,H1' child
    may be only 300x200 pixels) or auxiliary panels that happen to share the
    symbol name. If the captured width < 400 pixels, a warning is returned.

    This tool does NOT switch charts, open new ones, or focus windows. It
    captures whatever MT5 is showing right now. To see a specific chart,
    click its tab in MT5 first, or maximize the chart you want.

    Args:
        symbol: Optional symbol substring for chart-child matching.
                Only used when prefer_child=True.
        output_dir: Optional directory to save the PNG. Defaults to
                    <server-dir>/screenshots/.
        prefer_child: If True AND symbol matches a child window, capture just
                      that child. Off by default because results are unreliable.

    Returns:
        {
          "success": bool,
          "path": "<absolute png path>",
          "symbol_requested": str,
          "captured": "chart_child" | "main_window",
          "width": int, "height": int,
          "main_window_title": str,
          "warning": str | None,   # present if captured image may be useless
        }
    """
    if not _SCREENSHOT_AVAILABLE:
        return {
            "success": False,
            "error": "Screenshot deps missing. Install: pip install pywin32 pillow",
        }

    try:
        main_hwnd = _find_mt5_main_hwnd()
        if not main_hwnd:
            return {"success": False, "error": "MT5 terminal window not found. Is MT5 running?"}
        main_title = win32gui.GetWindowText(main_hwnd)

        captured = "main_window"
        target_hwnd = main_hwnd
        if prefer_child and symbol:
            child = _find_chart_child_hwnd(main_hwnd, symbol)
            if child:
                target_hwnd = child
                captured = "chart_child"

        # Resolve output dir — default = <server_dir>/screenshots/
        if not output_dir:
            server_dir = Path(__file__).parent
            out_dir = server_dir / "screenshots"
        else:
            out_dir = Path(output_dir)
        out_dir.mkdir(parents=True, exist_ok=True)

        # Name: mt5_{symbol_or_main}_{YYYYMMDD_HHMMSS}.png
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        safe_sym = (symbol or "main").replace(":", "_").replace("/", "_").replace("!", "")
        out_path = out_dir / f"mt5_{safe_sym}_{stamp}.png"

        w, h = _capture_hwnd_to_png(target_hwnd, str(out_path))

        warning = None
        if captured == "chart_child" and (w < 400 or h < 300):
            warning = (
                f"Captured child window is only {w}x{h} px — likely a minimized "
                f"chart tab thumbnail, not the active chart. Retry without "
                f"prefer_child, or maximize the chart in MT5 first."
            )

        return {
            "success": True,
            "path": str(out_path.absolute()),
            "symbol_requested": symbol,
            "captured": captured,
            "width": w,
            "height": h,
            "main_window_title": main_title,
            "warning": warning,
        }
    except Exception as e:
        return {"success": False, "error": f"{type(e).__name__}: {e}"}


# ═══════════════════════════════════════════════════════════════════════════════
# ENTRY POINT
# ═══════════════════════════════════════════════════════════════════════════════


if __name__ == "__main__":
    # Initialize MT5 on startup
    if not mt5.initialize():
        print(f"MT5 initialization failed: {mt5.last_error()}", file=sys.stderr)
        sys.exit(1)

    _init_tf_map()
    info = mt5.terminal_info()
    acc = mt5.account_info()
    print(f"MT5 MCP Server starting — {info.company} | {acc.server} | Balance: ${acc.balance:.2f}", file=sys.stderr)

    mcp.run(transport="stdio")

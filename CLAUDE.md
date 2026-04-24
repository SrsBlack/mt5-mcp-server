# MT5 MCP Server — Claude Instructions

Full MetaTrader 5 control: account, positions, charts, trade execution, and history.

## Tools Quick Reference

### Account & Connection
| Tool | Purpose |
|------|---------|
| `mt5_health_check` | Connection status, terminal info |
| `mt5_account_info` | Balance, equity, margin, profit |

### Market Data
| Tool | Purpose |
|------|---------|
| `mt5_symbol_info` | Symbol specs, spread, lot size |
| `mt5_tick` | Live bid/ask price |
| `mt5_ohlcv` | Candle data for any symbol/TF (use `summary: true` for compact) |
| `mt5_multi_tf_ohlcv` | Multi-timeframe candles in one call (ICT analysis) |
| `mt5_symbols_list` | Browse available symbols |

### Positions & Orders
| Tool | Purpose |
|------|---------|
| `mt5_positions_get` | All open positions (or filter by symbol/ticket) |
| `mt5_order_send` | Open BUY/SELL market order |
| `mt5_position_modify` | Change SL/TP on open position |
| `mt5_position_close` | Close position (full or partial) |
| `mt5_pending_order` | Place limit/stop order |
| `mt5_cancel_order` | Cancel pending order |
| `mt5_orders_get` | List pending orders |

### History
| Tool | Purpose |
|------|---------|
| `mt5_history_deals` | Closed trades over N days |
| `mt5_history_orders` | Order history over N days |

### Visual
| Tool | Purpose |
|------|---------|
| `mt5_screenshot_chart` | PNG of the MT5 terminal (Windows). Captures whatever is visible — doesn't switch charts. Use `prefer_child=True` + `symbol` to attempt to capture a chart sub-window (may be fragile). |

## Symbol Format

All tools accept any symbol format and auto-resolve to FTMO broker names:
- TradingView: `"OANDA:EURUSD"`, `"BITSTAMP:BTCUSD"`, `"CBOT:YM1!"`
- Short: `"EURUSD"`, `"NQ1!"`, `"BTCUSD"`
- Internal: `"US100"`, `"US500"`, `"US30"`
- FTMO/MT5: `"US100.cash"`, `"US30.cash"`

## Timeframes

M1, M5, M15, M30, H1, H4, D1, W1

## Safety Notes

- `mt5_order_send` uses magic 99003 (MCP) vs 99002 (bridge) — distinguishable
- Bridge trades use comment `"ICT_Bridge"`, MCP trades use `"ICT_MCP"`
- Always check `mt5_positions_get` before opening new trades
- Use `mt5_account_info` to check margin before large positions

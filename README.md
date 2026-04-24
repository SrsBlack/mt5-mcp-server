# MT5 MCP Server

A Model Context Protocol (MCP) server that gives Claude Code — or any MCP-compatible client — full interactive control over MetaTrader 5.

16 tools covering account info, market data, order execution, position management, and trade history.

## What it does

Connects Claude to a running MT5 terminal via the official `MetaTrader5` Python package and exposes everything as MCP tools. Once registered, you can ask Claude things like:

- "What are my open positions?"
- "Show me the last 50 H1 candles on EURUSD"
- "Modify the SL on ticket 433531537 to 2310"
- "Close my ETHUSD position"
- "What's the multi-timeframe view on XAUUSD right now?"

## The 17 tools

| Tool | Purpose |
|------|---------|
| `mt5_health_check` | Verify MT5 connection and account login |
| `mt5_account_info` | Balance, equity, margin, leverage, server |
| `mt5_symbol_info` | Spread, tick size, contract size, margin requirements |
| `mt5_tick` | Real-time bid/ask quote |
| `mt5_ohlcv` | Historical candles for any timeframe |
| `mt5_multi_tf_ohlcv` | Fetch multiple timeframes in one call (M15/H1/H4/D1/W1) |
| `mt5_symbols_list` | List all tradable symbols (filtered) |
| `mt5_positions_get` | Open positions with live P&L |
| `mt5_order_send` | Market order with SL/TP |
| `mt5_position_modify` | Update SL/TP on an open position |
| `mt5_position_close` | Close a position by ticket |
| `mt5_pending_order` | Place limit/stop order |
| `mt5_cancel_order` | Cancel a pending order |
| `mt5_orders_get` | List pending orders |
| `mt5_history_deals` | Closed deal history |
| `mt5_history_orders` | Historical order records |
| `mt5_screenshot_chart` | PNG screenshot of the MT5 terminal window (Windows) |

### About `mt5_screenshot_chart`

Captures whatever MT5 is currently showing using the Windows `PrintWindow` API,
so the image is clean even if other windows are sitting on top. Writes a PNG
to `<server-dir>/screenshots/mt5_<symbol>_<timestamp>.png` and returns the
path plus image dimensions.

The tool does **not** switch charts, focus windows, or open new chart tabs —
it captures MT5 as-is. If you want a specific chart visible, click its tab
in MT5 first (or maximize it).

Requires `pywin32` and `Pillow`. Listed in `requirements.txt`. Everything
else in the server works even if these aren't installed (the tool just
returns a clear error).

## Requirements

- **Windows** (MetaTrader5 Python package is Windows-only)
- **Python 3.10+**
- **MetaTrader 5 terminal** installed and running, logged into an account
- **Claude Code** (or any MCP client) to register this server with

## Setup

### 1. Clone and install

```bash
git clone https://github.com/SrsBlack/mt5-mcp-server.git
cd mt5-mcp-server
pip install -r requirements.txt
```

### 2. Make sure MT5 is running and logged in

Open MT5 terminal, log into your broker account (FTMO, IC Markets, Pepperstone, whoever). The MCP doesn't ship credentials — it connects to whatever terminal you already have authenticated locally.

### 3. Register with Claude Code

Edit `~/.claude/.mcp.json` (create it if it doesn't exist):

```json
{
  "mcpServers": {
    "mt5": {
      "command": "python",
      "args": ["C:\\path\\to\\mt5-mcp-server\\server.py"]
    }
  }
}
```

Update the path to match where you cloned it. Use double backslashes on Windows (`\\`) or forward slashes (`/`).

### 4. Restart Claude Code

Next time you start Claude Code, the MT5 tools will be available. Verify by asking "check mt5 health" — Claude should call `mt5_health_check` and confirm the connection.

## Symbol mapping (broker-specific)

The server includes symbol mapping tables that normalize common names (`EURUSD`, `XAUUSD`, `BTCUSD`, etc.) to **FTMO's** specific symbol naming (`US500.cash`, `UKOIL.cash`, `GER40.cash`, etc.).

**If you're on a different broker**, your symbol names may differ. Open `server.py` and edit these two tables at the top:

- `SYMBOL_MAP` — aliases (e.g., `YM1!` → `US30`)
- `TV_TO_FTMO` — maps generic names to your broker's exact symbol

Test with `mt5_symbols_list` to see what your broker calls each instrument. Common gotchas:
- FTMO uses `.cash` suffix on indices and oils (e.g., `US500.cash`, `UKOIL.cash`)
- Some brokers use `SPX500`, `NAS100`, `GER30`/`GER40`
- Crypto may be `BTCUSD` or `BTC/USD` depending on broker

## Architecture

```
Claude Code  ──stdio──▶  server.py  ──MetaTrader5 package──▶  MT5 terminal
                         (FastMCP)                            (Windows)
```

- **stdio transport** — Claude spawns the Python process and talks over stdin/stdout
- **FastMCP** — minimal MCP server framework (from the official `mcp` package)
- **MetaTrader5** — MetaQuotes' official Python package for MT5

No network listener, no API key, no cloud dependency. Everything stays on your machine.

## Safety notes

This server can place real trades. Use caution:

- **Test on a demo account first**. FTMO Free Trial accounts are demo — perfect for validation.
- **Set a magic number and comment** when calling `mt5_order_send` so you can identify MCP-originated trades versus other EAs or manual trades on the same account.
- **No built-in risk management**. The tools do what you ask. If you tell Claude to risk 50% of your account, it will. Build your risk rules into your prompts or a wrapper.
- **MT5 uses the terminal's currently-active account**. If you have multiple accounts, make sure the right one is selected before placing orders.

## License

MIT. Use it, fork it, break it. No warranty.

## Credits

Built as a companion to a larger ICT-based auto-trading bridge. The bridge uses magic `99002` and comment `ICT_Bridge`; this MCP server uses magic `99003` and comment `ICT_MCP` so trades from the two systems never collide on a shared account.

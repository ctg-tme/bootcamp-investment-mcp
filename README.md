# Webex Finance MCP Server

MCP server for the Webex CX Partner Bootcamp 2026. It exposes stock market, portfolio, and order-management tools for a Webex AI Agent through FastMCP using Streamable HTTP.

Lab Details: 
https://cx-partner.github.io/bootcamp2026/labs/lab4_ai_agent_transfer/

This public-ready version keeps Airtable credentials on the MCP server. The AI Agent no longer needs to pass `airtable_base_id` or `airtable_api_key` in tool calls.

## Tools

| Tool | Description |
| --- | --- |
| `get_investment_account` | Resolves a customer ID, such as `CUST-001`, to an investment account ID. |
| `get_stock_price` | Returns market data for the fictional lab tickers. |
| `get_portfolio` | Reads positions for an investment account from Airtable. |
| `initiate_order` | Starts a BUY order payment session or validates a SELL order. |
| `confirm_order` | Confirms payment and writes a BUY position, or updates/deletes a SELL position. |

Available lab tickers: `MOON`, `YLO`, `DEBT`, `CATV`, and `HYPE`.

## Requirements

- Python 3.10 or newer
- Airtable base with the bootcamp lab tables and fields
- A public HTTPS endpoint when connecting from Webex Agentic Apps

## Configuration

Copy `.env.example` to `.env` and set these values:

```bash
MCP_API_KEY=replace_with_a_long_random_api_key
AIRTABLE_BASE_ID=appXXXXXXXXXXXXXX
AIRTABLE_API_KEY=patXXXXXXXXXXXXXX
```

Optional values:

```bash
NOVAPAY_URL=https://novapay-moeh.onrender.com/api/create-session
NOVAPAY_STATUS_URL=https://novapay-moeh.onrender.com/api/session-status
WEBHOOK_URL=
HOST=0.0.0.0
PORT=8080
```

`MCP_API_KEY` is the API key you configure for the Agentic App in Webex Control Hub. If it is missing, authenticated MCP requests are rejected.

## Run Locally

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
python server.py
```

The local MCP endpoint is:

```text
http://localhost:8080/mcp
```

For Webex Agentic Apps, deploy this server behind HTTPS and register the public MCP URL.

## Run With Docker

```bash
docker build -t webex-finance-mcp-server .
docker run --env-file .env -p 8080:8080 webex-finance-mcp-server
```

## Airtable Schema

The server expects the bootcamp Airtable schema:

| Table | Required fields |
| --- | --- |
| `Customers` | `CustomerID` |
| `Investment` | `CustomerID`, `Investment_Acct`, `Positions` |
| `Positions` | `Position_ID`, `Investment_Acct`, `Stock_Ticker`, `Quantity`, `Purchase_Price`, `Current_Price` |

The `Investment_Acct` field in `Positions` should be a linked record field pointing to the `Investment` table.

## Webex AI Agent Notes

When using this server, do not put Airtable credentials in the AI Agent instructions. The agent only needs normal business context and should call the MCP tools with customer/order data.

The tool signatures are intentionally credential-free:

- `get_investment_account(customer_id)`
- `get_portfolio(investment_acct)`
- `initiate_order(stock_ticker, quantity, action, customer_email, session_id, investment_acct)`
- `confirm_order(investment_acct, stock_ticker, quantity, action, payment_session_id)`

## Security Notes

- Do not commit `.env` or real credentials.
- Use a unique `MCP_API_KEY` per deployment.
- Scope the Airtable token to only the required base and permissions.
- Rotate any credentials that were ever shared in bootcamp materials or screenshots.

## Disclaimer

This is a lab/demo server. The stock data and companies are fictional and should not be used for real financial activity.

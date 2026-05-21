import os
import json
import re
import httpx
from dotenv import load_dotenv
from fastmcp import FastMCP
from fastmcp.server.auth.providers.debug import DebugTokenVerifier

# ================================================================
# Load environment variables
# ================================================================

load_dotenv()

MCP_API_KEY = os.getenv("MCP_API_KEY", "")
AIRTABLE_BASE_ID = os.getenv("AIRTABLE_BASE_ID", "")
AIRTABLE_API_KEY = os.getenv("AIRTABLE_API_KEY", "")
NOVAPAY_URL = os.getenv("NOVAPAY_URL", "https://novapay-moeh.onrender.com/api/create-session")
NOVAPAY_STATUS_URL = os.getenv(
    "NOVAPAY_STATUS_URL", "https://novapay-moeh.onrender.com/api/session-status"
)
WEBHOOK_URL = os.getenv("WEBHOOK_URL", "")
HOST = os.getenv("HOST", "0.0.0.0")
PORT = int(os.getenv("PORT", "8080"))


# ================================================================
# Authentication
# ================================================================

auth_provider = DebugTokenVerifier(
    validate=lambda token: bool(MCP_API_KEY) and token == MCP_API_KEY,
)

# ================================================================
# Initialize MCP Server
# ================================================================

mcp = FastMCP(
    name="Webex Finance MCP Server",
    instructions="MCP server for the Webex Financial Group Investment Advisor. Provides stock market data, portfolio management, order placement, and payment session creation.",
    auth=auth_provider,
)

# ================================================================
# Hardcoded Stock Market Data
# ================================================================

STOCK_DATA = {
    "MOON": {
        "ticker": "MOON",
        "name": "MoonShotMeme",
        "current_price": 42.69,
        "daily_change_pct": 12.5,
        "sector": "Tech",
        "volatility": "Extreme",
    },
    "YLO": {
        "ticker": "YLO",
        "name": "YOLO-Tech",
        "current_price": 8.05,
        "daily_change_pct": -2.1,
        "sector": "Tech",
        "volatility": "High",
    },
    "DEBT": {
        "ticker": "DEBT",
        "name": "InfiniteDebtInc",
        "current_price": 102.40,
        "daily_change_pct": 0.5,
        "sector": "Finance",
        "volatility": "Low",
    },
    "CATV": {
        "ticker": "CATV",
        "name": "CatVideoStreaming",
        "current_price": 15.20,
        "daily_change_pct": 5.8,
        "sector": "Entertainment",
        "volatility": "Medium",
    },
    "HYPE": {
        "ticker": "HYPE",
        "name": "HypeTrainHoldings",
        "current_price": 250.00,
        "daily_change_pct": -15.0,
        "sector": "Retail",
        "volatility": "Extreme",
    },
}


# ================================================================
# Helper: Airtable configuration
# ================================================================

def get_airtable_config() -> tuple[str, str] | tuple[None, None]:
    """
    Returns Airtable credentials from server-side environment variables.
    Keeping these values on the MCP server prevents agents from receiving
    or passing database credentials in tool calls.
    """
    if not AIRTABLE_BASE_ID or not AIRTABLE_API_KEY:
        return None, None
    return AIRTABLE_BASE_ID, AIRTABLE_API_KEY


# ================================================================
# Helper: Get next Position ID from Airtable
# ================================================================

def get_next_position_id(airtable_base_id: str, airtable_api_key: str) -> str:
    """
    Queries the Positions table to find the highest existing POS-XXX ID
    and returns the next sequential one.
    """
    url = f"https://api.airtable.com/v0/{airtable_base_id}/Positions"
    headers = {
        "Authorization": f"Bearer {airtable_api_key}",
        "Content-Type": "application/json",
    }
    params = {
        "fields[]": "Position_ID",
        "sort[0][field]": "Position_ID",
        "sort[0][direction]": "desc",
        "maxRecords": 1,
    }

    try:
        with httpx.Client(timeout=10) as client:
            response = client.get(url, headers=headers, params=params)
            response.raise_for_status()
            data = response.json()

            records = data.get("records", [])
            if not records:
                return "POS-001"

            last_id = records[0].get("fields", {}).get("Position_ID", "POS-000")
            match = re.search(r"POS-(\d+)", last_id)
            if match:
                next_num = int(match.group(1)) + 1
                return f"POS-{next_num:03d}"
            else:
                return "POS-001"

    except Exception:
        return "POS-999"


# ================================================================
# Helper: Find existing position in Airtable
# ================================================================

def find_existing_position(
    airtable_base_id: str,
    airtable_api_key: str,
    investment_acct: str,
    stock_ticker: str,
) -> dict | None:
    """
    Searches the Positions table for an existing position matching the
    given investment account and stock ticker. Returns the Airtable
    record (with 'id' and 'fields') or None if not found.
    """
    url = f"https://api.airtable.com/v0/{airtable_base_id}/Investment"
    headers = {
        "Authorization": f"Bearer {airtable_api_key}",
        "Content-Type": "application/json",
    }
    params = {"filterByFormula": f'{{Investment_Acct}}="{investment_acct}"'}

    try:
        with httpx.Client(timeout=10) as client:
            # Step 1: Get the investment record to find linked positions
            response = client.get(url, headers=headers, params=params)
            response.raise_for_status()
            data = response.json()

            records = data.get("records", [])
            if not records:
                return None

            position_record_ids = records[0].get("fields", {}).get("Positions", [])
            if not position_record_ids:
                return None

            # Step 2: Check each linked position for a matching ticker
            positions_url = f"https://api.airtable.com/v0/{airtable_base_id}/Positions"
            for record_id in position_record_ids:
                pos_response = client.get(
                    f"{positions_url}/{record_id}", headers=headers
                )
                pos_response.raise_for_status()
                pos_data = pos_response.json()
                pos_fields = pos_data.get("fields", {})

                if pos_fields.get("Stock_Ticker", "").upper() == stock_ticker.upper():
                    return pos_data  # Returns full record with 'id' and 'fields'

            return None

    except Exception:
        return None


# ================================================================
# Tool: get_investment_account
# ================================================================

@mcp.tool()
def get_investment_account(
    customer_id: str,
) -> str:
    """
    Retrieves the Investment Account ID associated with a given Customer ID.
    Use this tool at the beginning of the conversation to resolve the customer's
    investment account before performing portfolio or order operations.

    Args:
        customer_id: The Customer ID to look up (e.g., CUST-001)
    """
    airtable_base_id, airtable_api_key = get_airtable_config()
    if not airtable_base_id or not airtable_api_key:
        return json.dumps(
            {
                "error": "Airtable is not configured. Set AIRTABLE_BASE_ID and AIRTABLE_API_KEY on the MCP server."
            }
        )

    headers = {
        "Authorization": f"Bearer {airtable_api_key}",
        "Content-Type": "application/json",
    }

    try:
        with httpx.Client(timeout=10) as client:

            # Step 1: Get the Airtable record ID for this Customer ID
            customer_url = f"https://api.airtable.com/v0/{airtable_base_id}/Customers"
            customer_params = {
                "filterByFormula": f'{{CustomerID}}="{customer_id}"',
                "maxRecords": 1,
            }

            print(f"[get_investment_account] Step 1: Looking up customer {customer_id}")
            customer_response = client.get(customer_url, headers=headers, params=customer_params)
            customer_response.raise_for_status()
            customer_data = customer_response.json()

            customer_records = customer_data.get("records", [])
            if not customer_records:
                return json.dumps(
                    {"message": f"No customer found for {customer_id}"}
                )

            customer_record_id = customer_records[0].get("id", "")
            print(f"[get_investment_account] Found customer record ID: {customer_record_id}")

            # Step 2: Get all Investment records and match in Python
            investment_url = f"https://api.airtable.com/v0/{airtable_base_id}/Investment"

            print(f"[get_investment_account] Step 2: Searching investment records")
            investment_response = client.get(investment_url, headers=headers)
            investment_response.raise_for_status()
            investment_data = investment_response.json()

            for record in investment_data.get("records", []):
                fields = record.get("fields", {})
                linked_customers = fields.get("CustomerID", [])
                if customer_record_id in linked_customers:
                    investment_acct = fields.get("Investment_Acct", "")
                    print(f"[get_investment_account] Found investment account: {investment_acct}")
                    return json.dumps(
                        {
                            "customer_id": customer_id,
                            "investment_acct": investment_acct,
                        }
                    )

            return json.dumps(
                {"message": f"No investment account found for customer {customer_id}"}
            )

    except httpx.HTTPStatusError as e:
        print(f"[get_investment_account] Airtable error: {e.response.status_code}")
        print(f"[get_investment_account] Response body: {e.response.text}")
        return json.dumps({"error": f"Airtable API error: {e.response.status_code}"})
    except Exception as e:
        return json.dumps({"error": f"Failed to look up investment account: {str(e)}"})


# ================================================================
# Tool: get_stock_price
# ================================================================

@mcp.tool()
def get_stock_price(ticker: str) -> str:
    """
    Returns the current market data for a given stock ticker.
    Includes current price, daily change percentage, sector, and volatility rating.

    Args:
        ticker: The stock ticker symbol (e.g., MOON, YLO, DEBT, CATV, HYPE)
    """
    ticker_upper = ticker.strip().upper()
    stock = STOCK_DATA.get(ticker_upper)

    if not stock:
        available = ", ".join(STOCK_DATA.keys())
        return json.dumps(
            {"error": f"Ticker '{ticker_upper}' not found. Available tickers: {available}"}
        )

    return json.dumps(stock)


# ================================================================
# Tool: get_portfolio
# ================================================================

@mcp.tool()
def get_portfolio(
    investment_acct: str,
) -> str:
    """
    Retrieves all investment positions for a given investment account
    from the partner's Airtable. Queries the Investment table using the
    Investment Account ID (e.g., INV-001) and returns the associated positions.

    Args:
        investment_acct: The Investment Account ID to look up (e.g., INV-001)
    """
    airtable_base_id, airtable_api_key = get_airtable_config()
    if not airtable_base_id or not airtable_api_key:
        return json.dumps(
            {
                "error": "Airtable is not configured. Set AIRTABLE_BASE_ID and AIRTABLE_API_KEY on the MCP server."
            }
        )

    url = f"https://api.airtable.com/v0/{airtable_base_id}/Investment"
    headers = {
        "Authorization": f"Bearer {airtable_api_key}",
        "Content-Type": "application/json",
    }
    params = {"filterByFormula": f'{{Investment_Acct}}="{investment_acct}"'}

    try:
        with httpx.Client(timeout=10) as client:
            # Step 1: Query the Investment table
            response = client.get(url, headers=headers, params=params)
            response.raise_for_status()
            data = response.json()

            records = data.get("records", [])
            if not records:
                return json.dumps(
                    {"message": f"No investment account found for {investment_acct}"}
                )

            investment_record = records[0]
            investment_fields = investment_record.get("fields", {})

            # Step 2: Get linked Position record IDs
            position_record_ids = investment_fields.get("Positions", [])

            if not position_record_ids:
                return json.dumps(
                    {
                        "investment_id": investment_acct,
                        "message": "No positions found for this investment account.",
                    }
                )

            # Step 3: Fetch each position record
            positions_url = f"https://api.airtable.com/v0/{airtable_base_id}/Positions"
            positions = []

            for record_id in position_record_ids:
                pos_response = client.get(
                    f"{positions_url}/{record_id}", headers=headers
                )
                pos_response.raise_for_status()
                pos_data = pos_response.json()
                pos_fields = pos_data.get("fields", {})

                positions.append(
                    {
                        "position_id": pos_fields.get("Position_ID", ""),
                        "stock_ticker": pos_fields.get("Stock_Ticker", ""),
                        "quantity": pos_fields.get("Quantity", 0),
                        "purchase_price": pos_fields.get("Purchase_Price", 0),
                        "current_price": pos_fields.get("Current_Price", 0),
                    }
                )

            return json.dumps(
                {
                    "investment_id": investment_acct,
                    "positions": positions,
                }
            )

    except httpx.HTTPStatusError as e:
        return json.dumps({"error": f"Airtable API error: {e.response.status_code}"})
    except Exception as e:
        return json.dumps({"error": f"Failed to fetch portfolio: {str(e)}"})


# ================================================================
# Tool: initiate_order
# ================================================================

@mcp.tool()
def initiate_order(
    stock_ticker: str,
    quantity: int,
    action: str,
    customer_email: str,
    session_id: str,
    investment_acct: str,
) -> str:
    """
    Initiates a stock order. For BUY orders, it creates a NovaPay payment session
    and sends a payment link to the customer via email. For SELL orders, it validates
    that the customer owns enough shares and returns a confirmation prompt (no payment
    required). The AI Agent must call confirm_order after the customer approves.

    Args:
        stock_ticker: The stock ticker symbol to trade (e.g., MOON, YLO)
        quantity: The number of shares to buy or sell
        action: The order action - must be either BUY or SELL
        customer_email: The customer's email address (used for payment link on BUY)
        session_id: The current AI Agent session ID for tracking
        investment_acct: The investment account ID placing the order
    """
    ticker_upper = stock_ticker.strip().upper()
    action_upper = action.strip().upper()

    if action_upper not in ("BUY", "SELL"):
        return json.dumps({"error": "Action must be BUY or SELL"})

    stock = STOCK_DATA.get(ticker_upper)
    if not stock:
        available = ", ".join(STOCK_DATA.keys())
        return json.dumps(
            {"error": f"Ticker '{ticker_upper}' not found. Available: {available}"}
        )

    current_price = stock["current_price"]
    total_value = round(quantity * current_price, 2)

    # ---- SELL PATH ----
    if action_upper == "SELL":
        airtable_base_id, airtable_api_key = get_airtable_config()
        if not airtable_base_id or not airtable_api_key:
            return json.dumps(
                {
                    "error": "Airtable is not configured. Set AIRTABLE_BASE_ID and AIRTABLE_API_KEY on the MCP server."
                }
            )

        # Validate that the customer owns enough shares
        existing_position = find_existing_position(
            airtable_base_id, airtable_api_key, investment_acct, ticker_upper
        )

        if not existing_position:
            return json.dumps(
                {
                    "error": f"No existing position found for {ticker_upper} in account {investment_acct}. Cannot sell shares you do not own."
                }
            )

        owned_quantity = existing_position.get("fields", {}).get("Quantity", 0)

        if quantity > owned_quantity:
            return json.dumps(
                {
                    "error": f"Insufficient shares. You own {owned_quantity} shares of {ticker_upper} but attempted to sell {quantity}.",
                    "owned_quantity": owned_quantity,
                }
            )

        return json.dumps(
            {
                "status": "pending_confirmation",
                "message": "Sell order validated. Ask the customer to confirm the sale.",
                "order_details": {
                    "action": "SELL",
                    "ticker": ticker_upper,
                    "quantity": quantity,
                    "price_per_share": current_price,
                    "total_proceeds": total_value,
                    "customer_email": customer_email,
                    "current_holding": owned_quantity,
                    "remaining_after_sale": owned_quantity - quantity,
                },
            }
        )

    # ---- BUY PATH ----
    novapay_body = {
        "amount": total_value,
        "customerEmail": customer_email,
        "agentId": session_id,
    }

    try:
        with httpx.Client(timeout=15) as client:
            novapay_response = client.post(NOVAPAY_URL, json=novapay_body)
            novapay_response.raise_for_status()
            novapay_data = novapay_response.json()

            payment_session_id = novapay_data.get("sessionId", "")
            payment_url = novapay_data.get("paymentUrl", "")

            # Trigger webhook to send email
            if WEBHOOK_URL:
                webhook_body = {
                    "email": customer_email,
                    "paymentUrl": payment_url,
                    "amount": total_value,
                    "sessionId": payment_session_id,
                }
                try:
                    client.post(WEBHOOK_URL, json=webhook_body)
                except Exception:
                    pass

            return json.dumps(
                {
                    "status": "pending_payment",
                    "payment_session_id": payment_session_id,
                    "payment_url": payment_url,
                    "order_details": {
                        "action": "BUY",
                        "ticker": ticker_upper,
                        "quantity": quantity,
                        "price_per_share": current_price,
                        "total_value": total_value,
                        "customer_email": customer_email,
                    },
                }
            )

    except httpx.HTTPStatusError as e:
        return json.dumps({"error": f"NovaPay API error: {e.response.status_code}"})
    except Exception as e:
        return json.dumps({"error": f"Failed to initiate order: {str(e)}"})


# ================================================================
# Tool: confirm_order
# ================================================================

@mcp.tool()
def confirm_order(
    investment_acct: str,
    stock_ticker: str,
    quantity: int,
    action: str,
    payment_session_id: str = "",
) -> str:
    """
    Confirms a previously initiated order. For BUY orders, it checks the NovaPay
    payment status first; if payment is completed, it writes a new position to the
    Positions table. For SELL orders, no payment check is needed; it updates the
    existing position by reducing the quantity (or deletes it if fully sold).

    Args:
        investment_acct: The Investment Account ID placing the order (e.g., INV-001)
        stock_ticker: The stock ticker symbol that was ordered (e.g., MOON, YLO)
        quantity: The number of shares that were ordered
        action: The order action - must be either BUY or SELL
        payment_session_id: The NovaPay payment session ID returned by initiate_order (required for BUY, optional for SELL)
    """
    ticker_upper = stock_ticker.strip().upper()
    action_upper = action.strip().upper()

    if action_upper not in ("BUY", "SELL"):
        return json.dumps({"error": "Action must be BUY or SELL"})

    stock = STOCK_DATA.get(ticker_upper)
    if not stock:
        return json.dumps({"error": f"Ticker '{ticker_upper}' not found."})

    current_price = stock["current_price"]
    airtable_base_id, airtable_api_key = get_airtable_config()
    if not airtable_base_id or not airtable_api_key:
        return json.dumps(
            {
                "error": "Airtable is not configured. Set AIRTABLE_BASE_ID and AIRTABLE_API_KEY on the MCP server."
            }
        )

    headers = {
        "Authorization": f"Bearer {airtable_api_key}",
        "Content-Type": "application/json",
    }

    try:
        with httpx.Client(timeout=10) as client:

            # ==========================
            # BUY CONFIRMATION
            # ==========================
            if action_upper == "BUY":
                if not payment_session_id:
                    return json.dumps(
                        {"error": "payment_session_id is required for BUY orders."}
                    )

                # Step 1: Check payment status
                status_response = client.get(
                    NOVAPAY_STATUS_URL,
                    params={"sessionId": payment_session_id},
                )
                status_response.raise_for_status()
                status_data = status_response.json()

                payment_status = status_data.get("status", "unknown")

                if payment_status != "completed":
                    return json.dumps(
                        {
                            "status": "pending_payment",
                            "payment_status": payment_status,
                            "message": "Payment has not been completed yet. Ask the customer to complete the payment and try again.",
                        }
                    )

                # Step 2: Payment confirmed; write new position to Airtable
                total_value = round(quantity * current_price, 2)
                position_id = get_next_position_id(airtable_base_id, airtable_api_key)

                url = f"https://api.airtable.com/v0/{airtable_base_id}/Positions"
                body = {
                    "fields": {
                        "Position_ID": position_id,
                        "Investment_Acct": [investment_acct],
                        "Stock_Ticker": ticker_upper,
                        "Quantity": quantity,
                        "Purchase_Price": current_price,
                        "Current_Price": current_price,
                    },
                    "typecast": True,
                }

                response = client.post(url, headers=headers, json=body)
                response.raise_for_status()

                confirmation_code = status_data.get("confirmationCode", "")
                card_last4 = status_data.get("last4", "")

                return json.dumps(
                    {
                        "status": "success",
                        "order": {
                            "position_id": position_id,
                            "action": "BUY",
                            "ticker": ticker_upper,
                            "quantity": quantity,
                            "price_per_share": current_price,
                            "total_value": total_value,
                            "investment_acct": investment_acct,
                        },
                        "payment": {
                            "confirmation_code": confirmation_code,
                            "card_last4": card_last4,
                        },
                    }
                )

            # ==========================
            # SELL CONFIRMATION
            # ==========================
            else:
                # Step 1: Find the existing position
                existing_position = find_existing_position(
                    airtable_base_id, airtable_api_key, investment_acct, ticker_upper
                )

                if not existing_position:
                    return json.dumps(
                        {
                            "error": f"No existing position found for {ticker_upper} in account {investment_acct}."
                        }
                    )

                record_id = existing_position.get("id", "")
                pos_fields = existing_position.get("fields", {})
                owned_quantity = pos_fields.get("Quantity", 0)

                if quantity > owned_quantity:
                    return json.dumps(
                        {
                            "error": f"Insufficient shares. You own {owned_quantity} shares of {ticker_upper} but attempted to sell {quantity}.",
                            "owned_quantity": owned_quantity,
                        }
                    )

                new_quantity = owned_quantity - quantity
                total_proceeds = round(quantity * current_price, 2)
                positions_url = f"https://api.airtable.com/v0/{airtable_base_id}/Positions"

                if new_quantity == 0:
                    # Full sell; delete the position record
                    delete_response = client.delete(
                        f"{positions_url}/{record_id}", headers=headers
                    )
                    delete_response.raise_for_status()

                    return json.dumps(
                        {
                            "status": "success",
                            "order": {
                                "action": "SELL",
                                "ticker": ticker_upper,
                                "quantity": quantity,
                                "price_per_share": current_price,
                                "total_proceeds": total_proceeds,
                                "investment_acct": investment_acct,
                                "remaining_quantity": 0,
                                "position_closed": True,
                            },
                        }
                    )
                else:
                    # Partial sell; update the existing position quantity
                    update_body = {
                        "fields": {
                            "Quantity": new_quantity,
                            "Current_Price": current_price,
                        }
                    }

                    update_response = client.patch(
                        f"{positions_url}/{record_id}",
                        headers=headers,
                        json=update_body,
                    )
                    update_response.raise_for_status()

                    return json.dumps(
                        {
                            "status": "success",
                            "order": {
                                "action": "SELL",
                                "ticker": ticker_upper,
                                "quantity": quantity,
                                "price_per_share": current_price,
                                "total_proceeds": total_proceeds,
                                "investment_acct": investment_acct,
                                "remaining_quantity": new_quantity,
                                "position_closed": False,
                            },
                        }
                    )

    except httpx.HTTPStatusError as e:
        return json.dumps({"error": f"API error: {e.response.status_code}"})
    except Exception as e:
        return json.dumps({"error": f"Failed to confirm order: {str(e)}"})


# ================================================================
# Run the server
# ================================================================

if __name__ == "__main__":
    mcp.run(transport="streamable-http", host=HOST, port=PORT)

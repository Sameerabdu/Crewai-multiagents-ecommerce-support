from datetime import date
from pathlib import Path
import threading
import pandas as pd
from mcp.server.fastmcp import FastMCP

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"

PRODUCTS_PATH = DATA_DIR / "products.xlsx"
CART_PATH = DATA_DIR / "cart.xlsx"
ORDERS_PATH = DATA_DIR / "order_detail.xlsx"

# Lock to prevent overlapping Excel writes on concurrent requests
EXCEL_LOCK = threading.Lock()

CART_COLUMNS = [
    "Cart ID",
    "Customer ID",
    "Product ID",
    "Product Name",
    "Quantity",
    "Unit Price (INR)",
    "Subtotal (INR)",
    "Cart Status",
    "Added Date",
]

mcp = FastMCP("OrderCartMCPServer")


def _load_df(path: Path, columns: list[str] | None = None) -> pd.DataFrame:
    if not path.exists():
        return pd.DataFrame(columns=columns or [])
    df = pd.read_excel(path, dtype={"Product ID": str, "Customer ID": str, "Order ID": str, "Cart ID": str})
    return df


def _save_df(path: Path, df: pd.DataFrame) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_suffix(".tmp.xlsx")
    df.to_excel(tmp_path, index=False)
    tmp_path.replace(path)


def _next_cart_id(df: pd.DataFrame) -> str:
    if df.empty or "Cart ID" not in df.columns:
        return "CART-1001"
    nums = []
    for val in df["Cart ID"].dropna().astype(str):
        digits = "".join(ch for ch in val if ch.isdigit())
        if digits:
            nums.append(int(digits))
    next_num = (max(nums) + 1000) if nums else 1001
    return f"CART-{next_num}"


@mcp.tool()
def search_products(query: str = "", category: str = "") -> dict:
    """Search products.xlsx by Product ID, Product Name, Category, or Brand."""
    df = _load_df(PRODUCTS_PATH)
    if df.empty:
        return {"ok": False, "error": "products.xlsx is empty or missing.", "products": []}

    filtered = df.copy()
    q = (query or "").strip().lower()
    cat = (category or "").strip().lower()

    if cat:
        filtered = filtered[filtered["Category"].fillna("").astype(str).str.lower().str.contains(cat, regex=False)]

    if q:
        mask = (
            filtered["Product ID"].fillna("").astype(str).str.lower().str.contains(q, regex=False)
            | filtered["Product Name"].fillna("").astype(str).str.lower().str.contains(q, regex=False)
            | filtered["Brand"].fillna("").astype(str).str.lower().str.contains(q, regex=False)
            | filtered["Category"].fillna("").astype(str).str.lower().str.contains(q, regex=False)
        )
        filtered = filtered[mask]

    return {
        "ok": True,
        "count": len(filtered),
        "products": filtered.head(20).to_dict(orient="records"),
    }


@mcp.tool()
def get_cart(customer_id: str) -> dict:
    """Fetch current cart items and total INR subtotal for a Customer ID from cart.xlsx."""
    cid = (customer_id or "").strip()
    if not cid:
        return {"ok": False, "error": "Customer ID is required."}

    with EXCEL_LOCK:
        df = _load_df(CART_PATH, CART_COLUMNS)

    if df.empty:
        return {"ok": True, "customer_id": cid, "items": [], "total_inr": 0.0}

    user_df = df[df["Customer ID"].fillna("").astype(str).str.strip() == cid]
    items = user_df.to_dict(orient="records")
    total_inr = float(pd.to_numeric(user_df["Subtotal (INR)"], errors="coerce").fillna(0).sum()) if not user_df.empty else 0.0

    return {
        "ok": True,
        "customer_id": cid,
        "item_count": len(items),
        "total_inr": round(total_inr, 2),
        "items": items,
    }


@mcp.tool()
def update_cart_item(customer_id: str, product_id: str, quantity: int = 1) -> dict:
    """Add, update quantity, or remove (if quantity <= 0) a product in cart.xlsx using products.xlsx."""
    cid = (customer_id or "").strip()
    pid = (product_id or "").strip()
    if not cid or not pid:
        return {"ok": False, "error": "Both Customer ID and Product ID are required."}

    with EXCEL_LOCK:
        products_df = _load_df(PRODUCTS_PATH)
        if products_df.empty:
            return {"ok": False, "error": "products.xlsx is empty or missing."}

        prod_matches = products_df[products_df["Product ID"].fillna("").astype(str).str.strip() == pid]
        if prod_matches.empty:
            return {"ok": False, "error": f"Product ID '{pid}' not found in products.xlsx."}

        prod = prod_matches.iloc[0]
        product_name = str(prod["Product Name"])
        unit_price = float(pd.to_numeric(prod["Price (INR)"], errors="coerce") or 0.0)
        stock_qty = int(pd.to_numeric(prod["Stock Quantity"], errors="coerce") or 0)
        stock_status = str(prod.get("Stock Status", "")).strip()

        cart_df = _load_df(CART_PATH, CART_COLUMNS)
        for col in CART_COLUMNS:
            if col not in cart_df.columns:
                cart_df[col] = None

        user_mask = (cart_df["Customer ID"].fillna("").astype(str).str.strip() == cid) & (
            cart_df["Product ID"].fillna("").astype(str).str.strip() == pid
        )

        # Remove item if quantity <= 0
        if quantity <= 0:
            cart_df = cart_df[~user_mask].copy()
            _save_df(CART_PATH, cart_df)
            return {
                "ok": True,
                "action": "removed",
                "customer_id": cid,
                "product_id": pid,
                "product_name": product_name,
            }

        # Check stock availability
        if stock_qty <= 0 or stock_status.lower() == "out of stock":
            return {
                "ok": False,
                "error": f"'{product_name}' ({pid}) is currently out of stock (Stock Quantity: {stock_qty}).",
            }
        if quantity > stock_qty:
            return {
                "ok": False,
                "error": f"Requested quantity ({quantity}) exceeds available stock ({stock_qty}) for '{product_name}'.",
            }

        subtotal = round(unit_price * quantity, 2)
        today_str = date.today().isoformat()

        if user_mask.any():
            idx = cart_df[user_mask].index[0]
            cart_df.loc[idx, "Product Name"] = product_name
            cart_df.loc[idx, "Quantity"] = int(quantity)
            cart_df.loc[idx, "Unit Price (INR)"] = unit_price
            cart_df.loc[idx, "Subtotal (INR)"] = subtotal
            cart_df.loc[idx, "Cart Status"] = "Active"
            cart_df.loc[idx, "Added Date"] = today_str
            action = "updated"
            cart_id = str(cart_df.loc[idx, "Cart ID"])
        else:
            cart_id = _next_cart_id(cart_df)
            new_row = {
                "Cart ID": cart_id,
                "Customer ID": cid,
                "Product ID": pid,
                "Product Name": product_name,
                "Quantity": int(quantity),
                "Unit Price (INR)": unit_price,
                "Subtotal (INR)": subtotal,
                "Cart Status": "Active",
                "Added Date": today_str,
            }
            cart_df = pd.concat([cart_df, pd.DataFrame([new_row])], ignore_index=True)
            action = "appended"

        _save_df(CART_PATH, cart_df)

    return {
        "ok": True,
        "action": action,
        "cart_id": cart_id,
        "customer_id": cid,
        "product_id": pid,
        "product_name": product_name,
        "quantity": int(quantity),
        "unit_price_inr": unit_price,
        "subtotal_inr": subtotal,
    }


@mcp.tool()
def clear_cart(customer_id: str) -> dict:
    """Clear all cart rows for a given Customer ID in cart.xlsx."""
    cid = (customer_id or "").strip()
    if not cid:
        return {"ok": False, "error": "Customer ID is required."}

    with EXCEL_LOCK:
        cart_df = _load_df(CART_PATH, CART_COLUMNS)
        if cart_df.empty:
            return {"ok": True, "customer_id": cid, "removed_rows": 0}

        mask = cart_df["Customer ID"].fillna("").astype(str).str.strip() == cid
        removed_rows = int(mask.sum())
        updated_df = cart_df[~mask].copy()
        _save_df(CART_PATH, updated_df)

    return {
        "ok": True,
        "customer_id": cid,
        "removed_rows": removed_rows,
        "message": f"Cleared {removed_rows} cart item(s) for {cid}.",
    }


@mcp.tool()
def get_order_details(customer_id: str = "", order_id: str = "") -> dict:
    """Look up order records from order_detail.xlsx by Order ID and/or Customer ID."""
    cid = (customer_id or "").strip()
    oid = (order_id or "").strip()

    if not cid and not oid:
        return {"ok": False, "error": "Provide at least an Order ID or Customer ID."}

    df = _load_df(ORDERS_PATH)
    if df.empty:
        return {"ok": False, "error": "order_detail.xlsx is empty or missing.", "orders": []}

    filtered = df.copy()
    if oid:
        filtered = filtered[filtered["Order ID"].fillna("").astype(str).str.strip().str.lower() == oid.lower()]
    if cid:
        filtered = filtered[filtered["Customer ID"].fillna("").astype(str).str.strip().str.lower() == cid.lower()]

    return {
        "ok": True,
        "count": len(filtered),
        "orders": filtered.to_dict(orient="records"),
    }


if __name__ == "__main__":
    mcp.run(transport="stdio")
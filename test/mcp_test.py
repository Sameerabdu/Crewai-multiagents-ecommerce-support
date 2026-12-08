import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from mcp_servers.order_mcp import (
    clear_cart,
    get_cart,
    get_order_details,
    search_products,
    update_cart_item,
)
from mcp_servers.support_mcp import escalate_to_human_support, search_faq_hybrid


def run_direct_tests():
    print("--- 1. Order MCP: Search Products ---")
    print(search_products(""))

    print("\n--- 2. Order MCP: Orders & Cart ---")
    print(get_order_details(customer_id="CUST-101"))  # Replace with a real Customer ID from your sheet
    print(get_cart("CUST-101"))

    print("\n--- 3. Order MCP: Update & Clear Cart ---")
    # Uncomment to test mutating cart.xlsx:
    # print(update_cart_item.fn(customer_id="CUST-101", product_id="PROD-1", quantity=2))
    # print(get_cart.fn("CUST-101"))
    # print(clear_cart.fn("CUST-101"))

    print("\n--- 4. Support MCP: Hybrid RAG + Persisted FAISS ---")
    faq_res = search_faq_hybrid("return policy")
    print(faq_res)
    print("FAISS index exists:", (ROOT / "data" / "faq_faiss.index").exists())
    print("FAISS meta exists: ", (ROOT / "data" / "faq_meta.json").exists())

    print("\n--- 5. Support MCP: Escalation Log ---")
    print(
        escalate_to_human_support(
            customer_id="CUST-101",
            customer_email="test@example.com",
            subject="Test Escalation",
            issue_summary="Testing ticket logging from tests/test_mcps.py",
        )
    )


if __name__ == "__main__":
    run_direct_tests()
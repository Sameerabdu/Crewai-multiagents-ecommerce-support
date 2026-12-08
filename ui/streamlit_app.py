from pathlib import Path
import os
from docx import Document
import pandas as pd
import requests
import streamlit as st

ROOT_DIR = Path(__file__).resolve().parent.parent
FAQ_DOC_PATH = ROOT_DIR / "data" / "FAQ_Document.docx"
DEFAULT_API_URL = os.getenv("API_BASE_URL", "http://127.0.0.1:8000").strip()

st.set_page_config(
    page_title="E-Commerce Multi-Agent Support Hub",
    page_icon="🛒",
    layout="wide",
)

# Subtle styling for a clean, modern buildathon UI
st.markdown(
    """
    <style>
        .block-container {
            padding-top: 1.4rem;
            padding-bottom: 1.5rem;
        }
        .hero-banner {
            background: linear-gradient(120deg, #0f172a 0%, #1e293b 55%, #0f766e 100%);
            color: #f8fafc;
            padding: 1.1rem 1.4rem;
            border-radius: 12px;
            margin-bottom: 1rem;
            border: 1px solid rgba(255, 255, 255, 0.08);
        }
        .hero-banner h2 {
            margin: 0 0 0.25rem 0;
            font-size: 1.45rem;
            color: #ffffff;
        }
        .hero-banner p {
            margin: 0;
            font-size: 0.9rem;
            color: #cbd5e1;
        }
        .status-pill {
            display: inline-block;
            padding: 0.2rem 0.65rem;
            border-radius: 999px;
            font-size: 0.78rem;
            font-weight: 600;
        }
        .pill-ok {
            background-color: #dcfce7;
            color: #166534;
        }
        .pill-warn {
            background-color: #fee2e2;
            color: #991b1b;
        }
    </style>
    """,
    unsafe_allow_html=True,
)


def check_backend_health(api_url: str) -> bool:
    try:
        resp = requests.get(f"{api_url.rstrip('/')}/health", timeout=3)
        return resp.status_code == 200
    except Exception:
        return False


def fetch_store_df(api_url: str, resource: str) -> pd.DataFrame:
    try:
        resp = requests.get(f"{api_url.rstrip('/')}/store/{resource}", timeout=5)
        if resp.status_code == 200:
            rows = resp.json().get("rows", [])
            return pd.DataFrame(rows)
    except Exception:
        pass
    return pd.DataFrame()


def load_faq_preview(docx_path: Path) -> str:
    if not docx_path.exists():
        return "_FAQ_Document.docx not found in `data/`._"
    doc = Document(docx_path)
    lines: list[str] = []
    for p in doc.paragraphs:
        txt = p.text.strip()
        if not txt:
            continue
        style = (p.style.name or "").lower()
        if "heading 1" in style:
            lines.append(f"### {txt}")
        elif "heading" in style:
            lines.append(f"#### {txt}")
        else:
            lines.append(txt)
    for table in doc.tables:
        lines.append("\n**Policy Table:**")
        for row in table.rows:
            cells = [c.text.strip() for c in row.cells if c.text.strip()]
            if cells:
                lines.append("- " + " | ".join(cells))
    return "\n\n".join(lines) if lines else "_FAQ_Document.docx is empty._"


def send_chat_message(
    api_url: str,
    message: str,
    customer_id: str,
    customer_email: str,
    order_id: str,
) -> dict:
    payload = {
        "message": message,
        "customer_id": customer_id,
        "customer_email": customer_email,
        "order_id": order_id,
    }
    resp = requests.post(f"{api_url.rstrip('/')}/chat", json=payload, timeout=90)
    resp.raise_for_status()
    return resp.json()


# Session state initialization
if "messages" not in st.session_state:
    st.session_state.messages = [
        {
            "role": "assistant",
            "content": (
                "Hi! I'm your **E-Commerce Multi-Agent Support Assistant**. "
                "Ask me to search products, update or clear your cart, check an order, "
                "look up store policies in **FAQ_Document.docx**, or escalate an issue to human support."
            ),
            "meta": None,
        }
    ]
if "pending_prompt" not in st.session_state:
    st.session_state.pending_prompt = None

# Sidebar: Customer & Connection Controls
with st.sidebar:
    st.header("Session & Store Settings")
    api_url = st.text_input("FastAPI Base URL", value=DEFAULT_API_URL)
    backend_online = check_backend_health(api_url)

    if backend_online:
        st.markdown('<span class="status-pill pill-ok">● FastAPI Connected</span>', unsafe_allow_html=True)
    else:
        st.markdown('<span class="status-pill pill-warn">● FastAPI Offline</span>', unsafe_allow_html=True)
        st.caption("Start backend: `uvicorn app.main:app --reload --port 8000`")

    st.divider()
    customer_id = st.text_input("Customer ID", value="CUST-101")
    customer_email = st.text_input("Customer Email", value="customer@example.com")
    order_id = st.text_input("Default Order ID (Optional)", value="")

    col_b1, col_b2 = st.columns(2)
    with col_b1:
        if st.button("Refresh Store", use_container_width=True):
            st.rerun()
    with col_b2:
        if st.button("Clear Chat", use_container_width=True):
            st.session_state.messages = st.session_state.messages[:1]
            st.rerun()

# Top Banner
st.markdown(
    """
    <div class="hero-banner">
        <h2>E-Commerce Multi-Agent Support Console</h2>
        <p>Hierarchical CrewAI Router • Order &amp; Cart MCP • Persisted Hybrid RAG • Guardrails • Live Store View</p>
    </div>
    """,
    unsafe_allow_html=True,
)

# Top Metrics Row
products_df = fetch_store_df(api_url, "products") if backend_online else pd.DataFrame()
cart_df = fetch_store_df(api_url, "cart") if backend_online else pd.DataFrame()
orders_df = fetch_store_df(api_url, "orders") if backend_online else pd.DataFrame()
escalations_df = fetch_store_df(api_url, "escalations") if backend_online else pd.DataFrame()

user_cart_df = (
    cart_df[cart_df["Customer ID"].astype(str).str.strip() == customer_id.strip()]
    if not cart_df.empty and "Customer ID" in cart_df.columns
    else pd.DataFrame()
)

m1, m2, m3, m4 = st.columns(4)
m1.metric("Catalog Products", len(products_df))
m2.metric(f"Cart Items ({customer_id})", len(user_cart_df))
m3.metric("Total Orders", len(orders_df))
m4.metric("Escalation Tickets", len(escalations_df))

# Main Two-Column Workspace: Chat (Left) + Live Store View (Right)
chat_col, store_col = st.columns([1.1, 1.25], gap="large")

with chat_col:
    st.subheader("Support Chat")

    # Quick test prompt chips
    st.caption("Try a sample prompt:")
    q1, q2, q3 = st.columns(3)
    if q1.button("Show my cart", use_container_width=True):
        st.session_state.pending_prompt = f"Show my current cart for customer {customer_id}"
    if q2.button("Return policy?", use_container_width=True):
        st.session_state.pending_prompt = "What is the return and refund policy?"
    if q3.button("Escalate issue", use_container_width=True):
        st.session_state.pending_prompt = (
            "Please escalate my issue to human support: my item arrived damaged and I need urgent help."
        )

    chat_container = st.container(height=430)
    with chat_container:
        for msg in st.session_state.messages:
            with st.chat_message(msg["role"]):
                st.markdown(msg["content"])
                if msg.get("meta"):
                    with st.expander("Routing & Guardrail Details", expanded=False):
                        st.json(msg["meta"])

    prompt_input = st.chat_input("Ask about products, cart, orders, policies, or escalation...")
    active_prompt = st.session_state.pending_prompt or prompt_input
    st.session_state.pending_prompt = None

    if active_prompt:
        st.session_state.messages.append({"role": "user", "content": active_prompt, "meta": None})
        with chat_container:
            with st.chat_message("user"):
                st.markdown(active_prompt)

            with st.chat_message("assistant"):
                with st.spinner("Managing Agent routing & specialists working..."):
                    try:
                        data = send_chat_message(
                            api_url=api_url,
                            message=active_prompt,
                            customer_id=customer_id,
                            customer_email=customer_email,
                            order_id=order_id,
                        )
                        reply = data.get("response", "")
                        meta = {
                            "allowed": data.get("allowed"),
                            "guardrail_reason": data.get("guardrail_reason"),
                            **(data.get("metadata") or {}),
                        }
                        st.markdown(reply)
                        with st.expander("Routing & Guardrail Details", expanded=False):
                            st.json(meta)
                        st.session_state.messages.append(
                            {"role": "assistant", "content": reply, "meta": meta}
                        )
                    except requests.exceptions.RequestException as exc:
                        err_msg = f"Could not reach FastAPI backend at `{api_url}`: {exc}"
                        st.error(err_msg)
                        st.session_state.messages.append(
                            {"role": "assistant", "content": err_msg, "meta": None}
                        )

        st.rerun()

with store_col:
    st.subheader("Live Store View")
    tab_cart, tab_orders, tab_products, tab_faq, tab_esc = st.tabs(
        ["🛒 Cart", "📦 Orders", "🏷️ Products", "📄 FAQ Doc", "✉️ Escalations"]
    )

    with tab_cart:
        st.caption("Live `cart.xlsx` view (filtered for active Customer ID below, plus full sheet)")
        if not user_cart_df.empty:
            st.markdown(f"**Active Cart for `{customer_id}`**")
            st.dataframe(user_cart_df, use_container_width=True, hide_index=True)
        else:
            st.info(f"No cart rows found for `{customer_id}`.")

        if not cart_df.empty:
            with st.expander("All Cart Rows (`cart.xlsx`)", expanded=False):
                st.dataframe(cart_df, use_container_width=True, hide_index=True)

    with tab_orders:
        st.caption("Live `order_detail.xlsx` view")
        if not orders_df.empty:
            st.dataframe(orders_df, use_container_width=True, hide_index=True)
        else:
            st.info("No order records available yet.")

    with tab_products:
        st.caption("Live `products.xlsx` catalog & INR stock levels")
        if not products_df.empty:
            st.dataframe(products_df, use_container_width=True, hide_index=True)
        else:
            st.info("No product records available yet.")

    with tab_faq:
        st.caption("Source document: `data/FAQ_Document.docx` (indexed via BM25 + persisted FAISS)")
        st.markdown(load_faq_preview(FAQ_DOC_PATH))

    with tab_esc:
        st.caption("Live `data/escalations_log.xlsx` human-support handoff log")
        if not escalations_df.empty:
            st.dataframe(escalations_df, use_container_width=True, hide_index=True)
        else:
            st.info("No escalation tickets logged yet.")
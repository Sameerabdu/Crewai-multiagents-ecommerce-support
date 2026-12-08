from pathlib import Path
import os
import sys
from dotenv import load_dotenv
from crewai import Agent, Crew, LLM, Process, Task
from crewai_tools import MCPServerAdapter
from mcp import StdioServerParameters

load_dotenv()

ROOT_DIR = Path(__file__).resolve().parent.parent
ORDER_MCP_PATH = ROOT_DIR / "mcp_servers" / "order_mcp.py"
SUPPORT_MCP_PATH = ROOT_DIR / "mcp_servers" / "support_mcp.py"
MEMORY_DIR = ROOT_DIR / ".crewai" / "memory"


def _get_llm() -> LLM:
    model = os.getenv("MODEL_NAME", "gpt-4o-mini").strip()
    return LLM(model=model, temperature=0.2)


def run_support_crew(
    user_query: str,
    customer_id: str = "CUST-101",
    customer_email: str = "customer@example.com",
    order_id: str = "",
) -> dict:
    """Execute hierarchical routing via Managing Agent -> Order Agent & Support Agent with MCP tools."""
    MEMORY_DIR.mkdir(parents=True, exist_ok=True)
    os.environ.setdefault("CREWAI_STORAGE_DIR", str(MEMORY_DIR))

    llm = _get_llm()

    order_params = StdioServerParameters(
        command=sys.executable,
        args=[str(ORDER_MCP_PATH)],
    )
    support_params = StdioServerParameters(
        command=sys.executable,
        args=[str(SUPPORT_MCP_PATH)],
    )

    with MCPServerAdapter(order_params) as order_tools, MCPServerAdapter(support_params) as support_tools:
        order_tool_names = [t.name for t in order_tools]
        support_tool_names = [t.name for t in support_tools]

        managing_agent = Agent(
            role="E-Commerce Support Managing Router Agent",
            goal=(
                "Analyze the customer's request, delegate order/product/cart work to the Order & Cart "
                "Specialist Agent, delegate FAQ/policy/human-escalation work to the Customer Support "
                "FAQ & Escalation Agent, and return a clear, unified final answer."
            ),
            backstory=(
                "You are the hierarchical supervisor for an e-commerce support team. "
                "You never guess order statuses, cart balances, stock counts, or store policies. "
                "Delegate product searches, cart updates/clears, and order lookups to the Order & Cart "
                "Specialist Agent; delegate FAQ Hybrid RAG lookups and Gmail human escalations to the "
                "Customer Support FAQ & Escalation Agent. If a query spans both domains, coordinate both."
            ),
            llm=llm,
            allow_delegation=True,
            verbose=False,
        )

        order_agent = Agent(
            role="Order & Cart Specialist Agent",
            goal=(
                "Handle product searches, shopping cart reads/updates/clears, and order status lookups "
                "accurately using the Order MCP tools."
            ),
            backstory=(
                "You are a precise e-commerce order and cart specialist. Always use your Order MCP tools "
                "to inspect or modify products.xlsx, cart.xlsx, and order_detail.xlsx. "
                "Report exact INR prices, quantities, stock statuses, and order statuses from tool outputs."
            ),
            tools=order_tools,
            llm=llm,
            allow_delegation=False,
            verbose=False,
        )

        support_agent = Agent(
            role="Customer Support FAQ & Escalation Agent",
            goal=(
                "Answer policy and FAQ questions using Hybrid RAG over FAQ_Document.docx, or escalate "
                "unresolved/complex issues to human support via the escalation tool."
            ),
            backstory=(
                "You are a helpful customer support specialist. First search FAQ_Document.docx using "
                "search_faq_hybrid for policy, return, shipping, refund, or damaged-item questions. "
                "If an issue involves a billing/account exception, cannot be resolved from FAQs, or the "
                "customer requests human support, call escalate_to_human_support with full context."
            ),
            tools=support_tools,
            llm=llm,
            allow_delegation=False,
            verbose=False,
        )

        customer_request_task = Task(
            description=(
                f"Customer ID: {customer_id}\n"
                f"Customer Email: {customer_email}\n"
                f"Order ID (optional): {order_id or 'Not provided'}\n"
                f"Customer Message: {user_query}\n\n"
                "Fulfill this request using the appropriate specialist agent(s):\n"
                "- Order & Cart Specialist Agent: products, cart add/update/remove/clear/view, and orders.\n"
                "- Customer Support FAQ & Escalation Agent: FAQ_Document.docx policies and human escalation.\n"
                "Do not fabricate data not returned by MCP tools."
            ),
            expected_output="A clear, accurate, and complete response grounded in MCP tool outputs.",
            agent=managing_agent,
        )

        crew = Crew(
            agents=[order_agent, support_agent],
            tasks=[customer_request_task],
            process=Process.hierarchical,
            manager_agent=managing_agent,
            memory=True,
            verbose=False,
        )

        result = crew.kickoff()
        final_text = str(result.raw if hasattr(result, "raw") else result)

        return {
            "response": final_text,
            "process": "hierarchical",
            "loaded_order_tools": order_tool_names,
            "loaded_support_tools": support_tool_names,
        }
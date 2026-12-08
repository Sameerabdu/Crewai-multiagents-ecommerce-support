from pathlib import Path
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
import pandas as pd
from pydantic import BaseModel, Field

from app.crew import run_support_crew
from app.guardrails import sanitize_output, validate_input

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"

app = FastAPI(title="E-Commerce Multi-Agent Support API", version="1.0.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


class ChatRequest(BaseModel):
    message: str = Field(..., min_length=1)
    customer_id: str = Field(default="CUST-101")
    customer_email: str = Field(default="customer@example.com")
    order_id: str = Field(default="")


class ChatResponse(BaseModel):
    allowed: bool
    response: str
    guardrail_reason: str | None = None
    metadata: dict = Field(default_factory=dict)


@app.get("/health")
def health_check() -> dict:
    return {"status": "ok", "service": "ecommerce-multiagent-support"}


@app.post("/chat", response_model=ChatResponse)
def chat_endpoint(payload: ChatRequest) -> ChatResponse:
    # 1. Input Guardrail (Step 2)
    input_check = validate_input(payload.message, customer_id=payload.customer_id)
    if not input_check.allowed:
        return ChatResponse(
            allowed=False,
            response=sanitize_output(input_check.message),
            guardrail_reason=input_check.reason,
            metadata={"stage": "input_guardrail"},
        )

    # 2. Multi-Agent Crew + MCP Tools (Step 5)
    try:
        crew_output = run_support_crew(
            user_query=input_check.message,
            customer_id=payload.customer_id.strip(),
            customer_email=payload.customer_email.strip(),
            order_id=payload.order_id.strip(),
        )
    except Exception as exc:
        safe_err = sanitize_output(f"Traceback (most recent call last): {exc}")
        raise HTTPException(status_code=500, detail=safe_err) from exc

    # 3. Output Guardrail (Step 2)
    clean_response = sanitize_output(crew_output.get("response", ""))

    return ChatResponse(
        allowed=True,
        response=clean_response,
        guardrail_reason=None,
        metadata={
            "order_tools": crew_output.get("loaded_order_tools", []),
            "support_tools": crew_output.get("loaded_support_tools", []),
        },
    )


@app.get("/store/{resource}")
def get_store_resource(resource: str) -> dict:
    file_map = {
        "products": DATA_DIR / "products.xlsx",
        "cart": DATA_DIR / "cart.xlsx",
        "orders": DATA_DIR / "order_detail.xlsx",
        "escalations": DATA_DIR / "escalations_log.xlsx",
    }
    if resource not in file_map:
        raise HTTPException(status_code=404, detail=f"Unknown resource '{resource}'.")

    path = file_map[resource]
    if not path.exists():
        return {"resource": resource, "rows": []}

    df = pd.read_excel(path)
    df = df.fillna("")
    return {"resource": resource, "count": len(df), "rows": df.to_dict(orient="records")}
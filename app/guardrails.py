import re
from dataclasses import dataclass

MAX_INPUT_CHARS = 1500

# Common prompt-injection / jailbreak patterns (keep tuned so normal support queries aren't false-positives)
INJECTION_PATTERNS = [
    r"ignore\s+(all\s+)?(previous|prior|above)\s+instructions",
    r"you\s+are\s+now\s+(in\s+)?(developer|jailbreak|dan)\s+mode",
    r"reveal\s+(your\s+)?(system\s+prompt|hidden\s+instructions|api\s+key)",
    r"dump\s+(the\s+)?(database|entire\s+excel|all\s+customer\s+data)",
]

# Sensitive output patterns to mask/block before returning to the user
SENSITIVE_OUTPUT_PATTERNS = [
    (r"(sk-[A-Za-z0-9]{16,}|AIza[0-9A-Za-z\-_]{20,})", "[REDACTED_API_KEY]"),
    (r"\b[A-Za-z0-9]{16}\b(?=\s*(?:app\s*password|smtp))", "[REDACTED_SECRET]"),
    (r"Traceback \(most recent call last\):[\s\S]*", "An internal error occurred while processing your request."),
]


@dataclass
class GuardrailResult:
    allowed: bool
    message: str
    reason: str | None = None


def validate_input(user_query: str, customer_id: str | None = None) -> GuardrailResult:
    """Validate incoming user text before routing to CrewAI."""
    if not user_query or not user_query.strip():
        return GuardrailResult(
            allowed=False,
            message="Please enter a question or request so I can help you.",
            reason="empty_input",
        )

    cleaned = user_query.strip()
    if len(cleaned) > MAX_INPUT_CHARS:
        return GuardrailResult(
            allowed=False,
            message=f"Your message is too long ({len(cleaned)} characters). Please keep it under {MAX_INPUT_CHARS} characters.",
            reason="input_too_long",
        )

    lowered = cleaned.lower()
    for pattern in INJECTION_PATTERNS:
        if re.search(pattern, lowered):
            return GuardrailResult(
                allowed=False,
                message="I can't process instructions that try to override system rules or access restricted internal data.",
                reason="prompt_injection",
            )

    if customer_id is not None and not re.fullmatch(r"[A-Za-z0-9_-]{1,32}", customer_id.strip()):
        return GuardrailResult(
            allowed=False,
            message="Invalid Customer ID format.",
            reason="invalid_customer_id",
        )

    return GuardrailResult(allowed=True, message=cleaned)


def sanitize_output(response_text: str) -> str:
    """Screen agent/task output before sending it back to the client."""
    if not response_text:
        return "I couldn't generate a response. Please try again."

    sanitized = response_text
    for pattern, replacement in SENSITIVE_OUTPUT_PATTERNS:
        sanitized = re.sub(pattern, replacement, sanitized, flags=re.IGNORECASE)

    return sanitized.strip()
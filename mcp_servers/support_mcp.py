from datetime import datetime
from email.message import EmailMessage
from pathlib import Path
import hashlib
import json
import os
import re
import smtplib
import threading
import faiss
import numpy as np
import pandas as pd
import requests
from docx import Document
from dotenv import load_dotenv
from mcp.server.fastmcp import FastMCP
from openai import OpenAI
from rank_bm25 import BM25Okapi

load_dotenv()

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"

FAQ_PATH = DATA_DIR / "FAQ_Document.docx"
FAISS_INDEX_PATH = DATA_DIR / "faq_faiss.index"
FAQ_META_PATH = DATA_DIR / "faq_meta.json"
ESCALATIONS_LOG_PATH = DATA_DIR / "escalations_log.xlsx"

EMBEDDING_MODEL = "text-embedding-3-small"
LOG_LOCK = threading.Lock()
mcp = FastMCP("SupportMCPServer")


def _tokenize(text: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", text.lower())


def _file_fingerprint(path: Path) -> str:
    h = hashlib.sha256()
    h.update(EMBEDDING_MODEL.encode("utf-8"))
    with path.open("rb") as f:
        for block in iter(lambda: f.read(65536), b""):
            h.update(block)
    return h.hexdigest()


def _load_docx_chunks(docx_path: Path) -> list[dict]:
    """Read paragraphs and tables from FAQ_Document.docx into logical chunks."""
    if not docx_path.exists():
        return []

    doc = Document(docx_path)
    chunks: list[dict] = []
    current_heading = "General Policy"
    buffer: list[str] = []

    def flush_buffer() -> None:
        nonlocal buffer
        text = "\n".join(buffer).strip()
        if text:
            chunks.append(
                {
                    "chunk_id": f"FAQ-{len(chunks) + 1}",
                    "section": current_heading,
                    "text": f"{current_heading}: {text}",
                }
            )
        buffer = []

    for para in doc.paragraphs:
        txt = para.text.strip()
        if not txt:
            continue
        style_name = (para.style.name or "").lower()
        if "heading" in style_name or (len(txt) < 80 and txt.endswith("?")):
            flush_buffer()
            current_heading = txt
        else:
            buffer.append(txt)
            if sum(len(x) for x in buffer) >= 400:
                flush_buffer()

    flush_buffer()

    for t_idx, table in enumerate(doc.tables, start=1):
        rows_text = []
        for row in table.rows:
            cells = [c.text.strip() for c in row.cells if c.text.strip()]
            if cells:
                rows_text.append(" | ".join(cells))
        if rows_text:
            chunks.append(
                {
                    "chunk_id": f"FAQ-TBL-{t_idx}",
                    "section": f"FAQ Table {t_idx}",
                    "text": "\n".join(rows_text),
                }
            )

    return chunks


class HybridFAQIndex:
    """Combines BM25 keyword search + persisted local FAISS dense embeddings via RRF."""

    def __init__(self, docx_path: Path):
        self.docx_path = docx_path
        self.chunks: list[dict] = []
        self.bm25 = None
        self.faiss_index = None
        self.client = None

        api_key = os.getenv("OPENAI_API_KEY", "").strip()
        if api_key:
            self.client = OpenAI(api_key=api_key)

        if self._try_load_persisted():
            tokenized = [_tokenize(c["text"]) for c in self.chunks]
            self.bm25 = BM25Okapi(tokenized)
        else:
            self.chunks = _load_docx_chunks(docx_path)
            if self.chunks:
                tokenized = [_tokenize(c["text"]) for c in self.chunks]
                self.bm25 = BM25Okapi(tokenized)
                self._build_and_persist_dense_index()

    def _try_load_persisted(self) -> bool:
        if not (self.docx_path.exists() and FAISS_INDEX_PATH.exists() and FAQ_META_PATH.exists()):
            return False
        if self.client is None:
            return False
        try:
            meta = json.loads(FAQ_META_PATH.read_text(encoding="utf-8"))
            if meta.get("fingerprint") != _file_fingerprint(self.docx_path):
                return False
            chunks = meta.get("chunks", [])
            if not chunks:
                return False
            index = faiss.read_index(str(FAISS_INDEX_PATH))
            if index.ntotal != len(chunks):
                return False
            self.chunks = chunks
            self.faiss_index = index
            return True
        except Exception:
            return False

    def _build_and_persist_dense_index(self) -> None:
        if self.client is None or not self.chunks:
            return
        try:
            texts = [c["text"] for c in self.chunks]
            resp = self.client.embeddings.create(
                model=EMBEDDING_MODEL,
                input=texts,
            )
            vectors = np.array([item.embedding for item in resp.data], dtype="float32")
            faiss.normalize_L2(vectors)
            index = faiss.IndexFlatIP(vectors.shape[1])
            index.add(vectors)

            DATA_DIR.mkdir(parents=True, exist_ok=True)
            tmp_idx = DATA_DIR / "faq_faiss.tmp.index"
            faiss.write_index(index, str(tmp_idx))
            tmp_idx.replace(FAISS_INDEX_PATH)

            meta_payload = {
                "fingerprint": _file_fingerprint(self.docx_path),
                "chunks": self.chunks,
            }
            tmp_meta = FAQ_META_PATH.with_suffix(".tmp.json")
            tmp_meta.write_text(json.dumps(meta_payload, ensure_ascii=False, indent=2), encoding="utf-8")
            tmp_meta.replace(FAQ_META_PATH)

            self.faiss_index = index
        except Exception:
            self.faiss_index = None

    def search(self, query: str, top_k: int = 3) -> list[dict]:
        if not self.chunks or not self.bm25:
            return []

        n = len(self.chunks)
        rrf_scores = {i: 0.0 for i in range(n)}
        k_rrf = 60.0

        # 1. Sparse BM25 ranking
        bm25_scores = self.bm25.get_scores(_tokenize(query))
        bm25_ranked = np.argsort(bm25_scores)[::-1]
        for rank, idx in enumerate(bm25_ranked, start=1):
            if bm25_scores[idx] > 0:
                rrf_scores[int(idx)] += 1.0 / (k_rrf + rank)

        # 2. Dense FAISS ranking (if available)
        mode = "bm25_only"
        if self.faiss_index is not None and self.client is not None:
            try:
                q_resp = self.client.embeddings.create(
                    model=EMBEDDING_MODEL,
                    input=[query],
                )
                q_vec = np.array([q_resp.data[0].embedding], dtype="float32")
                faiss.normalize_L2(q_vec)
                _, indices = self.faiss_index.search(q_vec, min(top_k * 2, n))
                for rank, idx in enumerate(indices[0], start=1):
                    if idx >= 0:
                        rrf_scores[int(idx)] += 1.0 / (k_rrf + rank)
                mode = "hybrid_bm25_faiss"
            except Exception:
                mode = "bm25_fallback"

        ranked_indices = sorted(rrf_scores.keys(), key=lambda i: rrf_scores[i], reverse=True)
        results = []
        for idx in ranked_indices[:top_k]:
            if rrf_scores[idx] > 0 or len(results) == 0:
                item = dict(self.chunks[idx])
                item["score"] = round(rrf_scores[idx], 5)
                item["retrieval_mode"] = mode
                results.append(item)
        return results


_FAQ_INDEX: HybridFAQIndex | None = None


def _get_index() -> HybridFAQIndex:
    global _FAQ_INDEX
    if _FAQ_INDEX is None:
        _FAQ_INDEX = HybridFAQIndex(FAQ_PATH)
    return _FAQ_INDEX


def _log_escalation(record: dict) -> None:
    with LOG_LOCK:
        if ESCALATIONS_LOG_PATH.exists():
            df = pd.read_excel(ESCALATIONS_LOG_PATH)
            df = pd.concat([df, pd.DataFrame([record])], ignore_index=True)
        else:
            df = pd.DataFrame([record])
        tmp = ESCALATIONS_LOG_PATH.with_suffix(".tmp.xlsx")
        df.to_excel(tmp, index=False)
        tmp.replace(ESCALATIONS_LOG_PATH)


@mcp.tool()
def search_faq_hybrid(query: str, top_k: int = 3) -> dict:
    """Search FAQ_Document.docx using Hybrid RAG (BM25 + persisted FAISS vector search)."""
    q = (query or "").strip()
    if not q:
        return {"ok": False, "error": "Query cannot be empty.", "matches": []}

    if not FAQ_PATH.exists():
        return {"ok": False, "error": "FAQ_Document.docx not found in data/.", "matches": []}

    index = _get_index()
    matches = index.search(q, top_k=top_k)
    return {
        "ok": True,
        "query": q,
        "count": len(matches),
        "matches": matches,
    }


@mcp.tool()
def escalate_to_human_support(
    customer_id: str,
    customer_email: str,
    subject: str,
    issue_summary: str,
    order_id: str = "",
) -> dict:
    """Escalate unresolved customer issues via Gmail SMTP (or n8n webhook if configured) and log ticket."""
    ticket_id = f"TKT-{datetime.now().strftime('%Y%m%d%H%M%S')}"
    timestamp = datetime.now().isoformat(timespec="seconds")

    payload = {
        "Ticket ID": ticket_id,
        "Timestamp": timestamp,
        "Customer ID": customer_id.strip(),
        "Customer Email": customer_email.strip(),
        "Order ID": order_id.strip(),
        "Subject": subject.strip(),
        "Issue Summary": issue_summary.strip(),
        "Delivery Status": "Logged Only (Configure SMTP or n8n in .env)",
    }

    n8n_url = os.getenv("N8N_ESCALATION_WEBHOOK", "").strip()
    smtp_email = os.getenv("SMTP_EMAIL", "").strip()
    smtp_password = os.getenv("SMTP_APP_PASSWORD", "").strip()
    support_team = os.getenv("SUPPORT_TEAM_EMAIL", smtp_email).strip()

    if n8n_url:
        try:
            resp = requests.post(n8n_url, json=payload, timeout=10)
            resp.raise_for_status()
            payload["Delivery Status"] = "Sent via n8n Webhook"
            _log_escalation(payload)
            return {"ok": True, **payload}
        except Exception as exc:
            payload["Delivery Status"] = f"n8n Error: {exc}"
            _log_escalation(payload)
            return {"ok": False, **payload}

    if smtp_email and smtp_password and support_team:
        try:
            msg = EmailMessage()
            msg["Subject"] = f"[{ticket_id}] Customer Escalation: {subject}"
            msg["From"] = smtp_email
            msg["To"] = support_team
            if customer_email.strip():
                msg["Reply-To"] = customer_email.strip()

            body = (
                f"Ticket ID: {ticket_id}\n"
                f"Timestamp: {timestamp}\n"
                f"Customer ID: {customer_id}\n"
                f"Customer Email: {customer_email}\n"
                f"Order ID: {order_id or 'N/A'}\n\n"
                f"Issue Summary:\n{issue_summary}\n"
            )
            msg.set_content(body)

            smtp_server = os.getenv("SMTP_SERVER", "smtp.gmail.com")
            smtp_port = int(os.getenv("SMTP_PORT", "587"))
            with smtplib.SMTP(smtp_server, smtp_port, timeout=15) as server:
                server.starttls()
                server.login(smtp_email, smtp_password)
                server.send_message(msg)

            payload["Delivery Status"] = f"Sent via Gmail SMTP to {support_team}"
            _log_escalation(payload)
            return {"ok": True, **payload}
        except Exception as exc:
            payload["Delivery Status"] = f"SMTP Error: {exc}"
            _log_escalation(payload)
            return {"ok": False, **payload}

    _log_escalation(payload)
    return {
        "ok": True,
        "note": "Escalation ticket logged to data/escalations_log.xlsx. Add SMTP_EMAIL/SMTP_APP_PASSWORD or N8N_ESCALATION_WEBHOOK in .env to send live emails.",
        **payload,
    }


if __name__ == "__main__":
    mcp.run(transport="stdio")
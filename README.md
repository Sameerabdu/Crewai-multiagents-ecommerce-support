# AI Multi-Agent E-Commerce Support System

An end-to-end AI customer support platform built with **CrewAI** (`Process.hierarchical`), **FastAPI**, **Streamlit**, **Model Context Protocol (MCP)** tool servers, **Hybrid RAG** over FAISS, local Excel data stores, and automated human escalation alerts via **n8n** and **Gmail**.

---

## Project Concept

Modern e-commerce support requires handling structured operational lookups (catalog search, cart updates, order status), unstructured policy questions (returns, shipping, warranties, FAQs), and seamless human handoff when issues cannot be resolved automatically.

This project solves that through a **hierarchical multi-agent workflow**:
1. **Input Guardrails & Validation:** Incoming user prompts pass through input security/guardrail checks before reaching the agent orchestrator.
2. **Hierarchical Agent Routing:** A **Crew Manager / Managing Router** coordinates specialized **Order & Cart** and **Customer Support / FAQ** agents rather than relying on a single monolithic prompt.
3. **Tool & Knowledge Grounding:** Agents interact with structured Excel datasets and a document knowledge base (`FAQ_Document.docx`) via MCP tools and Hybrid RAG.
4. **Auditable Escalation Loop:** Unresolved or urgent requests generate a unique ticket (`TKT-...`), persist locally to `escalations_log.xlsx`, and trigger an automated n8n webhook workflow that sends an email alert to `shameerm29@gmail.com`.

---

## System Architecture

```text
+-------------------------------------------------------------------------+
|                    Layer 1: Streamlit Web UI (Split-Pane)               |
|  - Chat Interface (Customer ID, Order ID, prompts, ticket responses)    |
|  - Live Store View (Products, Cart, Orders, Escalations tabs)           |
+------------------------------------+------------------------------------+
                                     | HTTP POST /chat & store reads
                                     v
+-------------------------------------------------------------------------+
|                 Layer 2: FastAPI Backend (Port 8000)                    |
|  - Input Guardrails & Security Filtering                                |
|  - Orchestration Endpoint & Store Data Endpoints                        |
+------------------------------------+------------------------------------+
                                     |
                                     v
+-------------------------------------------------------------------------+
|              Layer 3: CrewAI Orchestrator (Process.hierarchical)        |
|  - Managing Router / Crew Manager Agent                                 |
|  - Order Agent (Catalog, Cart, Order Details)                           |
|  - Support Agent (FAQ Policy Q&A, Issue Resolution, Escalation)         |
+------------------+-----------------------------------+------------------+
                   |                                   |
                   v                                   v
+-----------------------------------+ +-----------------------------------+
|      Order MCP Server             | |      Support MCP Server           |
|  (order_mcp.py)                   | |  (support_mcp.py)                 |
|  - products.xlsx                  | |  - Hybrid RAG (FAISS + keyword)   |
|  - cart.xlsx                      | |    over FAQ_Document.docx         |
|  - order_detail.xlsx              | |  - Escalation ticket creator      |
+-----------------------------------+ +-----------------+-----------------+
                                                       |
                       +-------------------------------+-------------------------------+
                       |                                                               |
                       v                                                               v
      +---------------------------------+                             +---------------------------------+
      | Local Audit Log                 |                             | n8n Webhook Workflow            |
      | data/escalations_log.xlsx       |                             | POST -> Gmail -> Respond to     |
      | (Ticket ID, status, summary)    |                             | Webhook -> shameerm29@gmail.com |
      +---------------------------------+                             +---------------------------------+
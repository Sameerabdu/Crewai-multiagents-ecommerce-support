FROM python:3.13-slim

WORKDIR /app

# System dependencies for building Python/FAISS/document packages
RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copy app/, ui/, data/, mcp_servers/, etc. into /app
COPY . .

ENV PYTHONPATH=/app
ENV PYTHONUNBUFFERED=1
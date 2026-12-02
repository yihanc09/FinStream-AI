FROM python:3.11-slim

ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY finstream/ finstream/
COPY data/sample/transactions.csv data/sample/
COPY .streamlit/ .streamlit/
COPY models/ models/

FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 WEBBENCH_DB=/data/bench.db
WORKDIR /app
COPY requirements.txt .
RUN python -m pip install --no-cache-dir -r requirements.txt && useradd --create-home bench && mkdir /data && chown bench /data
COPY webbench ./webbench
COPY experiments/pep-*.json ./experiments/
COPY experiments/text-fixtures-v1.json ./experiments/
COPY experiments/real-source-gemini*.json ./experiments/
USER bench
EXPOSE 8000
CMD ["python","-m","uvicorn","webbench.api:app","--host","0.0.0.0","--port","8000"]

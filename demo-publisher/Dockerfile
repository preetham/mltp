FROM python:3.12-slim

WORKDIR /app

# Copy scraper modules (imported at runtime via sys.path)
COPY scraper/ ./scraper/

# Copy demo-publisher service
COPY demo-publisher/ ./demo-publisher/

RUN pip install --no-cache-dir -r demo-publisher/requirements.txt

WORKDIR /app/demo-publisher

EXPOSE 8081

CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8081"]

FROM python:3.12-slim

WORKDIR /app

COPY requirements.txt .
RUN pip install --upgrade pip \
 && pip install --no-cache-dir --timeout 120 "aiohttp==3.14.5" \
 && pip install --no-cache-dir --timeout 120 -r requirements.txt

COPY app/ ./app/
COPY inbound/ ./inbound/
COPY script/ ./script/
ENV PYTHONPATH=/app:/app/app

EXPOSE 7860

CMD ["python", "-m", "agent", "--host", "0.0.0.0", "--port", "7860"]

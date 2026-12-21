# Бот «Засеки» использует Python 3.13.
FROM python:3.13-slim

WORKDIR /app

ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY bot ./bot
COPY data/allowed_users.example.json ./data/allowed_users.example.json

EXPOSE 8000

CMD ["python", "-m", "bot.main"]

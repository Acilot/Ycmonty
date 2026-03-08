FROM python:3.11-slim

WORKDIR /app

# Установка системных зависимостей
RUN apt-get update && apt-get install -y --no-install-recommends \
    ca-certificates \
    curl \
    && rm -rf /var/lib/apt/lists/*

# Копирование зависимостей и установка
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# НЕ копировать src - будет смонтирован через volume!
# COPY src/ ./src/

# Создание директорий
RUN mkdir -p /app/keys /app/data /app/logs /app/ollama && \
    chmod 700 /app/keys && \
    chmod 755 /app/data /app/logs

# Переменные окружения
ENV BOT_MODE=daemon
ENV LOG_LEVEL=INFO
ENV OLLAMA_HOST=http://ollama:11434
ENV PYTHONPATH=/app/src

# Запуск по умолчанию
CMD ["sh", "-c", "if [ \"$BOT_MODE\" = \"collector\" ]; then python3 src/collector.py; elif [ \"$BOT_MODE\" = \"report\" ]; then python3 src/analyzer.py --report-only; else python3 src/bot.py; fi"]
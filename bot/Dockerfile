FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY *.py faq.csv ./
COPY data ./data
# BOT_TOKEN, STAFF_CONTACT, ADMIN_IDS, SYNC_HOURS передаются переменными окружения при запуске
CMD ["python", "bot.py"]

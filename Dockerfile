FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    HOST=0.0.0.0 \
    PORT=8899 \
    PUBEVENT_DB_PATH=/data/copakita.db

WORKDIR /app

COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY app.py db.py tournament_engine.py migrate_sqlite_to_mysql.py ./
COPY static ./static
COPY android ./android
COPY ios ./ios

RUN mkdir -p /data && chmod 777 /data

EXPOSE 8899

CMD ["python", "app.py"]

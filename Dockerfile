FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

ENV GEONEX_HOST=0.0.0.0 \
    GEONEX_PORT=8765 \
    GEONEX_ALLOWED_HOSTS=*

EXPOSE 8765

CMD ["python", "-u", "backend/main.py"]

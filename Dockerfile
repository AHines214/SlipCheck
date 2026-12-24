FROM python:3.12-slim

RUN apt-get update \
    && apt-get install -y --no-install-recommends tesseract-ocr tesseract-ocr-eng libheif-examples \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY . .

ENV BIND_HOST=0.0.0.0
ENV PORT=8768
EXPOSE 8768

RUN python3 -c "import players; players.bootstrap()"

CMD ["python3", "app.py"]

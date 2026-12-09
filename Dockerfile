FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    STEAMVAULT_DATA_DIR=/data \
    STEAMVAULT_STEAM_PATH=/steam \
    STEAMVAULT_EXPORT_DIR=/exports

WORKDIR /app

# Install ffmpeg for lossless Steam Game Recording clip -> MP4 conversion
RUN apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app/ ./app/
COPY assets/ ./assets/
COPY run.py ./run.py

RUN mkdir -p /data /steam /exports

EXPOSE 8765

CMD ["python", "run.py", "--host", "0.0.0.0", "--port", "8765", "--no-browser"]

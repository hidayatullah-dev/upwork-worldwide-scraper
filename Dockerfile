# Use official Python image
FROM python:3.10-slim

# Install system dependencies for Playwright and Camoufox
RUN apt-get update && \
    apt-get install -y wget gnupg2 curl unzip libglib2.0-0 libnss3 libfontconfig1 libxss1 libasound2 libatk1.0-0 libatk-bridge2.0-0 libcups2 libdrm2 libxcomposite1 libxdamage1 libxrandr2 libgbm1 libpango-1.0-0 libpangocairo-1.0-0 libxshmfence1 xvfb libgtk-3-0 libgtk-3-dev libgdk-pixbuf-2.0-0 && \
    rm -rf /var/lib/apt/lists/*

# Set workdir
WORKDIR /app

# Copy requirements and install
COPY requirements.txt ./requirements.txt
RUN pip install --no-cache-dir -r requirements.txt
# add this line to pull in the geoip extra
RUN pip install --no-cache-dir "camoufox[geoip]"

# Install Playwright browsers (Chromium, Firefox, WebKit) without system deps
RUN python -m playwright install chromium

# Copy project files
COPY . .
RUN python load_cfox.py

# Set environment variables for headless operation and Camoufox arch
ENV PYTHONUNBUFFERED=1
ENV DISPLAY=:99
ENV TZ=UTC
ENV CAMOUFOX_ARCH=x64
ENV PROCESSOR_ARCHITECTURE=AMD64
ENV ARCH=x64

# Entrypoint
CMD ["python", "main.py"]
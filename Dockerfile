FROM python:3.11-slim

# System deps
RUN apt-get update && apt-get install -y \
    wget gnupg unzip fonts-liberation xvfb \
    libglib2.0-0 libnss3 libxi6 libgbm1 libasound2 \
    libxrender1 libxext6 libxtst6 ca-certificates chromium \
    && rm -rf /var/lib/apt/lists/*

# Chromedriver matching Chromium major
RUN CHROME_MAJOR=$(chromium --version | awk '{print $2}' | cut -d. -f1) \
 && wget -q https://storage.googleapis.com/chrome-for-testing-public/${CHROME_MAJOR}.0.0/linux64/chromedriver-linux64.zip \
 && unzip chromedriver-linux64.zip -d /usr/local/bin/ \
 && mv /usr/local/bin/chromedriver-linux64/chromedriver /usr/local/bin/chromedriver \
 && chmod +x /usr/local/bin/chromedriver \
 && rm -rf chromedriver-linux64.zip /usr/local/bin/chromedriver-linux64

ENV CHROME_BIN=/usr/bin/chromium
ENV PATH="/usr/local/bin:${PATH}"

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app.py .
COPY start.sh .
RUN chmod +x start.sh

CMD ["./start.sh"]

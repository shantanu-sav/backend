FROM python:3.11-slim

# Set working directory
WORKDIR /app

# Set environment variables
ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1
ENV PYTHONPATH=/app:/app/scraper
# Install dependencies for flyctl and scraper
RUN apt-get update && apt-get install -y \
    curl \
    unzip \
    ca-certificates \
    wget \
    gnupg \
    chromium \
    chromium-driver \
    xvfb \
    libnss3 \
    libatk-bridge2.0-0 \
    libdrm2 \
    libxkbcommon0 \
    libxcomposite1 \
    libxdamage1 \
    libxrandr2 \
    libgbm1 \
    libxss1 \
    libasound2 \
    && rm -rf /var/lib/apt/lists/*

# Set Chrome options for headless mode
ENV CHROME_BIN=/usr/bin/chromium
ENV CHROMEDRIVER_PATH=/usr/bin/chromedriver
ENV CHROMIUM_BINARY=/usr/bin/chromium

# Install flyctl
RUN curl -L https://fly.io/install.sh | sh

# Add flyctl to the PATH
ENV PATH="/root/.fly/bin:${PATH}"

# Verify the installation
RUN flyctl version

# Install dependencies
COPY server/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Install scraper module dependencies
COPY scraper/requirements.txt ./scraper_requirements.txt
RUN pip install --no-cache-dir -r scraper_requirements.txt

# Copy application code
COPY server/app/ ./app
COPY server/deployment/ ./deployment
COPY scraper/ ./scraper
COPY batch_crawler_simple.py ./batch_crawler_simple.py

# Create logs directory
RUN mkdir -p /app/logs

# Create crawl results directory
RUN mkdir -p /app/crawl_results

# Make batch_crawler_simple.py executable
RUN chmod +x /app/batch_crawler_simple.py

# Expose port
EXPOSE 8000

# Run the application
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--reload"]
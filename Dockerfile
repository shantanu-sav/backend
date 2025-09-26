FROM python:3.11-slim

# Set working directory
WORKDIR /app

# Set environment variables
ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1
ENV PYTHONPATH=/app:/app/scraper

# Install system dependencies for scraper and Git
RUN apt-get update && apt-get install -y \
    curl \
    ca-certificates \
    chromium \
    chromium-driver \
    git \
    build-essential \
    && rm -rf /var/lib/apt/lists/* \
    && apt-get clean

# Set Chrome options for headless mode
ENV CHROME_BIN=/usr/bin/chromium
ENV CHROMEDRIVER_PATH=/usr/bin/chromedriver

# Configure Git for GitPython
RUN git config --global user.name "vibesav" && \
    git config --global user.email "vibe@sav.com" && \
    git config --global init.defaultBranch main

# Intall Fly CLI
RUN curl -L https://fly.io/install.sh | sh

# Add flyctl to the PATH
ENV PATH="/root/.fly/bin:${PATH}"

# Verify the installation
RUN flyctl version

# Copy and install Python dependencies
COPY server/requirements.txt ./requirements.txt

RUN pip install --no-cache-dir -r requirements.txt \
    && pip cache purge

# Copy application code
COPY server/app/ ./app
COPY deployment/ ./deployment
COPY scraper/ ./scraper 
# Copy Alembic configuration and migrations
COPY server/alembic.ini ./alembic.ini
COPY server/alembic/ ./alembic

# Create necessary directories
RUN mkdir -p /app/logs /app/crawl_results

# Expose port
EXPOSE 8000

# Create startup script
RUN echo '#!/bin/bash\n\
set -e\n\
echo "Checking for new migrations..."\n\
alembic check || echo "Migration check complete"\n\
echo "Running migrations..."\n\
alembic upgrade head\n\
echo "Starting application..."\n\
exec uvicorn app.main:app --host 0.0.0.0 --port 8000 --workers 4' > /app/start.sh

RUN chmod +x /app/start.sh

# Run the startup script
CMD ["/app/start.sh"]
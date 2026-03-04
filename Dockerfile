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
    supervisor \
    && rm -rf /var/lib/apt/lists/* \
    && apt-get clean

# Set Chrome options for headless mode
ENV CHROME_BIN=/usr/bin/chromium
ENV CHROMEDRIVER_PATH=/usr/bin/chromedriver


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

# Copy supervisor configuration
COPY supervisor/supervisord.conf /etc/supervisor/conf.d/supervisord.conf

# Create necessary directories
RUN mkdir -p /app/logs /app/crawl_results

# Set proper permissions for logs directory
RUN chmod 777 /app/logs

# Expose ports
EXPOSE 8000 9001 5555

# Create startup script that runs migrations.
RUN echo '#!/bin/bash\n\
set -e\n\
echo "Running database migrations..."\n\
alembic upgrade head\n\
echo "Starting Supervisor..."\n\
exec /usr/bin/supervisord -c /etc/supervisor/conf.d/supervisord.conf' > /app/start.sh

RUN chmod +x /app/start.sh

# Run startup script
CMD ["/app/start.sh"]
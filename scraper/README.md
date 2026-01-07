# 🕷️ Vibe Coder Web Scraper

A comprehensive, production-ready web scraping system with support for single pages, multi-page crawling, social media platforms, and intelligent batch processing.

## 🌟 Features

### Core Capabilities
- **🔗 Single Page Scraping**: HTTP-based scraping with aiohttp
- **🌐 Multi-Page Crawling**: Follow links with depth control and pagination
- **📱 Social Media Support**: Twitter/X, Instagram, LinkedIn profiles
- **🚀 Batch Processing**: Parallel crawling of multiple URLs
- **📁 Domain Organization**: Results organized by domain names
- **📝 Structured Logging**: File and console logging with timestamps
- **🖼️ Image Extraction**: Download and metadata extraction
- **🛡️ Rate Limiting**: Respectful crawling with delays and concurrency control

### Advanced Features
- **📊 Consolidated Output**: Single markdown file with all page content
- **🏗️ HTML Structure Preservation**: Maintain website layout in markdown
- **🔄 Intelligent URL Routing**: Automatic detection of website vs social media
- **⚡ Async Processing**: Non-blocking concurrent operations
- **🎯 URL Filtering**: Custom business logic for URL selection
- **📈 Comprehensive Reporting**: Detailed batch summaries and metrics

## 🚀 Quick Start

### 1. System Dependencies

#### Install Chromium and ChromeDriver
```bash
# Ubuntu/Debian
sudo apt update
sudo apt install -y chromium-browser chromium-chromedriver wget curl unzip

# Verify installation
chromium-browser --version
chromedriver --version
```

#### For Other Systems
```bash
# macOS with Homebrew
brew install chromium chromedriver

# Windows (download from Chrome website)
# https://chromedriver.chromium.org/
```

### 2. Python Dependencies
```bash
# Navigate to project directory
cd /path/to/vibe_coder_backend

# Install all dependencies
pip install -r scraper/requirements.txt

# Or install individually
pip install aiohttp beautifulsoup4 selenium lxml requests webdriver-manager pytest pytest-asyncio
```

### 3. Verify Setup
```bash
# Test basic imports
python -c "from scraper import ScraperService, CrawlerService, BatchCrawlerService; print('✅ Scraper modules ready!')"

# Test ChromeDriver
python -c "from selenium import webdriver; from selenium.webdriver.chrome.options import Options; opts = Options(); opts.add_argument('--headless'); driver = webdriver.Chrome(options=opts); driver.quit(); print('✅ ChromeDriver working!')"
```

## 📖 Usage Examples

### Single Page Scraping
```python
import asyncio
from scraper import ScraperService, ScraperOptions

async def scrape_single_page():
    # Basic usage
    scraper = ScraperService()
    result = await scraper.scrape_url("https://example.com")
    print(f"Title: {result.title}")
    print(f"Content: {result.text[:200]}...")
    await scraper.close()

# Run the example
asyncio.run(scrape_single_page())
```

### Multi-Page Website Crawling
```python
import asyncio
from scraper import CrawlerService, CrawlerOptions, ScraperOptions

async def crawl_website():
    # Configure crawler options
    crawler_options = CrawlerOptions(
        max_pages=10,                    # Crawl up to 10 pages
        max_depth=2,                     # Go 2 levels deep from start URL
        delay_between_requests=1.0,      # 1 second delay between requests
        follow_pagination=True           # Follow "Next" page links
    )
    
    # Configure scraper options
    scraper_options = ScraperOptions(
        timeout=30,
        extract_images=True,
        max_images=5
    )
    
    # Create crawler service
    crawler = CrawlerService(scraper_options, crawler_options)
    
    # Crawl website
    result = await crawler.crawl_website("https://example.com")
    
    print(f"✅ Crawled {result.total_pages} pages in {result.total_time:.2f}s")
    for page in result.pages:
        print(f"  📄 {page.title} - {page.url}")
    
    await crawler.close()

asyncio.run(crawl_website())
```

### Batch Processing (Multiple URLs)
```python
import asyncio
from scraper import BatchCrawlerService, BatchCrawlerOptions, ScraperOptions

async def batch_crawl():
    # Configure batch options
    batch_options = BatchCrawlerOptions(
        max_concurrent=3,                # Process 3 URLs simultaneously
        delay_between_batches=1.0,       # 1 second delay between starts
        timeout_per_url=180.0,           # 3 minutes per URL
        
        # Website crawling settings
        website_max_pages=5,             # Max 5 pages per website
        website_max_depth=1,             # Only direct links
        website_delay=2.0,               # 2 seconds between requests
        
        # Social media settings
        social_max_posts=10,             # Max 10 posts per social page
        
        # Storage settings
        download_images=True,            # Download images
        storage_base_dir="batch_results",
        
        # Organization
        skip_duplicates=True,            # Skip duplicate URLs
    )
    
    # Configure scraper options
    scraper_options = ScraperOptions(
        timeout=30,
        max_retries=2,
        extract_images=True,
        max_images=5
    )
    
    # Create batch crawler (automatic logging setup)
    batch_crawler = BatchCrawlerService(
        scraper_options=scraper_options,
        batch_options=batch_options
    )
    
    # URLs to crawl (mix of websites and social media)
    urls = [
        "https://example.com",
        "https://news.ycombinator.com",
        "https://x.com/elonmusk",
        "https://www.linkedin.com/in/someprofile",
    ]
    
    # Run batch crawl
    result = await batch_crawler.crawl_batch(urls=urls)
    
    print(f"✅ Batch completed: {result.successful_urls}/{result.total_urls} successful")
    print(f"📁 Results stored in: batch_results/")
    print(f"📊 Check batch summary for detailed results")

asyncio.run(batch_crawl())
```

### Social Media Scraping
```python
import asyncio
from scraper.social_scrapers import TwitterScraper, InstagramScraper

async def scrape_social_media():
    # Twitter profile
    twitter_scraper = TwitterScraper()
    twitter_result = twitter_scraper.scrape_twitter_profile("https://x.com/elonmusk")
    print(f"Twitter: {twitter_result.title}")
    print(f"Bio: {twitter_result.social_data.bio}")
    
    # Instagram profile
    instagram_scraper = InstagramScraper()
    instagram_result = instagram_scraper.scrape_instagram_profile("https://instagram.com/example")
    print(f"Instagram: {instagram_result.title}")

# Note: Social media scraping works best with Selenium/ChromeDriver
```

## 🏗️ Project Structure

```
scraper/
├── README.md                    # This file
├── requirements.txt             # Python dependencies
├── __init__.py                 # Package initialization
├── models.py                   # Data models and configurations
├── base_scraper.py             # Base scraper with HTTP and Selenium
├── scraper_service.py          # Single page scraping service
├── crawler_service.py          # Multi-page crawling service
├── batch_crawler.py            # Batch processing service
├── social_scrapers.py          # Social media specific scrapers
├── storage_service.py          # File storage and organization
└── examples/
    ├── basic_scraper_example.py       # Single page examples
    ├── crawler_example.py             # Multi-page crawling examples
    └── batch_crawler_example.py       # Batch processing examples
```

## 📁 Output Structure

### Domain-Based Organization
Results are organized by domain name for easy management:

```
batch_results/
├── logs/                                    # Log files
│   ├── batch_crawler_20250825_150030.log  # Timestamped logs
│   └── ...
├── domain_organized_batch_summary/         # Batch summaries
│   └── batch_summary.md                   # Overall results
├── example.com_20250825_143050/            # Domain-based folders
│   ├── README.md                          # Project metadata
│   ├── consolidated.md                    # All content in one file
│   ├── json/                             # Raw JSON data
│   ├── markdown/                         # Individual page markdown
│   ├── images/                           # Downloaded images
│   ├── metadata/                         # Crawl metadata
│   └── assets/                           # Other assets
├── x.com_20250825_150030/                  # Social media results
└── news.ycombinator.com_20250825_143050/  # News site results
```

## ⚙️ Configuration Options

### ScraperOptions
```python
from scraper import ScraperOptions

options = ScraperOptions(
    timeout=30,                    # Request timeout in seconds
    max_retries=3,                # Maximum retry attempts
    wait_time=2,                  # Wait time between requests
    extract_images=True,          # Extract image metadata
    max_images=10,                # Maximum images to process
    user_agent="Custom Bot",      # Custom user agent
    use_proxy=False,              # Enable proxy usage
    proxy_url=None                # Proxy URL if enabled
)
```

### CrawlerOptions
```python
from scraper import CrawlerOptions

options = CrawlerOptions(
    max_pages=50,                 # Maximum pages to crawl
    max_depth=3,                  # Maximum link depth
    delay_between_requests=2.0,   # Delay between requests
    follow_pagination=True,       # Follow pagination links
    respect_robots_txt=True,      # Respect robots.txt
    allowed_domains=[],           # Restrict to specific domains
    blocked_patterns=[],          # Block URL patterns
    follow_sitemap=False          # Use sitemap.xml for crawling
)
```

### BatchCrawlerOptions
```python
from scraper import BatchCrawlerOptions

options = BatchCrawlerOptions(
    max_concurrent=5,             # Concurrent URL processing
    delay_between_batches=1.0,    # Delay between batch starts
    timeout_per_url=300.0,        # Timeout per individual URL
    
    # Website crawling
    website_max_pages=10,         # Max pages per website
    website_max_depth=2,          # Max depth per website
    website_delay=2.0,            # Delay for website requests
    
    # Social media
    social_max_posts=20,          # Max posts per social page
    
    # Storage
    download_images=True,         # Download images
    storage_base_dir="results",   # Base storage directory
    
    # Filtering
    skip_duplicates=True,         # Skip duplicate URLs
    allowed_domains=[],           # Allow specific domains
    blocked_domains=[]            # Block specific domains
)
```

## 🧪 Testing

### Run All Tests
```bash
# Run comprehensive test suite
python scraper/examples/batch_crawler_example.py

# Run individual examples
python scraper/examples/basic_scraper_example.py
python scraper/examples/crawler_example.py
```

### Test ChromeDriver Setup
```bash
# Test basic ChromeDriver functionality
python -c "
from selenium import webdriver
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.chrome.service import Service

options = Options()
options.add_argument('--headless')
options.add_argument('--no-sandbox')
options.binary_location = '/usr/bin/chromium-browser'

service = Service('/usr/bin/chromedriver')
driver = webdriver.Chrome(service=service, options=options)
driver.get('https://httpbin.org/html')
print(f'✅ Page title: {driver.title}')
driver.quit()
"
```

## 🛠️ Troubleshooting

### ChromeDriver Issues

**Problem**: `Status code was: 127` (command not found)
```bash
# Solution: Install Chromium and ChromeDriver
sudo apt install -y chromium-browser chromium-chromedriver

# Verify installation
which chromium-browser  # Should output: /usr/bin/chromium-browser
which chromedriver      # Should output: /usr/bin/chromedriver
```

**Problem**: ChromeDriver version mismatch
```bash
# Check versions
chromium-browser --version
chromedriver --version

# Reinstall compatible versions
sudo apt remove chromium-chromedriver
sudo apt install chromium-chromedriver
```

### Import Errors
```bash
# Install missing dependencies
pip install -r scraper/requirements.txt

# Verify Python path
python -c "import sys; print('\n'.join(sys.path))"
```

### Network Issues
```python
# Increase timeouts
options = ScraperOptions(timeout=60, max_retries=5)

# Add delays
crawler_options = CrawlerOptions(delay_between_requests=3.0)
```

### Memory Issues with Large Crawls
```python
# Limit concurrent processing
batch_options = BatchCrawlerOptions(max_concurrent=1)

# Limit pages per site
crawler_options = CrawlerOptions(max_pages=5, max_depth=1)
```

## 📊 Performance Tips

### Optimize for Speed
```python
# Increase concurrency (if server can handle it)
batch_options = BatchCrawlerOptions(max_concurrent=10)

# Reduce delays (use responsibly)
crawler_options = CrawlerOptions(delay_between_requests=0.5)

# Disable image downloading for faster processing
scraper_options = ScraperOptions(extract_images=False)
```

### Optimize for Politeness
```python
# Reduce concurrency
batch_options = BatchCrawlerOptions(max_concurrent=1)

# Increase delays
crawler_options = CrawlerOptions(delay_between_requests=3.0)

# Respect robots.txt
crawler_options = CrawlerOptions(respect_robots_txt=True)
```

## 🔧 System Requirements

### Minimum Requirements
- **Python**: 3.8+
- **RAM**: 512MB
- **Storage**: 100MB for dependencies
- **Network**: Internet connection

### Recommended Requirements
- **Python**: 3.9+
- **RAM**: 2GB+ (for large batch processing)
- **Storage**: 1GB+ (for results and images)
- **CPU**: Multi-core (for concurrent processing)

### Browser Requirements
- **Chromium/Chrome**: Latest stable version
- **ChromeDriver**: Compatible with installed Chrome version

## 📝 Logging

The system provides comprehensive logging:

### Log Levels
- **INFO**: General operation status
- **WARNING**: Non-critical issues
- **ERROR**: Failures and exceptions
- **DEBUG**: Detailed debugging information

### Log Outputs
- **Console**: Real-time progress updates
- **File**: Detailed logs saved to `batch_results/logs/`
- **Batch Summary**: High-level results in markdown format

### Custom Logging
```python
import logging

# Create custom logger
logger = logging.getLogger("my_scraper")
logger.setLevel(logging.DEBUG)

# Use with batch crawler
batch_crawler = BatchCrawlerService(logger=logger)
```

## 🤝 Contributing

1. **Test your changes** with the provided examples
2. **Update documentation** for new features
3. **Follow Python best practices** (PEP 8)
4. **Add comprehensive error handling**
5. **Include logging for debugging**

## 📄 License

This project is part of the Vibe Coder system. See the main project LICENSE file for details.

---

**Need help?** Check the examples in the `examples/` directory or review the test output for troubleshooting guidance.

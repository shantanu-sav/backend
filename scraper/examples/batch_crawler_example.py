#!/usr/bin/env python3
"""
Example usage of the Batch Crawler Service.
Demonstrates parallel crawling of multiple URLs with domain-based folder organization.
Results are organized by domain name for easy access and management.
"""

import asyncio
import sys
import os
import logging

# Add parent directory to path for imports
sys.path.append(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from scraper.batch_crawler import BatchCrawlerService, BatchCrawlerOptions
from scraper.models import ScraperOptions

async def example_batch_crawl():
    """Example of batch crawling multiple URLs"""
    
    # Setup example logger (optional - BatchCrawler will create its own if not provided)
    logging.basicConfig(
        level=logging.INFO,
        format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
    )
    logger = logging.getLogger("batch_crawler_example")
    
    logger.info("🚀 BATCH CRAWLER EXAMPLE - DOMAIN ORGANIZATION")
    logger.info("=" * 60)
    logger.info("📁 Results will be organized by domain name")
    logger.info("🌐 Each domain gets its own timestamped folder")
    logger.info("")
    
    # Configure batch crawler options
    batch_options = BatchCrawlerOptions(
        max_concurrent=3,              # Crawl 3 URLs simultaneously
        delay_between_batches=1.0,     # 1 second delay between starts
        timeout_per_url=180.0,         # 3 minutes per URL
        
        # Website crawling settings
        website_max_pages=5,           # Max 5 pages per website
        website_max_depth=1,           # Only direct links
        website_delay=2.0,             # 2 seconds between requests
        
        # Social media settings
        social_max_posts=10,           # Max 10 posts per social page
        
        # Storage settings
        download_images=True,          # Download images
        storage_base_dir="batch_results",
        
        # Filtering
        skip_duplicates=True,          # Skip duplicate URLs
        blocked_domains=["spam.com"],  # Block specific domains
        allowed_domains=[]             # Empty = allow all (except blocked)
    )
    
    # Configure scraper options
    scraper_options = ScraperOptions(
        timeout=30,
        max_retries=2,
        extract_images=True,
        max_images=5
    )
    
    # Initialize batch crawler (will setup its own logging)
    batch_crawler = BatchCrawlerService(
        scraper_options=scraper_options,
        batch_options=batch_options
        # Note: not passing logger, so it will create its own file + console logger
    )
    
    # Example URLs (mix of websites and social media)
    urls = [
          "https://x.com/elonmusk"
        # "https://www.weathermarktavern.com/",
        # "https://httpbin.org/html",
        # Add more URLs as needed
        # "https://x.com/elonmusk",  # Social media example
        # "https://www.linkedin.com/in/shahidashraf",
    ]
    
    logger.info("📋 URLs to crawl:")
    for i, url in enumerate(urls, 1):
        logger.info(f"   {i}. {url}")
    
    try:
        # Run batch crawl
        result = await batch_crawler.crawl_batch(
            urls=urls,
            project_prefix="example_batch",
            url_filter=None  # No custom filtering
        )
        
        logger.info("✅ BATCH CRAWL RESULTS:")
        logger.info(f"⏱️ Total time: {result.total_time:.2f} seconds")
        logger.info(f"📊 Success rate: {(result.successful_urls/result.total_urls*100):.1f}%")
        logger.info(f"✅ Successful: {result.successful_urls}")
        logger.info(f"❌ Failed: {len(result.failed_urls)}")
        
        if result.failed_urls:
            logger.warning("❌ Failed URLs:")
            for url in result.failed_urls:
                logger.warning(f"   - {url}")
        
        logger.info("📁 Results stored in: batch_results/")
        logger.info("📋 Check batch summary for detailed results")
        
        return result
        
    except Exception as e:
        logger.error(f"❌ Batch crawl failed: {e}")
        return None

async def example_filtered_batch():
    """Example with URL filtering"""
    
    print("\n🔍 FILTERED BATCH CRAWL EXAMPLE")
    print("=" * 50)
    
    # Custom URL filter function
    def my_url_filter(url: str) -> bool:
        """Only crawl URLs that contain certain keywords"""
        keywords = ["example", "weather", "httpbin"]
        return any(keyword in url.lower() for keyword in keywords)
    
    batch_options = BatchCrawlerOptions(
        max_concurrent=2,
        website_max_pages=3,
        storage_base_dir="filtered_batch_results"
    )
    
    batch_crawler = BatchCrawlerService(batch_options=batch_options)
    
    # URLs with some that will be filtered out
    urls = [
        "https://example.com",
        "https://www.weathermarktavern.com/",
        "https://httpbin.org/html",
        "https://should-be-filtered.com",  # Will be filtered out
        "https://also-filtered.com"       # Will be filtered out
    ]
    
    print(f"📋 URLs before filtering:")
    for i, url in enumerate(urls, 1):
        print(f"   {i}. {url}")
    
    try:
        result = await batch_crawler.crawl_batch(
            urls=urls,
            project_prefix="filtered_batch",
            url_filter=my_url_filter
        )
        
        print(f"\n✅ FILTERED BATCH RESULTS:")
        print(f"📊 URLs processed: {result.total_urls}")
        print(f"✅ Successful: {result.successful_urls}")
        
        return result
        
    except Exception as e:
        print(f"❌ Filtered batch crawl failed: {e}")
        return None

async def main():
    """Main example function"""
    
    # Setup main logger
    logging.basicConfig(
        level=logging.INFO,
        format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
    )
    logger = logging.getLogger("main")
    
    logger.info("🕷️ VIBE CODER - BATCH CRAWLER EXAMPLES")
    logger.info("=" * 60)
    
    # Run basic batch crawl
    result1 = await example_batch_crawl()
    
    # Run filtered batch crawl
    result2 = await example_filtered_batch()
    
    logger.info("=" * 60)
    logger.info("🎉 BATCH CRAWLER EXAMPLES COMPLETED!")
    logger.info("=" * 60)
    
    if result1:
        logger.info(f"✅ Basic batch: {result1.successful_urls}/{result1.total_urls} successful")
    
    if result2:
        logger.info(f"✅ Filtered batch: {result2.successful_urls}/{result2.total_urls} successful")
    
    logger.info("💡 FEATURES DEMONSTRATED:")
    logger.info("   🔄 Parallel processing of multiple URLs")
    logger.info("   🏗️ Intelligent routing (websites vs social media)")
    logger.info("   📁 Domain-based folder organization")
    logger.info("   📋 Structured markdown output for all results")
    logger.info("   🖼️ Image downloading with metadata")
    logger.info("   🔍 URL filtering and domain restrictions")
    logger.info("   📊 Comprehensive batch reporting")
    logger.info("   ⚡ Concurrent processing with rate limiting")
    logger.info("   📝 Structured logging to file and console")

if __name__ == "__main__":
    asyncio.run(main())

import asyncio
from scraper import ScraperService, ScraperOptions

async def example_basic_scraping():
    """Example: Basic website scraping"""
    scraper = ScraperService()
    
    try:
        result = await scraper.scrape_url("https://www.python.org")
        print(f"Title: {result.title}")
        print(f"Description: {result.description}")
        print(f"Images: {len(result.images)}")
    finally:
        await scraper.close()

async def example_social_media_scraping():
    """Example: Social media scraping"""
    options = ScraperOptions(wait_time=3.0)
    scraper = ScraperService(options)
    
    try:
        # Twitter example
        result = await scraper.scrape_url("https://twitter.com/python")
        if result.social_data:
            print(f"Platform: {result.social_data.platform}")
            print(f"Username: {result.social_data.username}")
            print(f"Bio: {result.social_data.bio}")
    finally:
        await scraper.close()

async def example_custom_options():
    """Example: Using custom scraper options"""
    options = ScraperOptions(
        timeout=15,
        max_retries=2,
        extract_images=False,
        user_agent="Custom Bot 1.0"
    )
    
    scraper = ScraperService(options)
    
    try:
        result = await scraper.scrape_url("https://example.com")
        print(f"Scraped with custom options: {result.title}")
    finally:
        await scraper.close()

if __name__ == "__main__":
    # Run examples
    asyncio.run(example_basic_scraping())
    asyncio.run(example_social_media_scraping())
    asyncio.run(example_custom_options())

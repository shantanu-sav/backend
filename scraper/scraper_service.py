import asyncio
from urllib.parse import urlparse
from typing import Optional
import logging

from .base_scraper import BaseScraper
from .social_scrapers import TwitterScraper, InstagramScraper
from .models import ScrapedContent, ScraperOptions

class ScraperService:
    def __init__(self, options: Optional[ScraperOptions] = None):
        self.options = options or ScraperOptions()
        self.logger = logging.getLogger(__name__)
        
        self.social_scrapers = {
            'twitter.com': TwitterScraper(self.options),
            'x.com': TwitterScraper(self.options),
            'instagram.com': InstagramScraper(self.options),
        }
        
        self.base_scraper = BaseScraper(self.options)

    async def scrape_url(self, url: str) -> ScrapedContent:
        """Main method to scrape any URL"""
        try:
            domain = self._get_domain(url)
            
            if domain in self.social_scrapers:
                return await self._scrape_social_media(url, domain)
            else:
                return await self._scrape_regular_website(url)
                
        except Exception as e:
            self.logger.error(f"Error scraping {url}: {e}")
            raise

    def _get_domain(self, url: str) -> str:
        """Extract domain from URL"""
        parsed = urlparse(url)
        domain = parsed.netloc.lower()
        if domain.startswith('www.'):
            domain = domain[4:]
        return domain

    async def _scrape_social_media(self, url: str, domain: str) -> ScrapedContent:
        """Scrape social media platforms"""
        scraper = self.social_scrapers[domain]
        
        if domain in ['twitter.com', 'x.com']:
            return scraper.scrape_twitter_profile(url)
        elif domain == 'instagram.com':
            return scraper.scrape_instagram_profile(url)
        
        return await self._scrape_regular_website(url)

    async def _scrape_regular_website(self, url: str) -> ScrapedContent:
        """Scrape regular websites"""
        try:
            html = await self.base_scraper.scrape_with_requests(url)
        except Exception:
            self.logger.info(f"Falling back to Selenium for {url}")
            html = self.base_scraper.scrape_with_selenium(url)
        
        return self.base_scraper.extract_basic_content(html, url)

    async def close(self):
        """Clean up all resources"""
        await self.base_scraper.close()
        for scraper in self.social_scrapers.values():
            await scraper.close()

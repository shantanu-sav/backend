"""
Advanced crawler service for multi-page and multi-level website scraping.
Extends the basic scraper to handle entire websites, pagination, and link following.
"""

import asyncio
import re
from urllib.parse import urljoin, urlparse, parse_qs
from typing import List, Dict, Set, Optional, Callable, Any
from dataclasses import dataclass, field
import logging
from collections import deque
import time

from .scraper_service import ScraperService
from .models import ScrapedContent, ScraperOptions

@dataclass
class CrawlerOptions:
    """Configuration options for the crawler"""
    max_pages: int = 50  # Maximum number of pages to crawl
    max_depth: int = 3   # Maximum depth to crawl (0 = single page, 1 = direct links, etc.)
    delay_between_requests: float = 1.0  # Delay between requests (be respectful)
    follow_external_links: bool = False  # Whether to follow links to other domains
    allowed_domains: List[str] = field(default_factory=list)  # Specific domains to allow
    blocked_patterns: List[str] = field(default_factory=list)  # URL patterns to block
    content_filters: List[str] = field(default_factory=list)  # Content type filters
    respect_robots_txt: bool = True  # Whether to respect robots.txt
    user_agent: str = "VibeCoder-Crawler/1.0"
    
    # Pagination detection patterns
    pagination_selectors: List[str] = field(default_factory=lambda: [
        'a[rel="next"]',
        '.pagination a',
        '.next-page',
        'a:contains("Next")',
        'a:contains(">")',
        '.pager a',
    ])
    
    # Link filtering patterns
    link_patterns: List[str] = field(default_factory=lambda: [
        r'/page/\d+',
        r'/\d+/',
        r'/category/',
        r'/tag/',
        r'/blog/',
        r'/news/',
        r'/articles/',
    ])

@dataclass
class CrawlResult:
    """Result of a crawling operation"""
    pages: List[ScrapedContent] = field(default_factory=list)
    failed_urls: List[str] = field(default_factory=list)
    total_pages: int = 0
    total_time: float = 0.0
    start_url: str = ""
    crawl_depth: int = 0

class CrawlerService:
    """Advanced crawler service for multi-page and multi-level scraping"""
    
    def __init__(self, scraper_options: Optional[ScraperOptions] = None, 
                 crawler_options: Optional[CrawlerOptions] = None):
        self.scraper = ScraperService(scraper_options)
        self.crawler_options = crawler_options or CrawlerOptions()
        self.logger = logging.getLogger(__name__)
        
        # Tracking
        self.visited_urls: Set[str] = set()
        self.failed_urls: Set[str] = set()
        self.url_queue: deque = deque()
        
    async def crawl_website(self, start_url: str, 
                          url_filter: Optional[Callable[[str], bool]] = None) -> CrawlResult:
        """
        Crawl an entire website starting from a URL.
        
        Args:
            start_url: The starting URL
            url_filter: Optional function to filter URLs (return True to include)
        """
        self.logger.info(f"Starting website crawl from: {start_url}")
        start_time = time.time()
        
        # Initialize
        self.visited_urls.clear()
        self.failed_urls.clear()
        self.url_queue.clear()
        
        # Add start URL to queue with depth 0
        self.url_queue.append((start_url, 0))
        
        crawled_pages = []
        
        try:
            while self.url_queue and len(crawled_pages) < self.crawler_options.max_pages:
                current_url, depth = self.url_queue.popleft()
                
                # Skip if already visited or depth exceeded
                if current_url in self.visited_urls or depth > self.crawler_options.max_depth:
                    continue
                
                # Apply URL filter if provided
                if url_filter and not url_filter(current_url):
                    continue
                
                self.logger.info(f"Crawling [{depth}]: {current_url}")
                
                try:
                    # Scrape the page
                    page_content = await self.scraper.scrape_url(current_url)
                    crawled_pages.append(page_content)
                    self.visited_urls.add(current_url)
                    
                    # Extract and queue new URLs if we haven't reached max depth
                    if depth < self.crawler_options.max_depth:
                        new_urls = await self._extract_links(page_content, current_url)
                        for new_url in new_urls:
                            if new_url not in self.visited_urls:
                                self.url_queue.append((new_url, depth + 1))
                    
                    # Be respectful - delay between requests
                    await asyncio.sleep(self.crawler_options.delay_between_requests)
                    
                except Exception as e:
                    self.logger.error(f"Failed to crawl {current_url}: {e}")
                    self.failed_urls.add(current_url)
                    continue
        
        finally:
            await self.scraper.close()
        
        end_time = time.time()
        
        result = CrawlResult(
            pages=crawled_pages,
            failed_urls=list(self.failed_urls),
            total_pages=len(crawled_pages),
            total_time=end_time - start_time,
            start_url=start_url,
            crawl_depth=self.crawler_options.max_depth
        )
        
        self.logger.info(f"Crawl completed: {result.total_pages} pages in {result.total_time:.2f}s")
        return result
    
    async def crawl_with_pagination(self, start_url: str) -> CrawlResult:
        """
        Crawl a website following pagination links.
        
        Args:
            start_url: The starting URL (typically page 1)
        """
        self.logger.info(f"Starting pagination crawl from: {start_url}")
        start_time = time.time()
        
        crawled_pages = []
        current_url = start_url
        page_num = 1
        
        try:
            while current_url and len(crawled_pages) < self.crawler_options.max_pages:
                if current_url in self.visited_urls:
                    break
                
                self.logger.info(f"Crawling page {page_num}: {current_url}")
                
                try:
                    # Scrape current page
                    page_content = await self.scraper.scrape_url(current_url)
                    crawled_pages.append(page_content)
                    self.visited_urls.add(current_url)
                    
                    # Find next page URL
                    next_url = await self._find_next_page_url(page_content, current_url)
                    
                    if next_url and next_url != current_url:
                        current_url = next_url
                        page_num += 1
                        await asyncio.sleep(self.crawler_options.delay_between_requests)
                    else:
                        break
                        
                except Exception as e:
                    self.logger.error(f"Failed to crawl page {page_num}: {e}")
                    break
        
        finally:
            await self.scraper.close()
        
        end_time = time.time()
        
        result = CrawlResult(
            pages=crawled_pages,
            failed_urls=list(self.failed_urls),
            total_pages=len(crawled_pages),
            total_time=end_time - start_time,
            start_url=start_url,
            crawl_depth=1  # Pagination is essentially depth 1
        )
        
        self.logger.info(f"Pagination crawl completed: {result.total_pages} pages in {result.total_time:.2f}s")
        return result
    
    async def crawl_sitemap(self, sitemap_url: str) -> CrawlResult:
        """
        Crawl a website using its sitemap.xml.
        
        Args:
            sitemap_url: URL to the sitemap.xml file
        """
        self.logger.info(f"Starting sitemap crawl: {sitemap_url}")
        start_time = time.time()
        
        try:
            # First, scrape the sitemap
            sitemap_content = await self.scraper.scrape_url(sitemap_url)
            
            # Extract URLs from sitemap
            urls = self._extract_sitemap_urls(sitemap_content.content)
            
            # Limit URLs if necessary
            if len(urls) > self.crawler_options.max_pages:
                urls = urls[:self.crawler_options.max_pages]
            
            crawled_pages = []
            
            for i, url in enumerate(urls, 1):
                if url in self.visited_urls:
                    continue
                    
                self.logger.info(f"Crawling from sitemap [{i}/{len(urls)}]: {url}")
                
                try:
                    page_content = await self.scraper.scrape_url(url)
                    crawled_pages.append(page_content)
                    self.visited_urls.add(url)
                    
                    await asyncio.sleep(self.crawler_options.delay_between_requests)
                    
                except Exception as e:
                    self.logger.error(f"Failed to crawl {url}: {e}")
                    self.failed_urls.add(url)
        
        finally:
            await self.scraper.close()
        
        end_time = time.time()
        
        result = CrawlResult(
            pages=crawled_pages,
            failed_urls=list(self.failed_urls),
            total_pages=len(crawled_pages),
            total_time=end_time - start_time,
            start_url=sitemap_url,
            crawl_depth=0  # Sitemap is direct URLs
        )
        
        self.logger.info(f"Sitemap crawl completed: {result.total_pages} pages in {result.total_time:.2f}s")
        return result
    
    # Helper methods
    
    async def _extract_links(self, page_content: ScrapedContent, base_url: str) -> List[str]:
        """Extract links from a scraped page"""
        # This would need the raw HTML to extract links
        # For now, we'll use a simple approach
        
        try:
            # Re-scrape to get raw HTML for link extraction
            html = await self.scraper.base_scraper.scrape_with_requests(page_content.url)
            
            from bs4 import BeautifulSoup
            soup = BeautifulSoup(html, 'html.parser')
            
            links = []
            base_domain = self._get_domain(base_url)
            
            for link in soup.find_all('a', href=True):
                href = link['href']
                absolute_url = urljoin(base_url, href)
                
                # Filter links
                if self._should_include_url(absolute_url, base_domain):
                    links.append(absolute_url)
            
            return list(set(links))  # Remove duplicates
            
        except Exception as e:
            self.logger.error(f"Failed to extract links from {page_content.url}: {e}")
            return []
    
    async def _find_next_page_url(self, page_content: ScrapedContent, current_url: str) -> Optional[str]:
        """Find the next page URL for pagination"""
        try:
            html = await self.scraper.base_scraper.scrape_with_requests(page_content.url)
            
            from bs4 import BeautifulSoup
            soup = BeautifulSoup(html, 'html.parser')
            
            # Try different pagination selectors
            for selector in self.crawler_options.pagination_selectors:
                try:
                    if selector.startswith('a:contains'):
                        # Handle text-based selectors
                        text = selector.split('"')[1]
                        next_link = soup.find('a', string=re.compile(text, re.I))
                    else:
                        next_link = soup.select_one(selector)
                    
                    if next_link and next_link.get('href'):
                        next_url = urljoin(current_url, next_link['href'])
                        return next_url
                        
                except Exception:
                    continue
            
            return None
            
        except Exception as e:
            self.logger.error(f"Failed to find next page for {current_url}: {e}")
            return None
    
    def _extract_sitemap_urls(self, sitemap_content: str) -> List[str]:
        """Extract URLs from sitemap XML content"""
        urls = []
        
        if not sitemap_content:
            return urls
        
        try:
            import xml.etree.ElementTree as ET
            root = ET.fromstring(sitemap_content)
            
            # Handle different sitemap formats
            for url_elem in root.findall('.//{http://www.sitemaps.org/schemas/sitemap/0.9}url'):
                loc_elem = url_elem.find('{http://www.sitemaps.org/schemas/sitemap/0.9}loc')
                if loc_elem is not None and loc_elem.text:
                    urls.append(loc_elem.text.strip())
            
            # Also handle simple text-based sitemaps
            if not urls:
                for line in sitemap_content.split('\n'):
                    line = line.strip()
                    if line.startswith('http'):
                        urls.append(line)
                        
        except Exception as e:
            self.logger.error(f"Failed to parse sitemap: {e}")
        
        return urls
    
    def _should_include_url(self, url: str, base_domain: str) -> bool:
        """Check if a URL should be included in crawling"""
        try:
            parsed = urlparse(url)
            url_domain = parsed.netloc.lower()
            
            # Remove www prefix
            if url_domain.startswith('www.'):
                url_domain = url_domain[4:]
            
            # Check domain restrictions
            if not self.crawler_options.follow_external_links and url_domain != base_domain:
                return False
            
            # Check allowed domains
            if self.crawler_options.allowed_domains and url_domain not in self.crawler_options.allowed_domains:
                return False
            
            # Check blocked patterns
            for pattern in self.crawler_options.blocked_patterns:
                if re.search(pattern, url):
                    return False
            
            # Skip common non-content files
            skip_extensions = ['.pdf', '.jpg', '.png', '.gif', '.css', '.js', '.xml', '.zip']
            if any(url.lower().endswith(ext) for ext in skip_extensions):
                return False
            
            return True
            
        except Exception:
            return False
    
    def _get_domain(self, url: str) -> str:
        """Extract domain from URL"""
        parsed = urlparse(url)
        domain = parsed.netloc.lower()
        if domain.startswith('www.'):
            domain = domain[4:]
        return domain
    
    async def close(self):
        """Close the crawler and underlying scraper"""
        await self.scraper.close()

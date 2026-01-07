import asyncio
import aiohttp
import time
import re
import os
from urllib.parse import urljoin, urlparse
from bs4 import BeautifulSoup
from selenium import webdriver
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from webdriver_manager.chrome import ChromeDriverManager
from selenium.webdriver.chrome.service import Service
from typing import Optional, List, Dict
import logging

from .models import ScrapedContent, ScraperOptions, SocialMediaData

class BaseScraper:
    def __init__(self, options: Optional[ScraperOptions] = None):
        self.options = options or ScraperOptions()
        self.driver: Optional[webdriver.Chrome] = None
        self.session: Optional[aiohttp.ClientSession] = None
        self.logger = logging.getLogger(__name__)

    async def init_session(self):
        """Initialize aiohttp session"""
        if not self.session:
            connector = aiohttp.TCPConnector(limit=10)
            timeout = aiohttp.ClientTimeout(total=self.options.timeout)
            self.session = aiohttp.ClientSession(
                connector=connector,
                timeout=timeout,
                headers={'User-Agent': self.options.user_agent}
            )

    def init_driver(self):
        """Initialize Selenium WebDriver"""
        if not self.driver:
            chrome_options = Options()
            chrome_options.add_argument('--headless')
            chrome_options.add_argument('--no-sandbox')
            chrome_options.add_argument('--disable-dev-shm-usage')
            chrome_options.add_argument('--disable-gpu')
            chrome_options.add_argument('--disable-extensions')
            chrome_options.add_argument('--disable-web-security')
            chrome_options.add_argument('--allow-running-insecure-content')
            chrome_options.add_argument('--ignore-certificate-errors')
            chrome_options.add_argument('--remote-debugging-port=9222')
            chrome_options.add_argument('--disable-features=VizDisplayCompositor')
            chrome_options.add_argument('--disable-background-timer-throttling')
            chrome_options.add_argument('--disable-renderer-backgrounding')
            chrome_options.add_argument('--disable-backgrounding-occluded-windows')
            chrome_options.add_argument(f'--user-agent={self.options.user_agent}')
            
            # Set Chromium binary path
            chromium_binary = os.environ.get('CHROMIUM_BINARY', '/usr/bin/chromium-browser')
            chrome_options.binary_location = chromium_binary
            
            if self.options.use_proxy and self.options.proxy_url:
                chrome_options.add_argument(f'--proxy-server={self.options.proxy_url}')
            
            try:
                # First try system chromedriver (more reliable)
                service = Service('/usr/bin/chromedriver')
                self.driver = webdriver.Chrome(service=service, options=chrome_options)
                self.logger.info("Chrome driver initialized successfully with system chromedriver")
            except Exception as e:
                self.logger.warning(f"System chromedriver failed: {e}")
                try:
                    # Fallback to ChromeDriverManager
                    service = Service(ChromeDriverManager().install())
                    self.driver = webdriver.Chrome(service=service, options=chrome_options)
                    self.logger.info("Chrome driver initialized successfully with ChromeDriverManager")
                except Exception as e2:
                    self.logger.error(f"Failed to initialize Chrome driver: {e2}")
                    raise RuntimeError(f"Could not initialize ChromeDriver. Install chromedriver or check Chromium installation. Error: {e2}")

    async def scrape_with_requests(self, url: str) -> str:
        """Scrape using aiohttp for simple content"""
        await self.init_session()
        
        for attempt in range(self.options.max_retries):
            try:
                async with self.session.get(url) as response:
                    if response.status == 200:
                        content = await response.text()
                        await asyncio.sleep(self.options.wait_time)
                        return content
                    else:
                        raise aiohttp.ClientError(f"HTTP {response.status}")
            except Exception as e:
                self.logger.warning(f"Attempt {attempt + 1} failed: {e}")
                if attempt == self.options.max_retries - 1:
                    raise
                await asyncio.sleep(2 ** attempt)

    def scrape_with_selenium(self, url: str) -> str:
        """Scrape using Selenium for dynamic content"""
        self.init_driver()
        
        for attempt in range(self.options.max_retries):
            try:
                self.driver.get(url)
                WebDriverWait(self.driver, 10).until(
                    EC.presence_of_element_located((By.TAG_NAME, "body"))
                )
                time.sleep(self.options.wait_time)
                return self.driver.page_source
            except Exception as e:
                self.logger.warning(f"Selenium attempt {attempt + 1} failed: {e}")
                if attempt == self.options.max_retries - 1:
                    raise
                time.sleep(2 ** attempt)

    def extract_basic_content(self, html: str, url: str) -> ScrapedContent:
        """Extract basic content from HTML"""
        soup = BeautifulSoup(html, 'html.parser')
        
        # Extract title
        title = None
        if soup.title:
            title = soup.title.string.strip()
        elif soup.find('meta', property='og:title'):
            title = soup.find('meta', property='og:title').get('content')
        elif soup.find('h1'):
            title = soup.find('h1').get_text().strip()

        # Extract description
        description = None
        meta_desc = soup.find('meta', attrs={'name': 'description'})
        if meta_desc:
            description = meta_desc.get('content')
        elif soup.find('meta', property='og:description'):
            description = soup.find('meta', property='og:description').get('content')

        # Extract content
        content = self._extract_text_content(soup)

        # Extract images
        if self.options.extract_images:
            images_metadata = self._extract_images_with_metadata(soup, url)[:self.options.max_images]
            images = [img['url'] for img in images_metadata]  # Backward compatibility
        else:
            images = []
            images_metadata = []

        # Extract links
        links = self._extract_links(soup, url)

        # Extract metadata
        metadata = self._extract_metadata(soup)
        
        # Extract plain text content with statistics
        text_content = self._extract_text_content(soup)
        word_count = len(text_content.split()) if text_content else 0
        char_count = len(text_content) if text_content else 0

        return ScrapedContent(
            url=url,
            title=title,
            description=description,
            content=content,
            text=text_content,
            word_count=word_count,
            char_count=char_count,
            images=images,
            images_metadata=images_metadata,
            links=links,
            metadata=metadata
        )

    def _extract_text_content(self, soup: BeautifulSoup) -> str:
        """Extract main text content"""
        # Remove script and style elements
        for script in soup(["script", "style"]):
            script.decompose()

        # Try to find main content areas
        main_content = soup.find('main') or soup.find('article') or soup.find('div', class_=re.compile(r'content|main|post'))
        
        if main_content:
            text = main_content.get_text()
        else:
            text = soup.get_text()

        # Clean up text
        lines = (line.strip() for line in text.splitlines())
        chunks = (phrase.strip() for line in lines for phrase in line.split("  "))
        return '\n'.join(chunk for chunk in chunks if chunk)

    def _extract_images(self, soup: BeautifulSoup, base_url: str) -> List[str]:
        """Extract image URLs"""
        images = []
        img_tags = soup.find_all('img')
        
        for img in img_tags:
            src = img.get('src') or img.get('data-src') or img.get('data-lazy-src')
            if src:
                # Convert relative URLs to absolute
                if src.startswith('//'):
                    src = 'https:' + src
                elif src.startswith('/'):
                    src = urljoin(base_url, src)
                elif not src.startswith(('http://', 'https://')):
                    src = urljoin(base_url, src)
                
                images.append(src)

        return list(set(images))
    
    def _extract_images_with_metadata(self, soup: BeautifulSoup, base_url: str) -> List[dict]:
        """Extract images with alt text and other metadata"""
        images = []
        img_tags = soup.find_all('img')
        
        for img in img_tags:
            src = img.get('src') or img.get('data-src') or img.get('data-lazy-src')
            if src:
                # Convert relative URLs to absolute
                if src.startswith('//'):
                    src = 'https:' + src
                elif src.startswith('/'):
                    src = urljoin(base_url, src)
                elif not src.startswith(('http://', 'https://')):
                    src = urljoin(base_url, src)
                
                # Extract metadata
                alt_text = img.get('alt', '').strip()
                title = img.get('title', '').strip()
                
                image_data = {
                    'url': src,
                    'alt_text': alt_text,
                    'title': title
                }
                
                images.append(image_data)
        
        # Remove duplicates based on URL
        seen_urls = set()
        unique_images = []
        for img in images:
            if img['url'] not in seen_urls:
                seen_urls.add(img['url'])
                unique_images.append(img)
        
        return unique_images

                
    def _extract_links(self, soup: BeautifulSoup, base_url: str) -> List[Dict[str, str]]:
        """Extract links with their text and URLs"""
        links = []
        
        for link in soup.find_all('a', href=True):
            href = link.get('href')
            text = link.get_text().strip()
            
            # Skip empty links or just whitespace
            if not href or not text:
                continue
                
            # Convert relative URLs to absolute
            full_url = urljoin(base_url, href)
            
            # Skip non-HTTP(S) links
            parsed = urlparse(full_url)
            if parsed.scheme not in ['http', 'https']:
                continue
                
            # Skip anchor links on the same page
            if href.startswith('#'):
                continue
                
            links.append({
                'url': full_url,
                'text': text,
                'original_href': href
            })
        
        return links

    def _extract_metadata(self, soup: BeautifulSoup) -> dict:
        """Extract metadata from HTML"""
        metadata = {}
        
        # Open Graph metadata
        og_tags = soup.find_all('meta', property=re.compile(r'^og:'))
        for tag in og_tags:
            property_name = tag.get('property')
            content = tag.get('content')
            if property_name and content:
                metadata[property_name] = content

        # Twitter Card metadata
        twitter_tags = soup.find_all('meta', attrs={'name': re.compile(r'^twitter:')})
        for tag in twitter_tags:
            name = tag.get('name')
            content = tag.get('content')
            if name and content:
                metadata[name] = content

        return metadata

    async def close(self):
        """Clean up resources"""
        if self.session:
            await self.session.close()
        if self.driver:
            self.driver.quit()

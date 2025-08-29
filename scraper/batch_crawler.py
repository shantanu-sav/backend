#!/usr/bin/env python3
"""
Batch crawler service for parallel processing of multiple URLs.
Supports websites, social media, and mixed URL types with intelligent routing.
"""

import asyncio
import time
from typing import List, Dict, Optional, Callable, Union, Any
from dataclasses import dataclass, field
from urllib.parse import urlparse
import logging
import re
from datetime import datetime
from pathlib import Path
import os
import concurrent.futures

from .scraper_service import ScraperService
from .crawler_service import CrawlerService, CrawlerOptions
from .storage_service import StorageService
from .social_scrapers import TwitterScraper, InstagramScraper
from .models import ScrapedContent, ScraperOptions


@dataclass
class BatchResult:
    """Result of batch crawling operation"""
    start_time: float
    end_time: float
    total_time: float
    total_urls: int
    successful_urls: int
    failed_urls: List[str]
    results: Dict[str, Any]  # URL -> result mapping
    project_metadata: List[Dict[str, Any]]  # Project metadata for each successful crawl


@dataclass
class BatchCrawlerOptions:
    """Configuration for batch crawler"""
    max_concurrent: int = 5  # Maximum concurrent crawls
    delay_between_batches: float = 1.0  # Delay between batch starts
    timeout_per_url: float = 30.0  # Timeout per URL (5 minutes)
    
    # Website crawling options
    website_max_pages: int = 10
    website_max_depth: int = 1
    website_delay: float = 1.0
    
    # Social media options
    social_max_posts: int = 0
    
    # Storage options
    download_images: bool = True
    storage_base_dir: str = "batch_crawl_results"
    
    # Filtering options
    skip_duplicates: bool = True
    allowed_domains: List[str] = field(default_factory=list)
    blocked_domains: List[str] = field(default_factory=list)


class BatchCrawlerService:
    """Service for crawling multiple URLs in parallel with intelligent routing"""
    
    def __init__(self, 
                 scraper_options: Optional[ScraperOptions] = None,
                 batch_options: Optional[BatchCrawlerOptions] = None,
                 logger: Optional[logging.Logger] = None):
        self.scraper_options = scraper_options or ScraperOptions()
        self.batch_options = batch_options or BatchCrawlerOptions()
        
        # Setup logger
        if logger:
            self.logger = logger
        else:
            self.logger = self._setup_logger()
        
        # Initialize storage service
        self.storage = StorageService(self.batch_options.storage_base_dir)
        
        # Track processed URLs to avoid duplicates
        self.processed_urls: set = set()
        
        # Track domain counters for unique naming
        self.domain_counters: Dict[str, int] = {}
    
    def _setup_logger(self) -> logging.Logger:
        """Setup logger with file and console handlers"""
        logger = logging.getLogger(f"{__name__}.{id(self)}")
        logger.setLevel(logging.INFO)
        
        # Clear existing handlers to avoid duplicates
        logger.handlers.clear()
        
        # Create formatter
        formatter = logging.Formatter(
            '%(asctime)s - %(name)s - %(levelname)s - %(message)s',
            datefmt='%Y-%m-%d %H:%M:%S'
        )
        
        # Console handler
        console_handler = logging.StreamHandler()
        console_handler.setLevel(logging.INFO)
        console_handler.setFormatter(formatter)
        logger.addHandler(console_handler)
        
        # File handler
        log_dir = Path(self.batch_options.storage_base_dir) / "logs"
        log_dir.mkdir(parents=True, exist_ok=True)
        
        log_file = log_dir / f"batch_crawler_{datetime.now().strftime('%Y%m%d_%H%M%S')}.log"
        file_handler = logging.FileHandler(log_file, encoding='utf-8')
        file_handler.setLevel(logging.DEBUG)
        file_handler.setFormatter(formatter)
        logger.addHandler(file_handler)
        
        logger.info(f"Batch crawler logging initialized - Log file: {log_file}")
        return logger
    
    def _sanitize_domain(self, domain: str) -> str:
        """Sanitize domain name for filesystem compatibility"""
        # Remove www. prefix
        domain = domain.replace('www.', '')
        # Replace unsafe characters
        sanitized = re.sub(r'[^\w\-.]', '_', domain)
        # Remove multiple underscores
        sanitized = re.sub(r'_+', '_', sanitized)
        # Remove leading/trailing underscores and dots
        return sanitized.strip('_.')
    
    def _generate_domain_project_id(self, url: str) -> str:
        """Generate a project ID based on domain name"""
        try:
            parsed = urlparse(url)
            domain = parsed.netloc.lower()
            
            # Sanitize domain for filesystem
            clean_domain = self._sanitize_domain(domain)
            
            # Track counter for this domain
            if clean_domain not in self.domain_counters:
                self.domain_counters[clean_domain] = 0
            
            self.domain_counters[clean_domain] += 1
            
            # Add timestamp for uniqueness
            timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            
            # Create unique project ID
            if self.domain_counters[clean_domain] == 1:
                return f"{clean_domain}_{timestamp}"
            else:
                return f"{clean_domain}_{self.domain_counters[clean_domain]}_{timestamp}"
                
        except Exception as e:
            self.logger.warning(f"Could not parse domain from {url}: {e}")
            # Fallback to original naming
            return f"unknown_domain_{datetime.now().strftime('%Y%m%d_%H%M%S')}"
    
    async def crawl_batch(self, urls: List[str], 
                         project_prefix: str = "batch",
                         url_filter: Optional[Callable[[str], bool]] = None) -> BatchResult:
        """
        Crawl a batch of URLs in parallel with intelligent routing.
        
        Args:
            urls: List of URLs to crawl (websites, social media, etc.)
            project_prefix: Prefix for project IDs
            url_filter: Optional filter function for URLs
            
        Returns:
            BatchResult with comprehensive results
        """
        start_time = time.time()
        
        self.logger.info(f"Starting batch crawl of {len(urls)} URLs")
        self.logger.info("🚀 BATCH CRAWLER - PARALLEL URL PROCESSING")
        self.logger.info("=" * 60)
        self.logger.info(f"📊 Total URLs: {len(urls)}")
        self.logger.info(f"🔄 Max concurrent: {self.batch_options.max_concurrent}")
        self.logger.info(f"⏱️ Timeout per URL: {self.batch_options.timeout_per_url}s")
        
        # Filter and categorize URLs
        filtered_urls = self._filter_urls(urls, url_filter)
        categorized_urls = self._categorize_urls(filtered_urls)
        
        self.logger.info("📋 URL CATEGORIZATION:")
        self.logger.info(f"   🌐 Websites: {len(categorized_urls['websites'])}")
        self.logger.info(f"   📱 Social Media: {len(categorized_urls['social'])}")
        self.logger.info(f"   ❓ Unknown: {len(categorized_urls['unknown'])}")
        
        if self.batch_options.skip_duplicates:
            original_count = len(filtered_urls)
            filtered_urls = [url for url in filtered_urls if url not in self.processed_urls]
            skipped = original_count - len(filtered_urls)
            if skipped > 0:
                self.logger.info(f"   ⏭️ Skipped duplicates: {skipped}")
        
        # Process URLs in batches with concurrency control
        semaphore = asyncio.Semaphore(self.batch_options.max_concurrent)
        tasks = []
        
        for i, url in enumerate(filtered_urls):
            # Generate domain-based project ID
            project_id = self._generate_domain_project_id(url)
            
            task = self._crawl_single_url_with_semaphore(
                semaphore, url, project_id, i+1, len(filtered_urls)
            )
            tasks.append(task)
        
        self.logger.info("🔄 Starting parallel processing...")
        
        # Execute all tasks with timeout
        try:
            results = await asyncio.wait_for(
                asyncio.gather(*tasks, return_exceptions=True),
                timeout=self.batch_options.timeout_per_url * len(filtered_urls)
            )
        except asyncio.TimeoutError:
            self.logger.error("Batch crawl timed out")
            results = [Exception("Batch timeout")] * len(tasks)
        
        # Process results
        successful_results = {}
        failed_urls = []
        project_metadata = []
        
        for i, (url, result) in enumerate(zip(filtered_urls, results)):
            if isinstance(result, Exception):
                failed_urls.append(url)
                self.logger.error(f"Failed to crawl {url}: {result}")
            else:
                successful_results[url] = result
                if result and 'project_metadata' in result:
                    project_metadata.append(result['project_metadata'])
                
                # Mark as processed
                if self.batch_options.skip_duplicates:
                    self.processed_urls.add(url)
        
        end_time = time.time()
        total_time = end_time - start_time
        
        # Create batch result
        batch_result = BatchResult(
            start_time=start_time,
            end_time=end_time,
            total_time=total_time,
            total_urls=len(filtered_urls),
            successful_urls=len(successful_results),
            failed_urls=failed_urls,
            results=successful_results,
            project_metadata=project_metadata
        )
        
        # Generate batch summary
        await self._generate_batch_summary(batch_result, "domain_organized")
        
        self.logger.info("✅ BATCH CRAWL COMPLETED!")
        self.logger.info(f"⏱️ Total time: {total_time:.2f} seconds")
        self.logger.info(f"✅ Successful: {len(successful_results)}/{len(filtered_urls)}")
        self.logger.info(f"❌ Failed: {len(failed_urls)}")
        self.logger.info(f"📊 Success rate: {(len(successful_results)/len(filtered_urls)*100):.1f}%")
        
        return batch_result
    
    async def _crawl_single_url_with_semaphore(self, 
                                             semaphore: asyncio.Semaphore,
                                             url: str, 
                                             project_id: str,
                                             index: int,
                                             total: int) -> Optional[Dict[str, Any]]:
        """Crawl a single URL with semaphore control"""
        
        async with semaphore:
            self.logger.info(f"🔄 [{index:3d}/{total}] Processing: {url}")
            
            try:
                # Add delay between requests
                if index > 1:
                    await asyncio.sleep(self.batch_options.delay_between_batches)
                
                # Route to appropriate crawler
                url_type = self._detect_url_type(url)
                
                if url_type == 'social':
                    result = await self._crawl_social_url(url, project_id)
                elif url_type == 'website':
                    result = await self._crawl_website_url(url, project_id)
                else:
                    # Try as regular scraping
                    result = await self._crawl_single_page(url, project_id)
                
                if result:
                    self.logger.info(f"✅ [{index:3d}/{total}] Completed: {url}")
                    return result
                else:
                    self.logger.warning(f"❌ [{index:3d}/{total}] Failed: {url}")
                    return None
                    
            except Exception as e:
                self.logger.error(f"❌ [{index:3d}/{total}] Error: {url} - {e}")
                return None
    
    async def _crawl_website_url(self, url: str, project_id: str) -> Optional[Dict[str, Any]]:
        """Crawl a website URL using the crawler service"""
        
        crawler_options = CrawlerOptions(
            max_pages=self.batch_options.website_max_pages,
            max_depth=self.batch_options.website_max_depth,
            delay_between_requests=self.batch_options.website_delay
        )
        
        crawler = CrawlerService(
            scraper_options=self.scraper_options,
            crawler_options=crawler_options
        )
        
        try:
            # Crawl the website
            crawl_result = await crawler.crawl_website(url)
            
            if crawl_result and crawl_result.pages:
                # Store the result
                project_metadata = await self.storage.store_crawl_result(
                    crawl_result,
                    project_id=project_id,
                    download_images=self.batch_options.download_images
                )
                
                return {
                    'type': 'website',
                    'url': url,
                    'pages_count': len(crawl_result.pages),
                    'crawl_time': crawl_result.total_time,
                    'project_metadata': project_metadata
                }
            
            return None
            
        finally:
            await crawler.close()
    
    async def _crawl_social_url(self, url: str, project_id: str) -> Optional[Dict[str, Any]]:
        """Crawl a social media URL using appropriate social scrapers"""
        
        try:
            # Detect platform and use appropriate scraper
            url_lower = url.lower()
            platform = "unknown"
            content = None
            
            # Run social scraping in thread pool since it's blocking
            loop = asyncio.get_event_loop()
            
            if 'twitter.com' in url_lower or 'x.com' in url_lower:
                platform = "twitter"
                scraper = TwitterScraper()
                with concurrent.futures.ThreadPoolExecutor() as executor:
                    content = await loop.run_in_executor(
                        executor, scraper.scrape_twitter_profile, url
                    )
            elif 'instagram.com' in url_lower:
                platform = "instagram"
                scraper = InstagramScraper()
                with concurrent.futures.ThreadPoolExecutor() as executor:
                    content = await loop.run_in_executor(
                        executor, scraper.scrape_instagram_profile, url
                    )
            else:
                # Fallback to regular scraping for unknown social platforms
                return await self._crawl_single_page(url, project_id)
            
            if content:
                # Store the result
                summary = await self.storage.store_single_page(
                    content,
                    project_id=project_id,
                    download_images=self.batch_options.download_images
                )
                
                return {
                    'type': 'social',
                    'url': url,
                    'platform': platform,
                    'posts_count': len(content.social_data.posts) if content.social_data else 0,
                    'page_summary': summary
                }
            
            return None
            
        except Exception as e:
            self.logger.error(f"Social scraping failed for {url}: {e}")
            # Fallback to regular scraping
            return await self._crawl_single_page(url, project_id)
    
    async def _crawl_single_page(self, url: str, project_id: str) -> Optional[Dict[str, Any]]:
        """Crawl a single page using basic scraper"""
        
        scraper = ScraperService(self.scraper_options)
        
        try:
            # Scrape single page
            content = await scraper.scrape_url(url)
            
            if content:
                # Store the result
                summary = await self.storage.store_single_page(
                    content,
                    project_id=project_id,
                    download_images=self.batch_options.download_images
                )
                
                return {
                    'type': 'single_page',
                    'url': url,
                    'title': content.title,
                    'content_length': len(content.text or ''),
                    'images_count': len(content.images_metadata or []),
                    'page_summary': summary
                }
            
            return None
            
        finally:
            await scraper.close()
    
    def _filter_urls(self, urls: List[str], url_filter: Optional[Callable[[str], bool]]) -> List[str]:
        """Filter URLs based on domain restrictions and custom filter"""
        
        filtered = []
        
        for url in urls:
            try:
                parsed = urlparse(url)
                domain = parsed.netloc.lower()
                
                # Check blocked domains
                if self.batch_options.blocked_domains:
                    if any(blocked in domain for blocked in self.batch_options.blocked_domains):
                        continue
                
                # Check allowed domains
                if self.batch_options.allowed_domains:
                    if not any(allowed in domain for allowed in self.batch_options.allowed_domains):
                        continue
                
                # Apply custom filter
                if url_filter and not url_filter(url):
                    continue
                
                filtered.append(url)
                
            except Exception as e:
                self.logger.warning(f"Invalid URL skipped: {url} - {e}")
        
        return filtered
    
    def _categorize_urls(self, urls: List[str]) -> Dict[str, List[str]]:
        """Categorize URLs by type"""
        
        categories = {
            'websites': [],
            'social': [],
            'unknown': []
        }
        
        for url in urls:
            url_type = self._detect_url_type(url)
            if url_type in categories:
                categories[url_type].append(url)
            else:
                categories['unknown'].append(url)
        
        return categories
    
    def _detect_url_type(self, url: str) -> str:
        """Detect URL type (website, social, etc.)"""
        
        try:
            parsed = urlparse(url)
            domain = parsed.netloc.lower()
            
            # Social media domains
            social_domains = [
                'twitter.com', 'x.com',
                'facebook.com', 'fb.com',
                'instagram.com',
                'linkedin.com',
                'youtube.com', 'youtu.be',
                'tiktok.com',
                'reddit.com',
                'pinterest.com',
                'yelp.com',
                'maps.google.com'
            ]
            
            for social_domain in social_domains:
                if social_domain in domain:
                    return 'social'
            
            # Default to website
            return 'website'
            
        except Exception:
            return 'unknown'
    
    async def _generate_batch_summary(self, batch_result: BatchResult, project_prefix: str):
        """Generate a summary file for the batch crawl"""
        
        summary_dir = Path(self.batch_options.storage_base_dir) / f"{project_prefix}_batch_summary"
        summary_dir.mkdir(parents=True, exist_ok=True)
        
        # Organize results by domain
        domain_results = {}
        for url, result in batch_result.results.items():
            # Skip None results
            if result is None:
                continue
                
            try:
                parsed = urlparse(url)
                domain = parsed.netloc.replace('www.', '').lower()
                if domain not in domain_results:
                    domain_results[domain] = []
                domain_results[domain].append((url, result))
            except Exception:
                # Fallback for problematic URLs
                if 'unknown' not in domain_results:
                    domain_results['unknown'] = []
                domain_results['unknown'].append((url, result))
        
        # Generate summary content
        summary_lines = [
            f"# Batch Crawl Summary - Domain Organized",
            "",
            f"**Started**: {time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(batch_result.start_time))}",
            f"**Completed**: {time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(batch_result.end_time))}",
            f"**Total Time**: {batch_result.total_time:.2f} seconds",
            "",
            "## Summary",
            "",
            f"- **Total URLs**: {batch_result.total_urls}",
            f"- **Successful**: {batch_result.successful_urls}",
            f"- **Failed**: {len(batch_result.failed_urls)}",
            f"- **Success Rate**: {(batch_result.successful_urls/batch_result.total_urls*100):.1f}%",
            f"- **Unique Domains**: {len(domain_results)}",
            "",
            "## Results by Domain",
            ""
        ]
        
        # Group results by domain
        for domain, results in sorted(domain_results.items()):
            summary_lines.extend([
                f"### Domain: {domain}",
                f"**URLs processed**: {len(results)}",
                ""
            ])
            
            for url, result in results:
                # Skip None results
                if result is None:
                    summary_lines.extend([
                        f"#### Failed: {url}",
                        "- **Status**: Failed to crawl",
                        ""
                    ])
                    continue
                
                summary_lines.extend([
                    f"#### {result.get('type', 'unknown').title()}: {url}",
                    ""
                ])
                
                if result.get('type') == 'website':
                    summary_lines.extend([
                        f"- **Pages**: {result.get('pages_count', 0)}",
                        f"- **Crawl Time**: {result.get('crawl_time', 0):.2f}s",
                        f"- **Project Folder**: `{result.get('project_metadata', {}).get('project_id', 'unknown')}`",
                    ])
                elif result.get('type') == 'social':
                    summary_lines.extend([
                        f"- **Platform**: {result.get('platform', 'unknown')}",
                        f"- **Posts**: {result.get('posts_count', 0)}",
                        f"- **Project Folder**: `{result.get('project_metadata', {}).get('project_id', 'unknown')}`",
                    ])
                else:
                    summary_lines.extend([
                        f"- **Content Length**: {result.get('content_length', 0)} chars",
                        f"- **Project Folder**: `{result.get('project_metadata', {}).get('project_id', 'unknown')}`",
                    ])
                
                summary_lines.append("")
            
            summary_lines.append("")
        
        if batch_result.failed_urls:
            summary_lines.extend([
                "## Failed URLs",
                ""
            ])
            
            for url in batch_result.failed_urls:
                summary_lines.append(f"- {url}")
        
        # Write summary file
        summary_content = "\n".join(summary_lines)
        summary_file = summary_dir / "batch_summary.md"
        
        with open(summary_file, 'w', encoding='utf-8') as f:
            f.write(summary_content)
        
        self.logger.info(f"📋 Batch summary saved to: {summary_file}")
        
        return summary_file

    async def close(self):
        """Clean up resources"""
        # Any cleanup needed
        pass

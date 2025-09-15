#!/usr/bin/env python3
"""
Simple Batch Crawler - Production Ready

Clean, minimal batch crawling service suitable for Docker and production environments.
Features:
- Batch URL crawling with configurable concurrency
- Consolidated markdown generation
- Environment variable configuration
- Error handling and logging
- Docker-friendly design
"""

import asyncio
import os
import sys
import re
from datetime import datetime
from typing import List, Optional, Dict
from urllib.parse import urlparse

# Ensure scraper module is importable
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from scraper.batch_crawler import BatchCrawlerService, BatchCrawlerOptions


class SimpleBatchCrawler:
    """Simple, production-ready batch crawler"""
    
    def __init__(self, storage_dir: str = "crawl_results"):
        self.storage_dir = storage_dir
        self.crawler = None
    
    async def crawl_urls(self, urls: List[str], 
                        max_concurrent: int = 3, 
                        timeout: int = 30,
                        max_pages: int = 5, ftype="all") -> Dict:
        """
        Crawl a list of URLs and generate consolidated results
        
        Args:
            urls: List of URLs to crawl
            max_concurrent: Maximum concurrent crawls
            timeout: Timeout per URL in seconds
            max_pages: Maximum pages per website
            
        Returns:
            dict: Results summary with statistics and file paths
        """
        urls = list(set(urls))

        # Configure crawler options
        options = BatchCrawlerOptions(
            max_concurrent=max_concurrent,
            timeout_per_url=float(timeout),
            download_images=False,  # Disabled for production efficiency
            storage_base_dir=self.storage_dir,
            website_max_pages=max_pages
        )
        
        # Initialize crawler
        self.crawler = BatchCrawlerService(batch_options=options)
        
        try:
            print(f"🚀 Starting crawl of {len(urls)} URLs...")
            
            # Run the batch crawl
            result = await self.crawler.crawl_batch(urls)
            
            # Generate consolidated markdown
            consolidated_file = await self._generate_consolidated_markdown(result, ftype=ftype)
            
            # Prepare summary
            summary = {
                "status": "success",
                "timestamp": datetime.now().isoformat(),
                "total_urls": result.total_urls,
                "successful_urls": result.successful_urls,
                "failed_urls": len(result.failed_urls),
                "success_rate": f"{(result.successful_urls / result.total_urls * 100):.1f}%",
                "total_time": f"{result.total_time:.2f}s",
                "storage_directory": self.storage_dir,
                "consolidated_file": consolidated_file,
                "individual_results": {}
            }
            
            # Add individual URL results
            for url, url_result in result.results.items():
                if isinstance(url_result, dict) and url_result.get('status') == 'success':
                    data = url_result.get('data', {})
                    summary["individual_results"][url] = {
                        "status": "success",
                        "title": data.get('title', 'No title'),
                        "word_count": data.get('word_count', 0),
                        "images_found": len(data.get('images_metadata', [])),
                        "links_found": len(data.get('links', []))
                    }
                else:
                    error_msg = url_result.get('error', 'Unknown error') if isinstance(url_result, dict) else str(url_result)
                    summary["individual_results"][url] = {
                        "status": "failed",
                        "error": error_msg
                    }
            
            print(f"✅ Crawl completed successfully!")
            print(f"📊 Results: {summary['success_rate']} success rate")
            
            return summary
            
        except Exception as e:
            error_summary = {
                "status": "error",
                "timestamp": datetime.now().isoformat(),
                "error": str(e),
                "total_urls": len(urls),
                "successful_urls": 0,
                "failed_urls": len(urls)
            }
            print(f"❌ Crawl failed: {e}")
            return error_summary
            
        finally:
            if self.crawler:
                await self.crawler.close()
    
    async def _generate_consolidated_markdown(self, batch_result, ftype="all") -> Optional[str]:
        """Generate a consolidated markdown file from all crawled content"""
        
        all_content = []
        successful_projects = []
        
        # Header
        all_content.extend([
            "# Consolidated Crawl Results",
            f"*Generated: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}*",
            "",
            f"**Summary:** {batch_result.successful_urls}/{batch_result.total_urls} URLs crawled successfully",
            f"**Total Time:** {batch_result.total_time:.2f} seconds",
            "",
            "---",
            ""
        ])
        
        # Process project metadata
        project_metadata = getattr(batch_result, 'project_metadata', [])
        
        for project_meta in project_metadata:
            output_dir = None
            start_url = None
            
            # Handle different metadata structures
            if isinstance(project_meta, dict):
                if 'output_directory' in project_meta:
                    output_dir = project_meta['output_directory']
                    start_url = project_meta.get('start_url', 'Unknown URL')
                elif 'project_info' in project_meta:
                    project_info = project_meta['project_info']
                    start_url = project_info.get('start_url', 'Unknown URL')
                    if 'pages' in project_meta and project_meta['pages']:
                        output_dir = project_meta['pages'][0].get('storage_directory')
            
            # Add content if available
            if output_dir and start_url and os.path.exists(output_dir):
                consolidated_path = os.path.join(output_dir, 'consolidated.md')
                
                if os.path.exists(consolidated_path):
                    try:
                        with open(consolidated_path, 'r', encoding='utf-8') as f:
                            content = f.read().strip()
                        
                        if content:
                            all_content.extend([
                                f"## {start_url}",
                                f"*Source: {os.path.basename(output_dir)}*",
                                "",
                                content,
                                "",
                                "---",
                                ""
                            ])
                            successful_projects.append(start_url)
                    except Exception as e:
                        print(f"Warning: Could not read {consolidated_path}: {e}")
        
        # Write consolidated file
        if all_content and successful_projects:
            output_path = os.path.join(self.storage_dir, f'{ftype}_all_consolidated.md')
            try:
                os.makedirs(self.storage_dir, exist_ok=True)
                with open(output_path, 'w', encoding='utf-8') as f:
                    f.write('\n'.join(all_content))
                print(f"📝 Consolidated file created: {output_path}")
                return output_path
            except Exception as e:
                print(f"Error creating consolidated file: {e}")
        
        return None
    


def split_urls(urls):
    """Split URLs into website and social URLs."""
    social_patterns = [
        r"facebook\.com",
        r"instagram\.com",
        r"twitter\.com",
        r"linkedin\.com",
        r"youtube\.com",
        r"tiktok\.com",
        r"pinterest\.com",
        r"reddit\.com",
        r"tumblr\.com",
        r"flickr\.com",
        r"medium\.com",
        r"vimeo\.com",
        r"discord\.gg",
        r"twitch\.tv",
        r"whatsapp\.com",
        r"telegram\.me",
        r"weibo\.com",
        r"quora\.com",
        r"nextdoor\.com",
        r"clubhouse\.com",
        r"yelp\.com",
        r"tripadvisor\.com",
        r"trustpilot\.com",
        r"glassdoor\.com",
        r"angieslist\.com",
        r"bbb\.org",
        r"houzz\.com",
        r"etsy\.com",
        r"shopify\.com",
        r"amazon\.com",
        r"ebay\.com",
        r"alibaba\.com",
        r"craigslist\.org",
        r"gumtree\.com",
        r"olx\.com",
        r"mercari\.com",
        r"depop\.com",
        r"paxful\.com",
        r"bitcointalk\.org"
        r"zillow\.com",
        r"maps\.google\.com"
    ]
    website_urls = []
    social_urls = []
    for url in urls:
        if any(re.search(pattern, url) for pattern in social_patterns):
            social_urls.append(url)
        else:
            website_urls.append(url)
    return website_urls, social_urls

async def get_crawler_results(urls, storage_dir="crawl_results", max_concurrent=1, timeout=30, max_pages=5):
    """Main function for standalone execution"""
    
    
    print("🔍 Simple Batch Crawler")
    # print("=" * 40)
    # print(f"URLs to crawl: {len(urls)}")
    # print(f"Storage directory: {storage_dir}")
    # print(f"Max concurrent: {max_concurrent}")
    # print(f"Timeout: {timeout}s")
    # print(f"Max pages per site: {max_pages}")
    # print("=" * 40)
    # website_urls, social_urls = split_urls(urls)

    # Initialize and run crawler
    crawler = SimpleBatchCrawler(storage_dir)
    result = await crawler.crawl_urls(
        urls=urls,
        max_concurrent=max_concurrent,
        timeout=timeout,
        max_pages=max_pages
    )
    
    # Print summary
    print("\n📊 Final Summary:")
    print(f"Status: {result['status']}")
    if result['status'] == 'success':
        print(f"Success Rate: {result['success_rate']}")
        print(f"Total Time: {result['total_time']}")
        if result.get('consolidated_file'):
            print(f"Consolidated File: {result['consolidated_file']}")

    else:
        print(f"Error: {result.get('error', 'Unknown error')}")
    return open(result['consolidated_file']).read()
    return 0


def filter_main_urls(url_list):
    """
    Filters a list of URLs to keep only the main website URL for each domain.
    If multiple URLs exist for a domain, it prioritizes the base URL (e.g., example.com/).

    Args:
        url_list: A list of URLs.

    Returns:
        A list of filtered URLs.
    """
    domain_urls = {}
    for url in url_list:
        parsed_url = urlparse(url)
        domain = parsed_url.netloc
        if domain:
            # Prioritize the base URL if it exists
            if domain not in domain_urls or parsed_url.path in ['', '/']:
                domain_urls[domain] = url

    return list(domain_urls.values())

import re
def clean_urls(url_list) :
    """
    Cleans a list of strings containing URLs, extracting only the unique,
    valid URLs and removing surrounding junk characters.

    Args:
        url_list: A list of strings, each potentially containing one or more URLs.

    Returns:
        A sorted list of unique, clean URLs.
    """
    cleaned_urls = set()
    
    # Regular expression to find http or https URLs.
    # It looks for the protocol and then captures all characters until it hits
    # a whitespace, closing parenthesis, or closing square bracket.
    url_pattern = re.compile(r'https?://[^\s)\]\\]+')

    for item in url_list:
        # Find all URLs in the current string
        found_urls = url_pattern.findall(item)
        
        # Add the found URLs to the set to automatically handle duplicates
        for url in found_urls:
            # Strip any trailing junk characters like a comma or apostrophe
            clean_url = url.strip("',")
            cleaned_urls.add(clean_url)
            
    # Convert the set back to a list and sort it for a consistent output
    return sorted(list(cleaned_urls))


async def get_crawler_results_optimized(urls, storage_dir="crawl_results", max_concurrent=1, timeout=30, max_pages=10):
    # ...existing print statements...
    urls = clean_urls(urls)
    website_urls, social_urls = split_urls(urls)

    crawler = SimpleBatchCrawler(storage_dir)
    results = {}

    # Crawl websites with max_pages
    if website_urls:
        print(f"Crawling {len(website_urls)} website URLs with max_pages={max_pages}")

        website_urls = filter_main_urls(website_urls)

        results['websites'] = await crawler.crawl_urls(
            urls=website_urls,
            max_concurrent=max_concurrent,
            timeout=timeout,
            max_pages=max_pages,
            ftype="website"
        )

    # Crawl social URLs with max_pages=1
    if social_urls:
        print(f"Crawling {len(social_urls)} social URLs with max_pages=1")
        results['social'] = await crawler.crawl_urls(
            urls=social_urls,
            max_concurrent=max_concurrent,
            timeout=timeout,
            max_pages=1,
            ftype="social"
        )
    total_text_string = ""
    # Print summary for both
    for key in results:
        print(f"\n📊 {key.capitalize()} Summary:")
        print(f"Status: {results[key]['status']}")
        if results[key]['status'] == 'success':
            print(f"Success Rate: {results[key]['success_rate']}")
            print(f"Total Time: {results[key]['total_time']}")
            if results[key].get('consolidated_file'):
                print(f"Consolidated File: {results[key]['consolidated_file']}")
                with open(results[key]['consolidated_file'], 'r', encoding='utf-8') as f:
                    total_text_string += f.read() + "\n"
        else:
            print(f"Error: {results[key].get('error', 'Unknown error')}")

    # Optionally, return both consolidated markdowns
    return total_text_string

if __name__ == "__main__":
    try:
        urls =  [
        "https://www.weathermarktavern.com",     # Restaurant website with links
        "https://www.facebook.com/WeatherMarkTavern/",                   # Simple example page
        "https://www.instagram.com/weathermarktavern/" ,              # Test HTML page
        "https://www.sstoncricket.com/"
        ]
        urls = [
    'https://g.co/kgs/6cQ7zYm)', 'https://weathermarktavern.com/contact/)', 
    'https://www.facebook.com/weathermarktavern/about_details)\\n\\n---\\n\\n###', 
    'https://www.yelp.com/biz/weather-mark-tavern-chicago](https://www.yelp.com/biz/weather-mark-tavern-chicago)\\n\\n---\\n\\n**Official', 
    'https://www.facebook.com/weathermarktavern](https://www.facebook.com/weathermarktavern)', 
    'https://www.toasttab.com/weathermark-tavern-1503-s-michigan-ave)\\n-', 
    'https://www.opentable.com/r/weather-mark-tavern-chicago](https://www.opentable.com/r/weather-mark-tavern-chicago)\\n4.', 
    'https://weathermarktavern.com/about/)', 
    'https://www.instagram.com/weathermarktavern/](https://www.instagram.com/weathermarktavern/)', 
    'https://www.facebook.com/weathermarktavern](https://www.facebook.com/weathermarktavern)\\n5.', 
    'https://www.toasttab.com/weathermark-tavern-1503-s-michigan-ave)', 
    'https://weathermarktavern.com/menu/)', 
    'https://weathermarktavern.com/events/](https://weathermarktavern.com/events/)\\n8.', 
    'https://weathermarktavern.com/](https://weathermarktavern.com/)\\n2.', 
    'https://weathermarktavern.com/events/))\\n\\n**Source:**', 
    'https://www.instagram.com/weathermarktavern/)', 
    "https://weathermarktavern.com/](https://weathermarktavern.com/)',", 
    'https://www.instagram.com/weathermarktavern/](https://www.instagram.com/weathermarktavern/)\\n6.', 
    'https://www.toasttab.com/weathermark-tavern-1503-s-michigan-ave](https://www.toasttab.com/weathermark-tavern-1503-s-michigan-ave)\\n3.', 
    'https://weathermarktavern.com/)\\n\\n---\\n\\n##', 
    'https://weathermarktavern.com/events/)\\n\\n---\\n\\n###', 
    'https://www.opentable.com/r/weather-mark-tavern-chicago)\\n\\n**Sources:**', 
    'https://www.toasttab.com/weathermark-tavern-1503-s-michigan-ave)\\n\\n---\\n\\n###', 
    'https://www.opentable.com/r/weather-mark-tavern-chicago)\\n\\n**Source:**', 
    'https://weathermarktavern.com/contact/](https://weathermarktavern.com/contact/)\\n9.', 
    'https://weathermarktavern.com/](https://weathermarktavern.com/)', 
    'https://g.co/kgs/6cQ7zYm](https://g.co/kgs/6cQ7zYm)\\n10.', 
    'https://weathermarktavern.com/contact/)\\n\\n---\\n\\n###', 
    'https://www.opentable.com/r/weather-mark-tavern-chicago)\\n\\n---\\n\\n###', 
    'https://weathermarktavern.com/menu/](https://weathermarktavern.com/menu/)\\n7.', 
    'https://www.facebook.com/weathermarktavern)'
]
        result = asyncio.run(get_crawler_results_optimized(urls))
        print ("^^"*8)
        print (result)
        print ("^^^"*8)

    except KeyboardInterrupt:
        print("\n⏹️ Crawl interrupted by user")
        sys.exit(1)
    except Exception as e:
        print(f"\n💥 Unexpected error: {e}")
        sys.exit(1)

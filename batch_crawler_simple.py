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
from datetime import datetime
from typing import List, Optional, Dict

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
                        max_pages: int = 5) -> Dict:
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
            consolidated_file = await self._generate_consolidated_markdown(result)
            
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
    
    async def _generate_consolidated_markdown(self, batch_result) -> Optional[str]:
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
            output_path = os.path.join(self.storage_dir, 'all_consolidated.md')
            try:
                os.makedirs(self.storage_dir, exist_ok=True)
                with open(output_path, 'w', encoding='utf-8') as f:
                    f.write('\n'.join(all_content))
                print(f"📝 Consolidated file created: {output_path}")
                return output_path
            except Exception as e:
                print(f"Error creating consolidated file: {e}")
        
        return None


async def get_crawler_results(urls, storage_dir="crawl_results", max_concurrent=1, timeout=30, max_pages=5):
    """Main function for standalone execution"""
    
    
    print("🔍 Simple Batch Crawler")
    print("=" * 40)
    print(f"URLs to crawl: {len(urls)}")
    print(f"Storage directory: {storage_dir}")
    print(f"Max concurrent: {max_concurrent}")
    print(f"Timeout: {timeout}s")
    print(f"Max pages per site: {max_pages}")
    print("=" * 40)
    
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


if __name__ == "__main__":
    try:
        urls =  [
        "https://www.weathermarktavern.com",     # Restaurant website with links
        "https://www.facebook.com/WeatherMarkTavern/",                   # Simple example page
        "https://www.instagram.com/weathermarktavern/" ,              # Test HTML page
        "https://www.sstoncricket.com/"
        ]
        result = asyncio.run(get_crawler_results(urls))
        print ("^^"*8)
        print (result)
        print ("^^^"*8)

    except KeyboardInterrupt:
        print("\n⏹️ Crawl interrupted by user")
        sys.exit(1)
    except Exception as e:
        print(f"\n💥 Unexpected error: {e}")
        sys.exit(1)

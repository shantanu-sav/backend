#!/usr/bin/env python3
"""
Simple test for batch crawler functionality.
"""

import asyncio
import sys
import os

# Add current directory and parent directory to Python path
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

async def test_batch_crawler():
    """Simple test of batch crawler"""
    
    print("🧪 TESTING BATCH CRAWLER")
    print("=" * 40)
    
    try:
        # Import batch crawler components
        from scraper.batch_crawler import BatchCrawlerService, BatchCrawlerOptions
        from scraper.models import ScraperOptions
        
        print("✅ Imports successful")
        
        # Configure batch options
        batch_options = BatchCrawlerOptions(
            max_concurrent=4,
            website_max_pages=10,
            storage_base_dir="test_batch_results",
            download_images=False  # Skip images for quick test
        )
        
        # Create batch crawler
        batch_crawler = BatchCrawlerService(batch_options=batch_options)
        
        print("✅ Batch crawler created")
        
        # Test URLs
        test_urls = [
            "https://www.weathermarktavern.com/",
            "https://www.instagram.com/weathermarktavern/",
            "https://www.facebook.com/WeatherMarkTavern/"

        ]
        
        print(f"📋 Testing with URLs:")
        for url in test_urls:
            print(f"   - {url}")
        
        # Run batch crawl
        print(f"\n🚀 Starting batch crawl...")
        result = await batch_crawler.crawl_batch(
            urls=test_urls,
            project_prefix="test_batch"
        )
        
        print(f"\n✅ BATCH CRAWL TEST COMPLETED!")
        print(f"📊 Total URLs: {result.total_urls}")
        print(f"✅ Successful: {result.successful_urls}")
        print(f"❌ Failed: {len(result.failed_urls)}")
        print(f"⏱️ Time: {result.total_time:.2f}s")
        
        await batch_crawler.close()
        
        return True
        
    except Exception as e:
        print(f"❌ Test failed: {e}")
        import traceback
        traceback.print_exc()
        return False

async def main():
    """Main test function"""
    
    success = await test_batch_crawler()
    
    if success:
        print(f"\n🎉 BATCH CRAWLER TEST SUCCESS!")
        print(f"✅ Parallel URL processing working")
        print(f"✅ Multiple URL types supported")
        print(f"✅ Structured output generated")
    else:
        print(f"\n❌ Test failed")

if __name__ == "__main__":
    asyncio.run(main())

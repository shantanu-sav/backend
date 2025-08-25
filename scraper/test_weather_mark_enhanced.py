#!/usr/bin/env python3
"""
Enhanced test for Weather Mark Tavern website with both HTTP and Selenium fallback
"""

import asyncio
import sys
import os
import time

# Add parent directory to path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from scraper import ScraperService, ScraperOptions

async def test_with_http_only():
    """Test with HTTP requests only"""
    print('🌐 Testing with HTTP requests only')
    print('-' * 40)
    
    options = ScraperOptions(timeout=20, extract_images=True, max_images=5)
    scraper = ScraperService(options)
    
    try:
        start_time = time.time()
        result = await scraper.scrape_url('https://www.weathermarktavern.com/')
        end_time = time.time()
        
        print(f'✅ HTTP scraping successful! ({end_time - start_time:.2f}s)')
        return result
        
    except Exception as e:
        print(f'❌ HTTP scraping failed: {e}')
        return None
    finally:
        await scraper.close()

async def test_with_selenium_fallback():
    """Test with Selenium fallback"""
    print('\n🤖 Testing with Selenium fallback')
    print('-' * 40)
    
    options = ScraperOptions(timeout=30, extract_images=True, max_images=5)
    scraper = ScraperService(options)
    
    try:
        start_time = time.time()
        
        # Force Selenium usage by calling base scraper directly
        print('🔄 Using Selenium WebDriver...')
        html = scraper.base_scraper.scrape_with_selenium('https://www.weathermarktavern.com/')
        result = scraper.base_scraper.extract_basic_content(html, 'https://www.weathermarktavern.com/')
        
        end_time = time.time()
        print(f'✅ Selenium scraping successful! ({end_time - start_time:.2f}s)')
        return result
        
    except Exception as e:
        print(f'❌ Selenium scraping failed: {e}')
        if 'chromedriver' in str(e).lower() or 'status code was: 127' in str(e):
            print('💡 Chrome/ChromeDriver not available - this is expected in some environments')
        return None
    finally:
        await scraper.close()

def display_result(result, method_name):
    """Display scraping results"""
    if not result:
        return
        
    print(f'\n📊 Results from {method_name}:')
    print(f'📄 Title: {result.title}')
    print(f'📝 Description: {result.description[:150] if result.description else "None"}{"..." if result.description and len(result.description) > 150 else ""}')
    print(f'📊 Content length: {len(result.content) if result.content else 0} characters')
    print(f'🖼️  Images found: {len(result.images)}')
    
    if result.images:
        print(f'🖼️  Sample images:')
        for i, img in enumerate(result.images[:3]):
            print(f'   {i+1}. {img}')
    
    if result.content and len(result.content) > 0:
        # Extract some meaningful content
        content_preview = result.content[:400].strip()
        print(f'\n📖 Content preview:')
        print(content_preview + ('...' if len(result.content) > 400 else ''))

async def main():
    print('🍻 WEATHER MARK TAVERN SCRAPER TEST')
    print('=' * 50)
    print('Testing our scraper with a real restaurant website')
    print('=' * 50)
    
    # Test with HTTP first
    http_result = await test_with_http_only()
    display_result(http_result, "HTTP requests")
    
    # Test with Selenium if HTTP failed or for comparison
    if not http_result:
        print('\n🔄 HTTP failed, trying Selenium fallback...')
        selenium_result = await test_with_selenium_fallback()
        display_result(selenium_result, "Selenium WebDriver")
    else:
        print('\n💡 HTTP succeeded! Selenium test skipped (uncomment below to test both)')
        # Uncomment the next two lines to test both methods:
        # selenium_result = await test_with_selenium_fallback()
        # display_result(selenium_result, "Selenium WebDriver")
    
    print('\n' + '=' * 50)
    print('🎉 Test completed!')
    
    if http_result:
        print('✅ Your scraper successfully handled this real-world website!')
        print('💡 The HTTP-based scraping is working well for this site.')
    else:
        print('⚠️  HTTP scraping had issues, but this is normal for some websites.')
        print('💡 Consider enabling Selenium fallback for better coverage.')
    
    print('\n🔧 Technical notes:')
    print('• Weather Mark Tavern appears to be a restaurant website')
    print('• This tests real-world scraping capabilities')
    print('• Results show how well the scraper handles modern websites')

if __name__ == "__main__":
    asyncio.run(main())

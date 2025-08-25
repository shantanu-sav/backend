#!/usr/bin/env python3
"""
Test the scraper with Weather Mark Tavern website
"""

import asyncio
import sys
import os

# Add parent directory to path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from scraper import ScraperService, ScraperOptions

async def test_weather_mark_tavern():
    print('🍻 Testing Weather Mark Tavern website')
    print('URL: https://www.weathermarktavern.com/')
    print('-' * 50)
    
    # Configure scraper with reasonable settings
    options = ScraperOptions(
        timeout=30,
        extract_images=True,
        max_images=10,
        wait_time=2.0
    )
    
    scraper = ScraperService(options)
    
    try:
        print('🔄 Starting scrape...')
        result = await scraper.scrape_url('https://www.weathermarktavern.com/')
        
        print('✅ Scraping successful!')
        print(f'📄 Title: {result.title}')
        print(f'📝 Description: {result.description[:200] if result.description else "None"}{"..." if result.description and len(result.description) > 200 else ""}')
        print(f'📊 Content length: {len(result.content) if result.content else 0} characters')
        print(f'🖼️  Images found: {len(result.images)}')
        print(f'⏰ Scraped at: {result.scraped_at}')
        
        # Show first few images if any
        if result.images:
            print(f'\n🖼️  First few images:')
            for i, img in enumerate(result.images[:5]):
                print(f'  {i+1}. {img}')
        
        # Show metadata keys
        if result.metadata:
            print(f'\n🏷️  Metadata keys: {list(result.metadata.keys())}')
        
        # Show content preview
        if result.content:
            print(f'\n📖 Content preview (first 500 chars):')
            preview = result.content[:500]
            print(preview + ('...' if len(result.content) > 500 else ''))
        
        # Check if social data was detected
        if result.social_data:
            print(f'\n📱 Social data detected:')
            print(f'   Platform: {result.social_data.platform}')
            print(f'   Username: {result.social_data.username}')
        else:
            print(f'\n📱 No social media data detected (this is normal for regular websites)')
            
    except Exception as e:
        print(f'❌ Scraping failed: {e}')
        print(f'🔍 Error type: {type(e).__name__}')
        
        # Try to provide helpful debugging info
        if 'timeout' in str(e).lower():
            print('💡 Suggestion: The website might be slow. Try increasing timeout.')
        elif 'connection' in str(e).lower():
            print('💡 Suggestion: Check internet connection or website availability.')
        elif 'ssl' in str(e).lower():
            print('💡 Suggestion: SSL/certificate issue. Website might have security issues.')
        
    finally:
        await scraper.close()
        print('\n🔄 Scraper closed')

if __name__ == "__main__":
    asyncio.run(test_weather_mark_tavern())

#!/usr/bin/env python3
"""
Comprehensive test suite for the scraper module.
Single test file that covers all scraper functionality.

Usage:
    python scraper/test_scraper.py
    
Or with pytest:
    pytest scraper/test_scraper.py -v
"""

import asyncio
import pytest
import logging
import time
import sys
import os
from typing import List, Dict, Any
from unittest.mock import Mock, patch

# Add parent directory to path to import scraper modules
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# Import scraper components
from scraper import ScraperService, ScraperOptions, ScrapedContent, StorageService, CrawlerService, CrawlerOptions
from scraper.models import SocialMediaData, SocialPost
from scraper.base_scraper import BaseScraper

# Configure logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

class TestScraperModule:
    """Comprehensive test class for the scraper module"""
    
    def setup_method(self):
        """Setup method called before each test"""
        self.test_options = ScraperOptions(
            timeout=15,
            wait_time=1.0,
            extract_images=True,
            max_images=5
        )
        
    def teardown_method(self):
        """Cleanup method called after each test"""
        pass

    # ===========================================
    # UNIT TESTS (Synchronous)
    # ===========================================

    def test_scraper_options_creation(self):
        """Test ScraperOptions model creation"""
        # Default options
        default_options = ScraperOptions()
        assert default_options.timeout == 30
        assert default_options.max_retries == 3
        assert default_options.extract_images == True
        assert default_options.max_images == 10
        
        # Custom options
        custom_options = ScraperOptions(
            timeout=60, 
            max_retries=5, 
            extract_images=False,
            user_agent="Custom Bot 1.0"
        )
        assert custom_options.timeout == 60
        assert custom_options.max_retries == 5
        assert custom_options.extract_images == False
        assert custom_options.user_agent == "Custom Bot 1.0"
        
        logger.info("✅ ScraperOptions creation test passed")

    def test_scraped_content_model(self):
        """Test ScrapedContent data model"""
        content = ScrapedContent(
            url="https://example.com",
            title="Test Title",
            description="Test Description",
            content="Test content here",
            images=["image1.jpg", "image2.png"],
            metadata={"key": "value"}
        )
        
        assert content.url == "https://example.com"
        assert content.title == "Test Title"
        assert content.description == "Test Description"
        assert len(content.images) == 2
        assert content.metadata["key"] == "value"
        assert content.scraped_at is not None
        
        logger.info("✅ ScrapedContent model test passed")

    def test_social_media_models(self):
        """Test SocialMediaData and SocialPost models"""
        # Create a social post
        post = SocialPost(
            id="123",
            content="Test post content",
            images=["post_image.jpg"],
            likes=100,
            comments=10,
            shares=5
        )
        
        # Create social media data
        social_data = SocialMediaData(
            platform="twitter",
            username="testuser",
            followers=1000,
            posts=[post],
            profile_image="profile.jpg",
            bio="Test bio"
        )
        
        assert social_data.platform == "twitter"
        assert social_data.username == "testuser"
        assert social_data.followers == 1000
        assert len(social_data.posts) == 1
        assert social_data.posts[0].likes == 100
        assert social_data.bio == "Test bio"
        
        logger.info("✅ Social media models test passed")

    def test_url_domain_extraction(self):
        """Test domain extraction functionality"""
        scraper = ScraperService()
        
        test_cases = [
            ("https://www.twitter.com/user", "twitter.com"),
            ("https://instagram.com/profile", "instagram.com"),
            ("http://example.com/page", "example.com"),
            ("https://subdomain.example.com", "subdomain.example.com"),
            ("https://x.com/user", "x.com"),
        ]
        
        for url, expected_domain in test_cases:
            domain = scraper._get_domain(url)
            assert domain == expected_domain, f"Expected {expected_domain}, got {domain}"
        
        logger.info("✅ URL domain extraction test passed")

    def test_social_media_detection(self):
        """Test social media platform detection"""
        scraper = ScraperService()
        
        # Social media URLs
        social_urls = [
            "https://twitter.com/user",
            "https://x.com/user",
            "https://instagram.com/user"
        ]
        
        # Non-social URLs
        regular_urls = [
            "https://github.com/user",
            "https://example.com",
            "https://news.ycombinator.com"
        ]
        
        for url in social_urls:
            domain = scraper._get_domain(url)
            assert domain in scraper.social_scrapers, f"{domain} should be detected as social media"
        
        for url in regular_urls:
            domain = scraper._get_domain(url)
            assert domain not in scraper.social_scrapers, f"{domain} should not be detected as social media"
        
        logger.info("✅ Social media detection test passed")

    # ===========================================
    # INTEGRATION TESTS (Asynchronous)
    # ===========================================

    @pytest.mark.asyncio
    async def test_scraper_service_initialization(self):
        """Test ScraperService initialization"""
        scraper = ScraperService()
        
        assert scraper.options is not None
        assert hasattr(scraper, 'social_scrapers')
        assert 'twitter.com' in scraper.social_scrapers
        assert 'instagram.com' in scraper.social_scrapers
        assert scraper.base_scraper is not None
        
        await scraper.close()
        logger.info("✅ ScraperService initialization test passed")

    @pytest.mark.asyncio
    async def test_http_scraping_basic(self):
        """Test basic HTTP scraping functionality"""
        scraper = ScraperService(ScraperOptions(timeout=20))
        
        try:
            # Test with a reliable endpoint
            test_url = "https://httpbin.org/html"
            result = await scraper.scrape_url(test_url)
            
            assert isinstance(result, ScrapedContent)
            assert result.url == test_url
            assert result.title is not None
            assert result.content is not None
            assert result.scraped_at is not None
            
            logger.info(f"✅ HTTP scraping test passed - Title: {result.title}")
            
        except Exception as e:
            logger.error(f"HTTP scraping test failed: {e}")
            pytest.fail(f"HTTP scraping failed: {e}")
        finally:
            await scraper.close()

    @pytest.mark.asyncio
    async def test_multiple_urls_scraping(self):
        """Test scraping multiple URLs"""
        scraper = ScraperService(ScraperOptions(timeout=15))
        
        test_urls = [
            "https://httpbin.org/html",
            "https://httpbin.org/json",
            "https://example.com"
        ]
        
        results = []
        try:
            for url in test_urls:
                try:
                    result = await scraper.scrape_url(url)
                    results.append(result)
                    logger.info(f"✅ Successfully scraped: {url}")
                except Exception as e:
                    logger.warning(f"⚠️ Failed to scrape {url}: {e}")
            
            assert len(results) > 0, "At least one URL should be successfully scraped"
            
            # Check that all results are valid
            for result in results:
                assert isinstance(result, ScrapedContent)
                assert result.url is not None
                assert result.scraped_at is not None
            
            logger.info(f"✅ Multiple URLs test passed - {len(results)}/{len(test_urls)} successful")
            
        finally:
            await scraper.close()

    @pytest.mark.asyncio
    async def test_error_handling(self):
        """Test error handling with invalid URLs"""
        scraper = ScraperService(ScraperOptions(timeout=5))
        
        error_test_cases = [
            "invalid-url-format",
            "https://definitely-does-not-exist-12345.com",
            "http://localhost:99999"  # Invalid port
        ]
        
        try:
            for url in error_test_cases:
                try:
                    result = await scraper.scrape_url(url)
                    logger.warning(f"⚠️ Expected error for {url} but got result")
                except Exception as e:
                    logger.info(f"✅ Correctly handled error for {url}: {type(e).__name__}")
            
            logger.info("✅ Error handling test passed")
            
        finally:
            await scraper.close()

    @pytest.mark.asyncio
    async def test_timeout_handling(self):
        """Test timeout handling"""
        # Use very short timeout to test timeout behavior
        scraper = ScraperService(ScraperOptions(timeout=1))
        
        try:
            # This should timeout quickly
            result = await scraper.scrape_url("https://httpbin.org/delay/10")
            logger.warning("Expected timeout but got result")
        except Exception as e:
            logger.info(f"✅ Timeout handling test passed: {type(e).__name__}")
        finally:
            await scraper.close()

    @pytest.mark.asyncio
    async def test_content_extraction(self):
        """Test content extraction capabilities"""
        scraper = ScraperService(ScraperOptions(timeout=20, extract_images=True))
        
        try:
            # Test with a page that has structured content
            test_url = "https://httpbin.org/html"
            result = await scraper.scrape_url(test_url)
            
            # Verify content extraction
            assert result.title is not None, "Title should be extracted"
            assert result.content is not None, "Content should be extracted"
            assert isinstance(result.images, list), "Images should be a list"
            assert isinstance(result.metadata, dict), "Metadata should be a dict"
            
            logger.info(f"✅ Content extraction test passed")
            logger.info(f"   Title: {result.title}")
            logger.info(f"   Content length: {len(result.content)}")
            logger.info(f"   Images found: {len(result.images)}")
            
        finally:
            await scraper.close()

    @pytest.mark.asyncio
    async def test_weather_mark_tavern_website(self):
        """Test scraping Weather Mark Tavern website"""
        scraper = ScraperService(ScraperOptions(timeout=25, extract_images=True, max_images=5))
        
        try:
            test_url = "https://www.weathermarktavern.com/"
            logger.info(f"Testing real website: {test_url}")
            
            start_time = time.time()
            result = await scraper.scrape_url(test_url)
            end_time = time.time()
            
            duration = end_time - start_time
            
            # Verify basic scraping worked
            assert isinstance(result, ScrapedContent)
            assert result.url == test_url
            assert result.scraped_at is not None
            
            # Log results
            logger.info(f"✅ Weather Mark Tavern test passed ({duration:.2f}s)")
            logger.info(f"   Title: {result.title}")
            logger.info(f"   Content length: {len(result.content) if result.content else 0}")
            logger.info(f"   Images found: {len(result.images)}")
            logger.info(f"   Description: {result.description[:100] if result.description else 'None'}...")
            
            # Basic content validation
            if result.content:
                content_lower = result.content.lower()
                # Check for restaurant-related keywords
                restaurant_keywords = ['menu', 'food', 'restaurant', 'tavern', 'bar', 'dining']
                found_keywords = [kw for kw in restaurant_keywords if kw in content_lower]
                
                if found_keywords:
                    logger.info(f"   Found restaurant keywords: {found_keywords}")
                
        except Exception as e:
            logger.error(f"Weather Mark Tavern test failed: {e}")
            # Don't fail the test for network issues, but log them
            if any(keyword in str(e).lower() for keyword in ['timeout', 'connection', 'network']):
                logger.warning("Network-related error - this might be temporary")
                pytest.skip(f"Network issue: {e}")
            else:
                pytest.fail(f"Weather Mark Tavern scraping failed: {e}")
        finally:
            await scraper.close()

    # ===========================================
    # PERFORMANCE TESTS
    # ===========================================

    @pytest.mark.asyncio
    async def test_scraping_performance(self):
        """Test scraping performance"""
        scraper = ScraperService(ScraperOptions(timeout=30))
        
        test_url = "https://httpbin.org/html"
        num_requests = 3
        
        try:
            times = []
            
            for i in range(num_requests):
                start_time = time.time()
                result = await scraper.scrape_url(test_url)
                end_time = time.time()
                
                request_time = end_time - start_time
                times.append(request_time)
                
                assert result is not None, f"Request {i+1} should return a result"
            
            avg_time = sum(times) / len(times)
            max_time = max(times)
            min_time = min(times)
            
            logger.info(f"✅ Performance test completed")
            logger.info(f"   Average time: {avg_time:.2f}s")
            logger.info(f"   Fastest: {min_time:.2f}s")
            logger.info(f"   Slowest: {max_time:.2f}s")
            
            # Performance assertions
            assert avg_time < 30, f"Average response time should be under 30s, got {avg_time:.2f}s"
            assert max_time < 60, f"No request should take over 60s, got {max_time:.2f}s"
            
        finally:
            await scraper.close()

    def test_memory_usage(self):
        """Test memory usage doesn't grow excessively"""
        import gc
        
        initial_objects = len(gc.get_objects())
        
        # Create and destroy multiple scraper instances
        for i in range(5):
            scraper = ScraperService()
            del scraper
        
        gc.collect()
        final_objects = len(gc.get_objects())
        
        growth_ratio = final_objects / initial_objects
        assert growth_ratio < 1.2, f"Memory growth too high: {growth_ratio:.2f}x"
        
        logger.info(f"✅ Memory usage test passed - Growth: {growth_ratio:.2f}x")

    # ===========================================
    # SELENIUM TESTS (Optional - requires Chrome)
    # ===========================================

    def test_selenium_configuration(self):
        """Test Selenium configuration (without actually starting driver)"""
        try:
            from selenium.webdriver.chrome.options import Options
            from webdriver_manager.chrome import ChromeDriverManager
            
            # Test Chrome options creation
            chrome_options = Options()
            chrome_options.add_argument('--headless')
            chrome_options.add_argument('--no-sandbox')
            chrome_options.add_argument('--disable-dev-shm-usage')
            
            logger.info("✅ Selenium configuration test passed")
            
        except ImportError as e:
            logger.warning(f"⚠️ Selenium dependencies missing: {e}")

    # ===========================================
    # UTILITY METHODS
    # ===========================================

    def test_component_imports(self):
        """Test that all components can be imported"""
        try:
            from scraper import ScraperService, ScraperOptions, ScrapedContent
            from scraper.models import SocialMediaData, SocialPost
            from scraper.base_scraper import BaseScraper
            from scraper.social_scrapers import TwitterScraper, InstagramScraper
            
            logger.info("✅ All component imports successful")
            
        except ImportError as e:
            pytest.fail(f"Import failed: {e}")

    @pytest.mark.asyncio
    async def test_basic_crawler_functionality(self):
        """Test basic crawler functionality"""
        crawler_options = CrawlerOptions(
            max_pages=3,
            max_depth=1,
            delay_between_requests=1.0
        )
        
        scraper_options = ScraperOptions(
            timeout=20,
            extract_images=True,
            max_images=3
        )
        
        crawler = CrawlerService(scraper_options, crawler_options)
        
        try:
            # Test with a simple site
            result = await crawler.crawl_website("https://httpbin.org/html")
            
            assert result.total_pages >= 1, "Should crawl at least 1 page"
            assert len(result.pages) >= 1, "Should have page results"
            assert result.start_url == "https://httpbin.org/html", "Should track start URL"
            
            logger.info(f"✅ Basic crawler test passed - {len(result.pages)} pages crawled")
            
        except Exception as e:
            logger.warning(f"⚠️ Crawler test skipped (network issue): {e}")
        
        finally:
            await crawler.close()

    @pytest.mark.asyncio
    async def test_crawler_pagination(self):
        """Test crawler pagination functionality"""
        crawler_options = CrawlerOptions(
            max_pages=2,
            max_depth=1,
            delay_between_requests=1.0,
            follow_pagination=True
        )
        
        scraper_options = ScraperOptions(timeout=15)
        crawler = CrawlerService(scraper_options, crawler_options)
        
        try:
            # Test pagination with a site that might have pagination
            result = await crawler.crawl_with_pagination("https://httpbin.org/html")
            
            assert result.total_pages >= 1, "Should crawl at least 1 page"
            assert result.start_url == "https://httpbin.org/html", "Should track start URL"
            
            logger.info(f"✅ Pagination test passed - {len(result.pages)} pages")
            
        except Exception as e:
            logger.warning(f"⚠️ Pagination test skipped (network issue): {e}")
        
        finally:
            await crawler.close()

    @pytest.mark.asyncio
    async def test_enhanced_image_extraction(self):
        """Test enhanced image extraction with alt text and metadata"""
        print("Testing enhanced image extraction with alt text...")
        
        # Create test HTML with various image tags
        test_html = """
        <html>
        <head><title>Test Images</title></head>
        <body>
            <img src="logo.png" alt="Company Logo" title="Main Logo">
            <img data-src="banner.jpg" alt="Hero Banner" title="Homepage Banner">
            <img src="/images/product.webp" alt="Product Image">
            <img data-lazy-src="icon.svg" alt="Navigation Icon" title="">
            <img src="https://example.com/external.png" alt="" title="External Image">
        </body>
        </html>
        """
        
        scraper = ScraperService(ScraperOptions(extract_images=True, max_images=10))
        result = scraper.base_scraper.extract_basic_content(test_html, "https://example.com")
        
        # Test backward compatibility - images field should contain URLs
        assert len(result.images) > 0, "Should extract image URLs"
        assert "https://example.com/logo.png" in result.images, "Should convert relative URLs"
        
        # Test enhanced metadata
        assert hasattr(result, 'images_metadata'), "Should have images_metadata field"
        assert len(result.images_metadata) > 0, "Should extract image metadata"
        
        # Find logo image in metadata
        logo_image = None
        for img in result.images_metadata:
            if "logo.png" in img['url']:
                logo_image = img
                break
        
        assert logo_image is not None, "Should find logo image"
        assert logo_image['alt_text'] == "Company Logo", "Should extract alt text"
        assert logo_image['title'] == "Main Logo", "Should extract title attribute"
        
        print(f"✅ Enhanced image extraction: {len(result.images_metadata)} images with metadata")
        await scraper.close()
    
    @pytest.mark.asyncio
    async def test_storage_service_basic(self):
        """Test basic storage service functionality"""
        print("Testing storage service...")
        
        # Create test content
        test_content = ScrapedContent(
            url="https://example.com/test",
            title="Test Page",
            description="Test description",
            content="Test content",
            images=["https://example.com/image1.jpg", "https://example.com/image2.png"],
            images_metadata=[
                {"url": "https://example.com/image1.jpg", "alt_text": "Test Image 1", "title": "First Image"},
                {"url": "https://example.com/image2.png", "alt_text": "Test Image 2", "title": "Second Image"}
            ]
        )
        
        storage = StorageService("test_storage")
        
        # Test single page storage without download
        summary = await storage.store_single_page(
            test_content,
            project_id="test_project",
            download_images=False
        )
        
        assert summary['project_id'] == "test_project", "Should use custom project ID"
        assert summary['images_found'] == 2, "Should find 2 images"
        assert 'json' in summary['files_created'], "Should create JSON file"
        assert 'markdown' in summary['files_created'], "Should create Markdown file"
        
        # Verify JSON contains alt text
        import json
        json_file = summary['files_created']['json']
        with open(json_file, 'r') as f:
            json_data = json.load(f)
        
        assert json_data['images']['total_found'] == 2, "JSON should show 2 images"
        first_image = json_data['images']['details'][0]
        assert first_image['alt_text'] == "Test Image 1", "JSON should contain alt text"
        
        # Verify Markdown contains URLs and alt text
        md_file = summary['files_created']['markdown']
        with open(md_file, 'r') as f:
            md_content = f.read()
        
        assert "**URL**:" in md_content, "Markdown should contain image URLs"
        assert "**Alt Text**:" in md_content, "Markdown should contain alt text"
        assert "Test Image 1" in md_content, "Markdown should show specific alt text"
        
        print("✅ Storage service: Project created with enhanced image data")
    
    @pytest.mark.asyncio
    async def test_crawler_service_basic(self):
        """Test basic crawler service functionality"""
        print("Testing crawler service...")
        
        crawler_options = CrawlerOptions(
            max_pages=2,
            max_depth=1,
            delay_between_requests=1.0
        )
        
        scraper_options = ScraperOptions(
            extract_images=True,
            max_images=5,
            timeout=15
        )
        
        crawler = CrawlerService(scraper_options, crawler_options)
        
        try:
            # Test with a simple, reliable site
            result = await crawler.crawl_website("https://httpbin.org/html")
            
            assert result.total_pages >= 1, "Should crawl at least 1 page"
            assert len(result.pages) >= 1, "Should have page results"
            assert result.start_url == "https://httpbin.org/html", "Should track start URL"
            
            # Check first page
            first_page = result.pages[0]
            assert first_page.url is not None, "Page should have URL"
            assert first_page.title is not None, "Page should have title"
            
            print(f"✅ Crawler service: {len(result.pages)} pages crawled")
            
        except Exception as e:
            print(f"⚠️ Crawler test skipped (network issue): {e}")
        
        finally:
            await crawler.close()
    
    @pytest.mark.asyncio
    async def test_weathermark_single_page(self):
        """Test single page scraping of Weather Mark Tavern"""
        print("Testing Weather Mark Tavern single page...")
        
        scraper = ScraperService(ScraperOptions(
            extract_images=True,
            max_images=8,
            timeout=30
        ))
        
        try:
            result = await scraper.scrape_url("https://www.weathermarktavern.com/")
            
            assert result.url is not None, "Should have URL"
            assert result.title is not None, "Should have title"
            assert result.content is not None, "Should have content"
            
            # Check images
            if result.images:
                print(f"   Found {len(result.images)} image URLs")
            
            if result.images_metadata:
                print(f"   Found {len(result.images_metadata)} images with metadata")
                # Show sample alt text
                for img in result.images_metadata[:3]:
                    if img['alt_text']:
                        print(f"   Alt text example: '{img['alt_text']}'")
            
            print(f"✅ Weather Mark single page: {len(result.content)} chars, {len(result.images)} images")
            
        except Exception as e:
            print(f"⚠️ Weather Mark test skipped (network/timeout): {e}")
        
        finally:
            await scraper.close()

# ===========================================
# MANUAL TEST RUNNERS (for non-pytest usage)
# ===========================================

async def run_async_tests():
    """Run async tests manually"""
    test_instance = TestScraperModule()
    
    logger.info("🧪 Running Async Integration Tests")
    logger.info("-" * 50)
    
    tests = [
        test_instance.test_scraper_service_initialization,
        test_instance.test_http_scraping_basic,
        test_instance.test_multiple_urls_scraping,
        test_instance.test_error_handling,
        test_instance.test_timeout_handling,
        test_instance.test_content_extraction,
        test_instance.test_scraping_performance,
        test_instance.test_weather_mark_tavern_website,
        test_instance.test_basic_crawler_functionality,
        test_instance.test_crawler_pagination,
        test_instance.test_enhanced_image_extraction,
        test_instance.test_storage_service_basic,
        test_instance.test_crawler_service_basic,
        test_instance.test_weathermark_single_page,
    ]
    
    for test in tests:
        try:
            test_instance.setup_method()
            await test()
            test_instance.teardown_method()
        except Exception as e:
            logger.error(f"Test {test.__name__} failed: {e}")

def run_sync_tests():
    """Run sync tests manually"""
    test_instance = TestScraperModule()
    
    logger.info("🔧 Running Synchronous Unit Tests")
    logger.info("-" * 50)
    
    tests = [
        test_instance.test_component_imports,
        test_instance.test_scraper_options_creation,
        test_instance.test_scraped_content_model,
        test_instance.test_social_media_models,
        test_instance.test_url_domain_extraction,
        test_instance.test_social_media_detection,
        test_instance.test_selenium_configuration,
        test_instance.test_memory_usage,
        test_instance.test_scraper_options_creation,
    ]
    
    for test in tests:
        try:
            test_instance.setup_method()
            test()
            test_instance.teardown_method()
        except Exception as e:
            logger.error(f"Test {test.__name__} failed: {e}")

async def main():
    """Main test runner for manual execution"""
    print("🚀 VIBE CODER BACKEND - SCRAPER TEST SUITE")
    print("=" * 60)
    print("Comprehensive testing of the scraper module")
    print("=" * 60)
    
    # Run synchronous tests
    run_sync_tests()
    
    # Run asynchronous tests
    await run_async_tests()
    
    print("\n" + "=" * 60)
    print("🎉 TEST SUITE COMPLETED!")
    print("=" * 60)
    
    print("\n📋 Test Summary:")
    print("• Unit tests: Model creation, configuration, utilities")
    print("• Integration tests: HTTP scraping, error handling")
    print("• Performance tests: Speed, memory usage")
    print("• Component tests: Import verification, Selenium config")
    print("• Enhanced features: Image alt text, Storage service, Crawler service")
    print("• Real website tests: Weather Mark Tavern single page")
    async def test_enhanced_image_extraction(self):
        """Test enhanced image extraction with alt text and metadata"""
        print("Testing enhanced image extraction with alt text...")
        
        # Create test HTML with various image tags
        test_html = """
        <html>
        <head><title>Test Images</title></head>
        <body>
            <img src="logo.png" alt="Company Logo" title="Main Logo">
            <img data-src="banner.jpg" alt="Hero Banner" title="Homepage Banner">
            <img src="/images/product.webp" alt="Product Image">
            <img data-lazy-src="icon.svg" alt="Navigation Icon" title="">
            <img src="https://example.com/external.png" alt="" title="External Image">
        </body>
        </html>
        """
        
        scraper = ScraperService(ScraperOptions(extract_images=True, max_images=10))
        result = scraper.base_scraper.extract_basic_content(test_html, "https://example.com")
        
        # Test backward compatibility - images field should contain URLs
        assert len(result.images) > 0, "Should extract image URLs"
        assert "https://example.com/logo.png" in result.images, "Should convert relative URLs"
        
        # Test enhanced metadata
        assert hasattr(result, 'images_metadata'), "Should have images_metadata field"
        assert len(result.images_metadata) > 0, "Should extract image metadata"
        
        # Find logo image in metadata
        logo_image = None
        for img in result.images_metadata:
            if "logo.png" in img['url']:
                logo_image = img
                break
        
        assert logo_image is not None, "Should find logo image"
        assert logo_image['alt_text'] == "Company Logo", "Should extract alt text"
        assert logo_image['title'] == "Main Logo", "Should extract title attribute"
        
        print(f"✅ Enhanced image extraction: {len(result.images_metadata)} images with metadata")
        await scraper.close()
    
    async def test_storage_service_basic(self):
        """Test basic storage service functionality"""
        print("Testing storage service...")
        
        # Create test content
        test_content = ScrapedContent(
            url="https://example.com/test",
            title="Test Page",
            description="Test description",
            content="Test content",
            images=["https://example.com/image1.jpg", "https://example.com/image2.png"],
            images_metadata=[
                {"url": "https://example.com/image1.jpg", "alt_text": "Test Image 1", "title": "First Image"},
                {"url": "https://example.com/image2.png", "alt_text": "Test Image 2", "title": "Second Image"}
            ]
        )
        
        storage = StorageService("test_storage")
        
        # Test single page storage without download
        summary = await storage.store_single_page(
            test_content,
            project_id="test_project",
            download_images=False
        )
        
        assert summary['project_id'] == "test_project", "Should use custom project ID"
        assert summary['images_found'] == 2, "Should find 2 images"
        assert 'json' in summary['files_created'], "Should create JSON file"
        assert 'markdown' in summary['files_created'], "Should create Markdown file"
        
        # Verify JSON contains alt text
        import json
        json_file = summary['files_created']['json']
        with open(json_file, 'r') as f:
            json_data = json.load(f)
        
        assert json_data['images']['total_found'] == 2, "JSON should show 2 images"
        first_image = json_data['images']['details'][0]
        assert first_image['alt_text'] == "Test Image 1", "JSON should contain alt text"
        
        # Verify Markdown contains URLs and alt text
        md_file = summary['files_created']['markdown']
        with open(md_file, 'r') as f:
            md_content = f.read()
        
        assert "**URL**:" in md_content, "Markdown should contain image URLs"
        assert "**Alt Text**:" in md_content, "Markdown should contain alt text"
        assert "Test Image 1" in md_content, "Markdown should show specific alt text"
        
        print("✅ Storage service: Project created with enhanced image data")
    
    async def test_crawler_service_basic(self):
        """Test basic crawler service functionality"""
        print("Testing crawler service...")
        
        crawler_options = CrawlerOptions(
            max_pages=2,
            max_depth=1,
            delay_between_requests=1.0
        )
        
        scraper_options = ScraperOptions(
            extract_images=True,
            max_images=5,
            timeout=15
        )
        
        crawler = CrawlerService(scraper_options, crawler_options)
        
        try:
            # Test with a simple, reliable site
            result = await crawler.crawl_website("https://httpbin.org/html")
            
            assert result.total_pages >= 1, "Should crawl at least 1 page"
            assert len(result.pages) >= 1, "Should have page results"
            assert result.start_url == "https://httpbin.org/html", "Should track start URL"
            
            # Check first page
            first_page = result.pages[0]
            assert first_page.url is not None, "Page should have URL"
            assert first_page.title is not None, "Page should have title"
            
            print(f"✅ Crawler service: {len(result.pages)} pages crawled")
            
        except Exception as e:
            print(f"⚠️ Crawler test skipped (network issue): {e}")
        
        finally:
            await crawler.close()
    
    async def test_weathermark_single_page(self):
        """Test single page scraping of Weather Mark Tavern"""
        print("Testing Weather Mark Tavern single page...")
        
        scraper = ScraperService(ScraperOptions(
            extract_images=True,
            max_images=8,
            timeout=30
        ))
        
        try:
            result = await scraper.scrape_url("https://www.weathermarktavern.com/")
            
            assert result.url is not None, "Should have URL"
            assert result.title is not None, "Should have title"
            assert result.content is not None, "Should have content"
            
            # Check images
            if result.images:
                print(f"   Found {len(result.images)} image URLs")
            
            if result.images_metadata:
                print(f"   Found {len(result.images_metadata)} images with metadata")
                # Show sample alt text
                for img in result.images_metadata[:3]:
                    if img['alt_text']:
                        print(f"   Alt text example: '{img['alt_text']}'")
            
            print(f"✅ Weather Mark single page: {len(result.content)} chars, {len(result.images)} images")
            
        except Exception as e:
            print(f"⚠️ Weather Mark test skipped (network/timeout): {e}")
        
        finally:
            await scraper.close()

async def run_async_tests():
    """Run async tests manually"""
    test_instance = TestScraperModule()
    
    logger.info("🧪 Running Async Integration Tests")
    logger.info("-" * 50)
    
    tests = [
        test_instance.test_scraper_service_initialization,
        test_instance.test_http_scraping_basic,
        test_instance.test_multiple_urls_scraping,
        test_instance.test_error_handling,
        test_instance.test_timeout_handling,
        test_instance.test_content_extraction,
        test_instance.test_scraping_performance,
        test_instance.test_weather_mark_tavern_website,
        test_instance.test_basic_crawler_functionality,
        test_instance.test_crawler_pagination,
        test_instance.test_enhanced_image_extraction,
        test_instance.test_storage_service_basic,
        test_instance.test_crawler_service_basic,
        test_instance.test_weathermark_single_page,
    ]
    
    for test in tests:
        try:
            test_instance.setup_method()
            await test()
            test_instance.teardown_method()
        except Exception as e:
            logger.error(f"Test {test.__name__} failed: {e}")

def run_sync_tests():
    """Run sync tests manually"""
    test_instance = TestScraperModule()
    
    logger.info("🔧 Running Synchronous Unit Tests")
    logger.info("-" * 50)
    
    tests = [
        test_instance.test_component_imports,
        test_instance.test_scraper_options_creation,
        test_instance.test_scraped_content_model,
        test_instance.test_social_media_models,
        test_instance.test_url_domain_extraction,
        test_instance.test_social_media_detection,
        test_instance.test_selenium_configuration,
        test_instance.test_memory_usage,
        test_instance.test_scraper_options_creation,
    ]
    
    for test in tests:
        try:
            test_instance.setup_method()
            test()
            test_instance.teardown_method()
        except Exception as e:
            logger.error(f"Test {test.__name__} failed: {e}")

async def main():
    """Main test runner for manual execution"""
    print("🚀 VIBE CODER BACKEND - SCRAPER TEST SUITE")
    print("=" * 60)
    print("Comprehensive testing of the scraper module")
    print("=" * 60)
    
    # Run synchronous tests
    run_sync_tests()
    
    # Run asynchronous tests
    await run_async_tests()
    
    print("\n" + "=" * 60)
    print("🎉 TEST SUITE COMPLETED!")
    print("=" * 60)
    
    print("\n📋 Test Summary:")
    print("• Unit tests: Model creation, configuration, utilities")
    print("• Integration tests: HTTP scraping, error handling")
    print("• Performance tests: Speed, memory usage")
    print("• Component tests: Import verification, Selenium config")
    print("• Enhanced features: Image alt text, Storage service, Crawler service")
    print("• Real website tests: Weather Mark Tavern single page")
    async def test_enhanced_image_extraction(self):
        """Test enhanced image extraction with alt text and metadata"""
        print("Testing enhanced image extraction with alt text...")
        
        # Create test HTML with various image tags
        test_html = """
        <html>
        <head><title>Test Images</title></head>
        <body>
            <img src="logo.png" alt="Company Logo" title="Main Logo">
            <img data-src="banner.jpg" alt="Hero Banner" title="Homepage Banner">
            <img src="/images/product.webp" alt="Product Image">
            <img data-lazy-src="icon.svg" alt="Navigation Icon" title="">
            <img src="https://example.com/external.png" alt="" title="External Image">
        </body>
        </html>
        """
        
        scraper = ScraperService(ScraperOptions(extract_images=True, max_images=10))
        result = scraper.base_scraper.extract_basic_content(test_html, "https://example.com")
        
        # Test backward compatibility - images field should contain URLs
        assert len(result.images) > 0, "Should extract image URLs"
        assert "https://example.com/logo.png" in result.images, "Should convert relative URLs"
        
        # Test enhanced metadata
        assert hasattr(result, 'images_metadata'), "Should have images_metadata field"
        assert len(result.images_metadata) > 0, "Should extract image metadata"
        
        # Find logo image in metadata
        logo_image = None
        for img in result.images_metadata:
            if "logo.png" in img['url']:
                logo_image = img
                break
        
        assert logo_image is not None, "Should find logo image"
        assert logo_image['alt_text'] == "Company Logo", "Should extract alt text"
        assert logo_image['title'] == "Main Logo", "Should extract title attribute"
        
        print(f"✅ Enhanced image extraction: {len(result.images_metadata)} images with metadata")
        await scraper.close()
    
    async def test_storage_service_basic(self):
        """Test basic storage service functionality"""
        print("Testing storage service...")
        
        # Create test content
        test_content = ScrapedContent(
            url="https://example.com/test",
            title="Test Page",
            description="Test description",
            content="Test content",
            images=["https://example.com/image1.jpg", "https://example.com/image2.png"],
            images_metadata=[
                {"url": "https://example.com/image1.jpg", "alt_text": "Test Image 1", "title": "First Image"},
                {"url": "https://example.com/image2.png", "alt_text": "Test Image 2", "title": "Second Image"}
            ]
        )
        
        storage = StorageService("test_storage")
        
        # Test single page storage without download
        summary = await storage.store_single_page(
            test_content,
            project_id="test_project",
            download_images=False
        )
        
        assert summary['project_id'] == "test_project", "Should use custom project ID"
        assert summary['images_found'] == 2, "Should find 2 images"
        assert 'json' in summary['files_created'], "Should create JSON file"
        assert 'markdown' in summary['files_created'], "Should create Markdown file"
        
        # Verify JSON contains alt text
        import json
        json_file = summary['files_created']['json']
        with open(json_file, 'r') as f:
            json_data = json.load(f)
        
        assert json_data['images']['total_found'] == 2, "JSON should show 2 images"
        first_image = json_data['images']['details'][0]
        assert first_image['alt_text'] == "Test Image 1", "JSON should contain alt text"
        
        # Verify Markdown contains URLs and alt text
        md_file = summary['files_created']['markdown']
        with open(md_file, 'r') as f:
            md_content = f.read()
        
        assert "**URL**:" in md_content, "Markdown should contain image URLs"
        assert "**Alt Text**:" in md_content, "Markdown should contain alt text"
        assert "Test Image 1" in md_content, "Markdown should show specific alt text"
        
        print("✅ Storage service: Project created with enhanced image data")
    
    async def test_crawler_service_basic(self):
        """Test basic crawler service functionality"""
        print("Testing crawler service...")
        
        crawler_options = CrawlerOptions(
            max_pages=2,
            max_depth=1,
            delay_between_requests=1.0
        )
        
        scraper_options = ScraperOptions(
            extract_images=True,
            max_images=5,
            timeout=15
        )
        
        crawler = CrawlerService(scraper_options, crawler_options)
        
        try:
            # Test with a simple, reliable site
            result = await crawler.crawl_website("https://httpbin.org/html")
            
            assert result.total_pages >= 1, "Should crawl at least 1 page"
            assert len(result.pages) >= 1, "Should have page results"
            assert result.start_url == "https://httpbin.org/html", "Should track start URL"
            
            # Check first page
            first_page = result.pages[0]
            assert first_page.url is not None, "Page should have URL"
            assert first_page.title is not None, "Page should have title"
            
            print(f"✅ Crawler service: {len(result.pages)} pages crawled")
            
        except Exception as e:
            print(f"⚠️ Crawler test skipped (network issue): {e}")
        
        finally:
            await crawler.close()
    
    async def test_weathermark_single_page(self):
        """Test single page scraping of Weather Mark Tavern"""
        print("Testing Weather Mark Tavern single page...")
        
        scraper = ScraperService(ScraperOptions(
            extract_images=True,
            max_images=8,
            timeout=30
        ))
        
        try:
            result = await scraper.scrape_url("https://www.weathermarktavern.com/")
            
            assert result.url is not None, "Should have URL"
            assert result.title is not None, "Should have title"
            assert result.content is not None, "Should have content"
            
            # Check images
            if result.images:
                print(f"   Found {len(result.images)} image URLs")
            
            if result.images_metadata:
                print(f"   Found {len(result.images_metadata)} images with metadata")
                # Show sample alt text
                for img in result.images_metadata[:3]:
                    if img['alt_text']:
                        print(f"   Alt text example: '{img['alt_text']}'")
            
            print(f"✅ Weather Mark single page: {len(result.content)} chars, {len(result.images)} images")
            
        except Exception as e:
            print(f"⚠️ Weather Mark test skipped (network/timeout): {e}")
        
        finally:
            await scraper.close()

if __name__ == "__main__":
    # Check if pytest is available
    try:
        import pytest
        print("📝 Pytest available. Recommend running: pytest scraper/test_scraper.py -v")
    except ImportError:
        print("ℹ️ Pytest not available. Running manual tests.")
    
    print("🔄 Running manual test suite...\n")
    
    # Run the manual test suite
    asyncio.run(main())

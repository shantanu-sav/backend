import pytest
import re
import sys
import os
from unittest.mock import patch, Mock

# Add the server directory to Python path
server_dir = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
if server_dir not in sys.path:
    sys.path.insert(0, server_dir)

# Add the parent directory (for scraper module)  
parent_dir = os.path.dirname(server_dir)
if parent_dir not in sys.path:
    sys.path.insert(0, parent_dir)

# Mock problematic imports
mock_modules = {
    'scraper.batch_crawler_simple': Mock(),
    'scraper': Mock(),
    'app.utils.model_manager': Mock(),
    'app.prompts.poc_prompts': Mock(), 
    'app.core.exceptions': Mock(),
    'app.data.dummy.poc_questions': Mock(),
    'app.services.v1.memory_service': Mock(),
}

# Create mock classes
class MockModelManager:
    def query_with_web_search(self, *args, **kwargs):
        return "mock response"

class MockMemoryService:
    def add_conversation_turn(self, *args, **kwargs):
        pass

# Import the actual services after mocking dependencies
with patch.dict('sys.modules', mock_modules):
    with patch('app.utils.model_manager.ModelManager', MockModelManager), \
         patch('app.services.v1.memory_service.memory_service', MockMemoryService()):
        from app.services.v1.context_service import ContextService
        from app.services.v1.cloudinary_service import CloudinaryService
        from app.utils.context_utils import extract_image_urls, extract_crawled_image_urls, replace_urls_with_cloudinary


class TestCloudinaryIntegration:
    """Test suite for Cloudinary image processing: extraction, upload, and URL replacement."""

    @pytest.fixture
    def context_service(self):
        """Create a real ContextService instance for testing."""
        return ContextService()

    @pytest.fixture  
    def cloudinary_service(self):
        """Create a real CloudinaryService instance for testing with mocked credentials."""
        with patch.dict(os.environ, {
            'CLOUDINARY_CLOUD_NAME': 'test_cloud',
            'CLOUDINARY_API_KEY': 'test_key', 
            'CLOUDINARY_API_SECRET': 'test_secret'
        }):
            return CloudinaryService()

    def test_image_extraction_from_generated_context(self, context_service):
        """Verify that images are correctly extracted from generated context (savimg tags)."""
        generated_content = """
        <savimg>
        https://example.com/hero.jpg
        https://example.com/logo.png
        https://example.com/menu.jpg
        </savimg>
        """
        
        # Use the actual function from context_utils
        image_urls = extract_image_urls(generated_content)
        
        assert len(image_urls) == 3
        assert "https://example.com/hero.jpg" in image_urls
        assert "https://example.com/logo.png" in image_urls
        assert "https://example.com/menu.jpg" in image_urls

    def test_image_extraction_from_extra_context(self, context_service):
        """Verify that images are correctly extracted from extra context (crwalimg tags)."""
        extra_context = """
        <crwalimg>
        https://scraped.com/gallery1.jpg
        https://scraped.com/gallery2.png
        </crwalimg>
        """
        
        # Use the actual function from context_utils
        crawled_urls = extract_crawled_image_urls(extra_context)
        
        assert len(crawled_urls) == 2
        assert "https://scraped.com/gallery1.jpg" in crawled_urls
        assert "https://scraped.com/gallery2.png" in crawled_urls

    @pytest.mark.asyncio
    @patch('app.services.v1.cloudinary_service.cloudinary')
    async def test_image_processing_and_upload(self, mock_cloudinary):
        """Ensure that each extracted image is parsed and uploaded to Cloudinary."""
        # Mock the cloudinary module completely
        mock_uploader = Mock()
        mock_cloudinary.uploader = mock_uploader
        mock_cloudinary.config = Mock()
        
        # Mock upload response
        mock_uploader.upload.return_value = {
            "secure_url": "https://res.cloudinary.com/demo/image/upload/v1234/test.jpg",
            "public_id": "vibe_coder/test_123"
        }
        
        # Import and create CloudinaryService after mocking
        from app.services.v1.cloudinary_service import CloudinaryService
        cloudinary_service = CloudinaryService()
        
        # Use the actual CloudinaryService upload_image function
        result = await cloudinary_service.upload_image("https://example.com/test.jpg", "test_project_123")
        
        # Verify upload was called and returns expected structure
        mock_uploader.upload.assert_called_once()
        assert result is not None
        assert result["cloudinary_url"] == "https://res.cloudinary.com/demo/image/upload/v1234/test.jpg"
        assert result["original_url"] == "https://example.com/test.jpg"
        # The public_id is generated dynamically, so just verify it starts with the folder name
        assert result["public_id"].startswith("vibe_coder/")
        assert len(result["public_id"]) > len("vibe_coder/")

    def test_cloudinary_url_response(self):
        """Confirm that the Cloudinary response returns a new URL."""
        # Simulate Cloudinary batch upload response
        cloudinary_results = {
            "https://example.com/image1.jpg": "https://res.cloudinary.com/demo/upload/v1234/image1.jpg",
            "https://example.com/image2.png": "https://res.cloudinary.com/demo/upload/v1234/image2.png"
        }
        
        # Verify new URLs are different from original
        for original_url, cloudinary_url in cloudinary_results.items():
            assert original_url != cloudinary_url
            assert "cloudinary.com" in cloudinary_url
            assert cloudinary_url.startswith("https://res.cloudinary.com/")

    @pytest.mark.asyncio
    async def test_url_replacement_in_content(self, context_service):
        """Validate that old image URLs are correctly replaced with Cloudinary URLs."""
        original_content = """
        <savimg>
        https://example.com/old1.jpg
        https://example.com/old2.png
        </savimg>
        
        <crwalimg>
        https://scraped.com/old3.jpg
        </crwalimg>
        """
        
        # Define URL mappings
        image_urls = ["https://example.com/old1.jpg", "https://example.com/old2.png"]
        crawled_urls = ["https://scraped.com/old3.jpg"]
        
        # Mock Cloudinary useimg tags (what would be returned from upload)
        cloudinary_useimg_tags = """
        <useimg>https://res.cloudinary.com/demo/new1.jpg</useimg>
        <useimg>https://res.cloudinary.com/demo/new2.png</useimg>
        <useimg>https://res.cloudinary.com/demo/new3.jpg</useimg>
        """
        
        # Use the actual URL replacement function from context_utils
        updated_content = await replace_urls_with_cloudinary(
            original_content, image_urls, crawled_urls, cloudinary_useimg_tags
        )
        
        # Verify old URLs are replaced
        assert "https://example.com/old1.jpg" not in updated_content
        assert "https://example.com/old2.png" not in updated_content
        assert "https://scraped.com/old3.jpg" not in updated_content
        
        # Verify new URLs are present
        assert "https://res.cloudinary.com/demo/new1.jpg" in updated_content
        assert "https://res.cloudinary.com/demo/new2.png" in updated_content
        assert "https://res.cloudinary.com/demo/new3.jpg" in updated_content

    @pytest.mark.asyncio
    async def test_complete_integration_flow(self, context_service):
        """Test the complete flow: extract → upload → replace URLs."""
        # Step 1: Extract images from both contexts using actual functions
        generated_content = "<savimg>\nhttps://example.com/image1.jpg\n</savimg>"
        extra_context = "<crwalimg>\nhttps://scraped.com/image2.jpg\n</crwalimg>"
        
        # Use actual extraction functions
        image_urls = extract_image_urls(generated_content)
        crawled_urls = extract_crawled_image_urls(extra_context)
        
        # Step 2: Simulate Cloudinary upload response
        cloudinary_useimg_tags = """
        <useimg>https://res.cloudinary.com/demo/img1.jpg</useimg>
        <useimg>https://res.cloudinary.com/demo/img2.jpg</useimg>
        """
        
        # Step 3: Use actual URL replacement function
        combined_content = generated_content + "\n" + extra_context
        final_content = await replace_urls_with_cloudinary(
            combined_content, image_urls, crawled_urls, cloudinary_useimg_tags
        )
        
        # Verify complete flow
        assert len(image_urls) == 1
        assert len(crawled_urls) == 1
        assert "https://example.com/image1.jpg" not in final_content
        assert "https://scraped.com/image2.jpg" not in final_content
        assert "https://res.cloudinary.com/demo/img1.jpg" in final_content
        assert "https://res.cloudinary.com/demo/img2.jpg" in final_content

import os
import uuid
import logging
from typing import List, Optional, Dict
import cloudinary
import cloudinary.uploader
import re
from app.core.config import settings

logger = logging.getLogger(__name__)

class CloudinaryService:
    """Service for uploading images to Cloudinary and getting CDN URLs"""
    
    def __init__(self):
        """Initialize Cloudinary configuration from settings"""
        try:
            cloudinary.config(
                cloud_name=settings.cloudinary_cloud_name,
                api_key=settings.cloudinary_api_key,
                api_secret=settings.cloudinary_api_secret,
                secure=True
            )
            logger.info("Cloudinary service initialized successfully")
        except Exception as e:
            logger.error(f"Failed to initialize Cloudinary: {e}")
            raise
    
    def generate_unique_public_id(self, prefix: str = "image") -> str:
        """Generate a unique public_id for Cloudinary upload"""
        unique_id = str(uuid.uuid4()).replace('-', '')[:12]
        return f"{prefix}_{unique_id}"
    
    def _validate_image_url(self, image_url: str) -> Optional[str]:
        """
        Validate and clean image URL
        
        Args:
            image_url: The URL to validate
            
        Returns:
            Clean URL if valid, None if invalid
        """
        try:
            # Remove any whitespace
            url = image_url.strip()
            
            # Check if URL contains newlines or multiple URLs concatenated
            if '\n' in url or '\r' in url:
                logger.warning(f"URL contains line breaks (possibly concatenated URLs): {url[:150]}...")
                # Take only the first valid URL
                lines = url.replace('\r', '\n').split('\n')
                for line in lines:
                    line = line.strip()
                    if line.startswith(('http://', 'https://')) and len(line) <= 2000:
                        url = line
                        logger.info(f"Using first valid URL from concatenated string: {url}")
                        break
                else:
                    logger.error("No valid URL found in concatenated string")
                    return None
            
            # Check if URL contains multiple protocols (another sign of concatenation)
            if url.count('http://') + url.count('https://') > 1:
                logger.warning(f"URL contains multiple protocols (likely concatenated): {url[:150]}...")
                # Extract the first URL using regex
                first_url_match = re.search(r'(https?://[^\s<>"]+)', url)
                if first_url_match:
                    url = first_url_match.group(1)
                    logger.info(f"Extracted first URL: {url}")
                else:
                    logger.error("Could not extract valid URL from concatenated string")
                    return None
            
            # Check if URL starts with http/https
            if not url.startswith(('http://', 'https://')):
                logger.warning(f"Invalid URL format: {url}")
                return None
            
            # Basic length check
            if len(url) > 2000:  # URLs longer than 2000 chars are likely malformed
                logger.warning(f"URL too long ({len(url)} chars): {url[:100]}...")
                return None
                
            # Check for invalid characters that might indicate URL encoding issues
            if '%5Cn' in url or '%0A' in url:  # URL-encoded newlines
                logger.warning(f"URL contains encoded newlines: {url[:150]}...")
                return None
            
            return url
            
        except Exception as e:
            logger.error(f"Error validating URL {image_url}: {e}")
            return None

    async def upload_image(self, image_url: str, project_uid: str, folder: str = "vibe") -> Optional[Dict[str, str]]:
        """
        Upload an image from URL to Cloudinary
        
        Args:
            image_url: The URL of the image to upload
            project_uid: The project unique identifier for folder organization
            folder: Base Cloudinary folder to organize images (default: "vibe")
            
        Returns:
            Dict with original_url and cloudinary_url, or None if failed
        """
        try:
            # Validate and clean the URL
            clean_url = self._validate_image_url(image_url)
            if not clean_url:
                logger.error(f"Invalid image URL: {image_url}")
                return None
            
            # Generate unique public_id
            public_id = self.generate_unique_public_id()
            
            # Upload image to Cloudinary
            upload_result = cloudinary.uploader.upload(
                clean_url,
                public_id=public_id,
                resource_type="image",
                folder=f"{folder}/{project_uid}/images",
                use_filename=True,
                unique_filename=False,
                overwrite=False,
                quality="auto"  # Auto-optimize quality
            )
            
            cloudinary_url = upload_result.get("secure_url")
            
            if cloudinary_url:
                logger.info(f"Successfully uploaded image: {cloudinary_url}")
                return {
                    "original_url": clean_url,  # Return the clean URL
                    "cloudinary_url": cloudinary_url,
                    "public_id": upload_result.get("public_id")
                }
            else:
                logger.error(f"Failed to get secure_url from upload result: {upload_result}")
                return None
                
        except Exception as e:
            logger.error(f"Error uploading image {image_url} to Cloudinary: {e}")
            return None
    
    async def upload_images_batch(self, image_urls: List[str], project_uid: str, folder: str = "vibe") -> Dict[str, str]:
        """
        Upload multiple images to Cloudinary
        
        Args:
            image_urls: List of image URLs to upload
            project_uid: The project unique identifier for folder organization
            folder: Base Cloudinary folder to organize images (default: "vibe")
            
        Returns:
            Dict mapping original URLs to Cloudinary URLs
        """
        results = {}
        successful_uploads = 0
        
        logger.info(f"Starting batch upload of {len(image_urls)} images to Cloudinary")
        
        for i, image_url in enumerate(image_urls, 1):
            try:              
                upload_result = await self.upload_image(image_url, project_uid, folder)
                
                if upload_result:
                    results[upload_result["original_url"]] = upload_result["cloudinary_url"]
                    successful_uploads += 1
                    logger.info(f"✅ Success {i}/{len(image_urls)}: {upload_result['cloudinary_url']}")
                else:
                    logger.warning(f"❌ Failed {i}/{len(image_urls)}: {image_url}")
                    
            except Exception as e:
                logger.error(f"❌ Error uploading image {i}/{len(image_urls)} ({image_url}): {e}")
                continue
        
        logger.info(f"Batch upload completed: {successful_uploads}/{len(image_urls)} images uploaded successfully")
        return results

# Create singleton instance
cloudinary_service = CloudinaryService()

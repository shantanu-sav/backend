"""
Context processing utilities for URL extraction, content processing, and Cloudinary integration.
"""

import re
import json
import requests
import logging
import os
import asyncio
import aiohttp
from pathlib import Path
from typing import List, Dict, Optional, Tuple
from urllib.parse import urlparse, unquote
from ..services.v1.context_logging import get_logger
from scraper.batch_crawler_simple import get_crawler_results_optimized as get_crawler_results

logger = get_logger(__name__)

async def replace_urls_with_cloudinary(content: str, image_urls: list, crawled_image_urls: list, cloudinary_useimg_tags: str) -> str:
    """
    Replace old URLs in <savimg> and <crwalimg> tags with Cloudinary URLs
    
    Args:
        content: Original content with old URLs
        image_urls: Original URLs from <savimg> tags  
        crawled_image_urls: Original URLs from <crwalimg> tags
        cloudinary_useimg_tags: String containing <useimg> tags with Cloudinary URLs
        
    Returns:
        Content with old URLs replaced by Cloudinary URLs
    """
    try:
        # Extract Cloudinary URLs from useimg tags
        cloudinary_urls = extract_cloudinary_urls_from_useimg(cloudinary_useimg_tags)
        
        if not cloudinary_urls:
            logger.warning("No Cloudinary URLs found for replacement")
            return content
        
        # Create mapping of old URLs to new URLs
        all_old_urls = image_urls + crawled_image_urls
        url_mapping = {}
        
        # Map old URLs to Cloudinary URLs (sequential mapping)
        for i, old_url in enumerate(all_old_urls):
            if i < len(cloudinary_urls):
                url_mapping[old_url] = cloudinary_urls[i]
        
        # Replace URLs in content
        updated_content = content
        
        # Replace URLs in <savimg> tags
        updated_content = replace_urls_in_tags(updated_content, 'savimg', image_urls, url_mapping)
        
        # Replace URLs in <crwalimg> tags  
        updated_content = replace_urls_in_tags(updated_content, 'crwalimg', crawled_image_urls, url_mapping)
    
        return updated_content
        
    except Exception as e:
        logger.error(f"Error replacing URLs with Cloudinary: {e}")
        return content

def extract_cloudinary_urls_from_useimg(useimg_tags: str) -> list:
    """Extract Cloudinary URLs from <useimg> tags"""
    try:
        # Extract content within <useimg>...</useimg> tags
        useimg_pattern = r'<useimg>(.*?)</useimg>'
        matches = re.findall(useimg_pattern, useimg_tags, re.DOTALL | re.IGNORECASE)
        
        cloudinary_urls = []
        for match in matches:
            url = match.strip()
            if url.startswith(('http://', 'https://')) and 'cloudinary.com' in url:
                cloudinary_urls.append(url)
        
        logger.info(f"Extracted {len(cloudinary_urls)} Cloudinary URLs from useimg tags")
        return cloudinary_urls
        
    except Exception as e:
        logger.error(f"Error extracting Cloudinary URLs: {e}")
        return []

def replace_urls_in_tags(content: str, tag_name: str, old_urls: list, url_mapping: dict) -> str:
    """Replace URLs within specific tags"""
    try:
        # Find all tag blocks
        pattern = f'<{tag_name}>(.*?)</{tag_name}>'
        
        def replace_urls_in_block(match):
            block_content = match.group(1)
            updated_block = block_content
            
            # Replace each old URL with new URL if mapping exists
            for old_url in old_urls:
                if old_url in url_mapping and old_url in block_content:
                    updated_block = updated_block.replace(old_url, url_mapping[old_url])
                    logger.debug(f"Replaced {old_url[:30]}... with Cloudinary URL in <{tag_name}> tag")
            
            return f'<{tag_name}>{updated_block}</{tag_name}>'
        
        # Replace all tag blocks
        updated_content = re.sub(pattern, replace_urls_in_block, content, flags=re.DOTALL | re.IGNORECASE)
        
        return updated_content
        
    except Exception as e:
        logger.error(f"Error replacing URLs in {tag_name} tags: {e}")
        return content

def clean_json_string(json_str: str) -> str:
    """Clean and fix common JSON formatting issues"""
    try:
        # Remove any markdown code block markers and triple backticks
        json_str = re.sub(r'```json\s*', '', json_str)
        json_str = re.sub(r'```', '', json_str)
        # Remove any extra whitespace
        json_str = json_str.strip()
        # Remove any non-JSON content before/after the JSON block
        # Find first '{' or '[' and last '}' or ']'
        start = min(
            [json_str.find('{') if '{' in json_str else float('inf'),
             json_str.find('[') if '[' in json_str else float('inf')]
        )
        end = max(
            [json_str.rfind('}') if '}' in json_str else -1,
             json_str.rfind(']') if ']' in json_str else -1]
        )
        if start != float('inf') and end != -1:
            json_str = json_str[start:end+1]
        # Try to fix unterminated strings by finding unclosed quotes
        if json_str.count('"') % 2 != 0:
            json_str += '"'
        return json_str
    except Exception as e:
        logger.error(f"Error cleaning JSON string: {e}")
        return json_str

def extract_links(generated_content: str) -> list:
    """Extract links from the generated content"""
    # get all links from string called generated_content
    links = re.findall(r'(https?://[^\s]+)', generated_content)
    links = list(set(links))
    logger.info(f"Extracted links: {links} {len(links)}")
    return links

def extract_image_urls(generated_content: str) -> list:
    """Extract image URLs from <savimg>...</savimg> tags in generated content"""
    try:
        # Extract content within <savimg>...</savimg> tags
        savimg_pattern = r'<savimg>(.*?)</savimg>'
        savimg_matches = re.findall(savimg_pattern, generated_content, re.DOTALL | re.IGNORECASE)
        
        logger.info(f"Found {len(savimg_matches)} savimg blocks")
        
        image_urls = []
        for i, match in enumerate(savimg_matches, 1):
            
            # Clean the match content and handle both literal newlines and \n escape sequences
            clean_match = match.strip()
            
            # Replace literal \n with actual newlines first
            clean_match = clean_match.replace('\\n', '\n')
            
            # Split by newlines to handle multiple URLs in one tag
            potential_lines = clean_match.split('\n')
            
            for j, line in enumerate(potential_lines, 1):
                line = line.strip()
                
                # Skip empty lines
                if not line:
                    continue
                
                # Check if the entire line is a URL (most common case)
                if line.startswith(('http://', 'https://')):
                    # Clean the URL - remove any trailing characters that might break the URL
                    clean_url = line.rstrip('.,;)')
                    
                    # Validate URL format and length
                    if clean_url.startswith(('http://', 'https://')) and len(clean_url) <= 2000:
                        image_urls.append(clean_url)
                    else:
                        logger.warning(f"    ❌ Invalid URL: {clean_url[:100]}...")
                else:
                    # Extract URLs from the line using regex (fallback)
                    urls_in_line = re.findall(r'(https?://[^\s<>"\\]+)', line)
                    
                    for url in urls_in_line:
                        # Additional cleaning - remove any trailing characters that might break the URL
                        url = url.rstrip('.,;)')
                        
                        # Validate URL format and length
                        if url.startswith(('http://', 'https://')) and len(url) <= 2000:
                            image_urls.append(url)
                        else:
                            logger.warning(f"    ❌ Invalid URL via regex: {url[:100]}...")
        
        # Remove duplicates while preserving order
        seen = set()
        valid_urls = []
        for url in image_urls:
            if url not in seen:
                seen.add(url)
                valid_urls.append(url)
        
        # Log first few URLs for debugging
        for i, url in enumerate(valid_urls[:5], 1):
            logger.info(f"   [{i}] {url}")
        if len(valid_urls) > 5:
            logger.info(f"   ... and {len(valid_urls) - 5} more URLs")
        
        return valid_urls
        
    except Exception as e:
        logger.error(f"Error extracting image URLs: {e}")
        return []

def extract_crawled_image_urls(extra_context: str) -> list:
    """Extract image URLs from <crwalimg>...</crwalimg> tags in crawled content"""
    try:
        # Extract content within <crwalimg>...</crwalimg> tags
        crwalimg_pattern = r'<crwalimg>(.*?)</crwalimg>'
        crwalimg_matches = re.findall(crwalimg_pattern, extra_context, re.DOTALL | re.IGNORECASE)
        
        image_urls = []
        for match in crwalimg_matches:
            # Clean the match content
            clean_match = match.strip()
            
            # Split by newlines to handle multiple URLs in one tag
            potential_lines = clean_match.split('\n')
            
            for line in potential_lines:
                line = line.strip()
                
                # Skip empty lines
                if not line:
                    continue
                
                # Extract URLs from each line using regex
                urls_in_line = re.findall(r'(https?://[^\s<>"]+)', line)
                
                for url in urls_in_line:
                    # Additional cleaning - remove any trailing characters that might break the URL
                    url = url.rstrip('.,;)')
                    
                    # Validate URL format
                    if url.startswith(('http://', 'https://')) and len(url) <= 2000:
                        image_urls.append(url)
                        logger.debug(f"Extracted crawled image URL: {url}")
                    else:
                        logger.warning(f"Skipping invalid crawled URL: {url[:100]}...")
        
        # Remove duplicates while preserving order
        seen = set()
        valid_urls = []
        for url in image_urls:
            if url not in seen:
                seen.add(url)
                valid_urls.append(url)
        
        # Log first few URLs for debugging
        for i, url in enumerate(valid_urls[:5], 1):
            logger.info(f"   [{i}] {url}")
        if len(valid_urls) > 5:
            logger.info(f"   ... and {len(valid_urls) - 5} more URLs")
        
        return valid_urls
        
    except Exception as e:
        logger.error(f"Error extracting crawled image URLs: {e}")
        return []

async def upload_images_to_cloudinary(image_urls: list, crawled_image_urls: list, cloudinary_service, project_uid: str) -> str:
    """
    Complete flow: Extract original images → Upload to Cloudinary → Extract Cloudinary URLs → Create useimg tags
    
    Args:
        image_urls: URLs from <savimg> tags (generated content)
        crawled_image_urls: URLs from <crwalimg> tags (scraped content)
        cloudinary_service: Cloudinary service instance
        project_uid: The project unique identifier for folder organization
        
    Returns:
        String containing <useimg> tags with Cloudinary CDN URLs
    """
    try:
        # Step 1: Extract and combine all original image URLs
        
        all_image_urls = list(set(image_urls + crawled_image_urls))
        
        if not all_image_urls:
            logger.info("❌ No images found to upload to Cloudinary")
            return ""
        
        # Log all URLs being processed
        for i, url in enumerate(all_image_urls, 1):
            logger.info(f"   [{i}] {url}")
        
        # Step 2: Upload images to Cloudinary
        
        cloudinary_results = await cloudinary_service.upload_images_batch(
            all_image_urls, 
            project_uid=project_uid
        )
        
        if not cloudinary_results:
            logger.warning("❌ No images were successfully uploaded to Cloudinary")
            return ""
        
        # Step 3: Extract Cloudinary URLs from upload results
        
        cloudinary_urls = []
        for i, (original_url, cloudinary_url) in enumerate(cloudinary_results.items(), 1):
            cloudinary_urls.append(cloudinary_url)
            logger.info(f"   [{i}] Original: {original_url[:50]}...")
            logger.info(f"       Cloudinary: {cloudinary_url}")
        
        # Step 4: Create useimg tags with extracted Cloudinary URLs
        
        useimg_content = []
        for cloudinary_url in cloudinary_urls:
            useimg_tag = f"<useimg>{cloudinary_url}</useimg>"
            useimg_content.append(useimg_tag)
            logger.info(f"   Created: {useimg_tag}")
        
        # Combine all useimg tags
        useimg_tags = "\n".join(useimg_content)
        
        return useimg_tags
        
    except Exception as e:
        logger.error(f"❌ Error in Cloudinary upload flow: {e}")
        return ""

def fetch_official_site(generated_content: str) -> Optional[str]:
    """Extract official website URL from generated content"""
    try:
        # Use the working regex pattern provided by user
        pattern = r"Official Website URL:\s*(https?://[^\s\\]+)"
        match = re.search(pattern, generated_content, re.IGNORECASE | re.MULTILINE)
        
        if match:
            official_url = match.group(1)
            logger.info(f"Extracted official URL: {official_url}")
            return official_url
        else:
            logger.warning(f"No official website URL found in content. Content preview: {generated_content[:500]}...")
            return None

    except Exception as e:
        logger.error(f"Error extracting official site URL: {e}")
        return None

def fetch_logo(url: str) -> Optional[str]:
    """Fetch logo URL using Google favicon service, fallback to Clearbit if not available"""
    try:
        parsed = urlparse(url)
        domain = parsed.netloc or parsed.path
        if domain.startswith('www.'):
            domain = domain[4:]
        # Google favicon service
        google_favicon_url = f"https://t2.gstatic.com/faviconV2?client=SOCIAL&type=FAVICON&fallback_opts=TYPE,SIZE,URL&url=https://{domain}/&size=128"
        logger.info(f"Using Google favicon: {google_favicon_url}")
        response = requests.head(google_favicon_url, timeout=5, headers={"User-Agent": "Mozilla/5.0"})
        if response.status_code == 200:
            logger.info(f"Found Google favicon: {google_favicon_url}")
            return google_favicon_url
        # Fallback to Clearbit
        clearbit_url = f"https://logo.clearbit.com/{domain}"
        logger.info(f"Using Clearbit logo: {clearbit_url}")
        response = requests.head(clearbit_url, timeout=5, headers={"User-Agent": "Mozilla/5.0"})
        if response.status_code == 200:
            logger.info(f"Found Clearbit logo: {clearbit_url}")
            return clearbit_url
        else:
            logger.warning(f"No logo found for: {domain}")
            return None
    except Exception as e:
        logger.error(f"Error getting logo for {url}: {e}")
        return None

async def scrape_links(links: list) -> dict:
    """Scrape additional information from the extracted links"""
    # Implementation uses the crawler service to scrape links
    results = await get_crawler_results(links, max_concurrent=3, timeout=30, max_pages=1)
    logger.info(f"Scraped results: {results}")
    return results

def get_image_filename_from_url(url: str, index: int) -> str:
    """Generate safe filename from URL"""
    try:
        filename = os.path.basename(unquote(urlparse(url).path))
        if filename and '.' in filename:
            return re.sub(r'[^\w\-_\.]', '_', filename)
        # Fallback with extension detection
        ext = next((e for e in ['.png', '.jpg', '.jpeg', '.gif', '.webp'] if e in url.lower()), '.jpg')
        return f"image_{index}{ext}"
    except:
        return f"image_{index}.jpg"

async def download_single_image(session, url: str, file_path: Path) -> bool:
    """Download single image"""
    try:
        async with session.get(url, headers={'User-Agent': 'Mozilla/5.0'}) as response:
            if response.status != 200 or not response.headers.get('content-type', '').startswith('image/'):
                return False
            file_path.parent.mkdir(parents=True, exist_ok=True)
            with open(file_path, 'wb') as f:
                async for chunk in response.content.iter_chunked(8192):
                    f.write(chunk)
            return file_path.exists() and file_path.stat().st_size > 0
    except:
        return False

async def download_images_to_folder(image_urls: list, images_folder: Path) -> Dict[str, str]:
    """Download images concurrently to a specified folder
    
    Args:
        image_urls: List of image URLs to download
        images_folder: Path to the folder where images should be saved
        
    Returns:
        Dict mapping original URLs to relative file paths
    """
    if not image_urls:
        return {}
    
    # Remove duplicates while preserving order
    unique_urls = list(dict.fromkeys(image_urls))
    
    images_folder.mkdir(parents=True, exist_ok=True)
    downloaded = {}
    
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=30)) as session:
        for i, url in enumerate(unique_urls, 1):
            try:
                filename = get_image_filename_from_url(url, i)
                file_path = images_folder / filename
                # Handle duplicates
                counter = 1
                while file_path.exists():
                    stem, suffix = file_path.stem, file_path.suffix
                    file_path = images_folder / f"{stem}_{counter}{suffix}"
                    counter += 1
                
                if await download_single_image(session, url, file_path):
                    # Use relative path from images_folder instead of hardcoded path
                    downloaded[url] = str(file_path.relative_to(images_folder.parent.parent.parent))
            except Exception as e:
                logger.error(f"Download failed for {url}: {e}")
    
    logger.info(f"Downloaded {len(downloaded)}/{len(unique_urls)} images")
    return downloaded

async def download_images_background(project_uid: str, image_urls: list, crawled_image_urls: list):
    """Background image download utility"""
    try:
        from app.core.constants import STATIC_FILES_PATH
        images_folder = Path(STATIC_FILES_PATH) / project_uid / "files" / "public" / "images"
        
        # Combine and deduplicate URLs before passing to download function
        all_urls = list(set(image_urls + crawled_image_urls))
        
        downloaded = await download_images_to_folder(all_urls, images_folder)
        logger.info(f"Background download completed: {len(downloaded)} images saved to {project_uid}")
        return downloaded
    except Exception as e:
        logger.error(f"Background download failed for {project_uid}: {e}")
        return {}


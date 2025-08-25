#!/usr/bin/env python3
"""
Enhanced storage service for persistent data storage with project organization.
Supports JSON and Markdown formats, image downloading with metadata.
"""

import asyncio
import json
import re
import hashlib
from pathlib import Path
from datetime import datetime
from typing import Dict, List, Optional, Tuple
from urllib.parse import urlparse, urljoin
from dataclasses import asdict

import aiohttp
import aiofiles
from bs4 import BeautifulSoup

from .models import ScrapedContent
from .crawler_service import CrawlResult


class ImageData:
    """Enhanced image data with metadata"""
    
    def __init__(self, url: str, alt_text: str = "", title: str = "", local_path: str = ""):
        self.url = url
        self.alt_text = alt_text
        self.title = title
        self.local_path = local_path
        self.filename = ""
        self.size_bytes = 0
        self.download_success = False


class StorageService:
    """Enhanced storage service with project organization and multiple formats"""
    
    def __init__(self, base_storage_dir: str = "scraped_projects"):
        self.base_storage_dir = Path(base_storage_dir)
        self.base_storage_dir.mkdir(exist_ok=True)
    
    def _generate_project_id(self, start_url: str, custom_id: str = None) -> str:
        """Generate a unique project ID based on URL and timestamp"""
        if custom_id:
            return self._sanitize_filename(custom_id)
        
        # Extract domain and create readable ID
        parsed = urlparse(start_url)
        domain = parsed.netloc.replace('www.', '')
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        
        return f"{self._sanitize_filename(domain)}_{timestamp}"
    
    def _sanitize_filename(self, filename: str) -> str:
        """Sanitize filename for filesystem compatibility"""
        # Replace unsafe characters
        sanitized = re.sub(r'[^\w\-_.]', '_', filename)
        # Remove multiple underscores
        sanitized = re.sub(r'_+', '_', sanitized)
        # Remove leading/trailing underscores
        return sanitized.strip('_')
    
    def _create_project_structure(self, project_id: str) -> Dict[str, Path]:
        """Create project directory structure"""
        project_dir = self.base_storage_dir / project_id
        
        structure = {
            'project': project_dir,
            'json': project_dir / 'json',
            'markdown': project_dir / 'markdown', 
            'images': project_dir / 'images',
            'metadata': project_dir / 'metadata',
            'assets': project_dir / 'assets'
        }
        
        # Create all directories
        for dir_path in structure.values():
            dir_path.mkdir(parents=True, exist_ok=True)
        
        return structure
    
    def _extract_images_with_metadata(self, html_content: str, base_url: str) -> List[ImageData]:
        """Extract images with alt text, title, and other metadata"""
        if not html_content:
            return []
        
        soup = BeautifulSoup(html_content, 'html.parser')
        images = []
        
        # Find all img tags
        img_tags = soup.find_all('img')
        
        for img in img_tags:
            # Get image URL
            img_url = img.get('src') or img.get('data-src') or img.get('data-lazy-src')
            if not img_url:
                continue
            
            # Convert relative URLs to absolute
            if img_url.startswith('//'):
                img_url = 'https:' + img_url
            elif img_url.startswith('/'):
                img_url = urljoin(base_url, img_url)
            elif not img_url.startswith(('http://', 'https://')):
                img_url = urljoin(base_url, img_url)
            
            # Extract metadata
            alt_text = img.get('alt', '').strip()
            title = img.get('title', '').strip()
            
            image_data = ImageData(
                url=img_url,
                alt_text=alt_text,
                title=title
            )
            
            images.append(image_data)
        
        return images
    
    def _extract_images_from_scraped_content(self, content: ScrapedContent) -> List[ImageData]:
        """Convert scraped content image metadata to ImageData objects"""
        images = []
        
        # Use the new images_metadata if available, otherwise fall back to images URLs
        if content.images_metadata:
            for img_meta in content.images_metadata:
                image_data = ImageData(
                    url=img_meta['url'],
                    alt_text=img_meta.get('alt_text', ''),
                    title=img_meta.get('title', '')
                )
                images.append(image_data)
        else:
            # Fallback for backward compatibility
            for img_url in content.images:
                image_data = ImageData(
                    url=img_url,
                    alt_text="",
                    title=""
                )
                images.append(image_data)
        
        return images
    
    async def _download_image(self, image_data: ImageData, images_dir: Path, index: int) -> ImageData:
        """Download an image and update metadata"""
        try:
            async with aiohttp.ClientSession() as session:
                async with session.get(
                    image_data.url, 
                    timeout=aiohttp.ClientTimeout(total=15)
                ) as response:
                    
                    if response.status == 200:
                        content = await response.read()
                        
                        # Determine file extension
                        content_type = response.headers.get('content-type', '')
                        if 'jpeg' in content_type or 'jpg' in content_type:
                            ext = '.jpg'
                        elif 'png' in content_type:
                            ext = '.png'
                        elif 'gif' in content_type:
                            ext = '.gif'
                        elif 'webp' in content_type:
                            ext = '.webp'
                        else:
                            # Try to get extension from URL
                            url_ext = Path(image_data.url).suffix
                            ext = url_ext if url_ext in ['.jpg', '.jpeg', '.png', '.gif', '.webp'] else '.jpg'
                        
                        # Create filename
                        filename = f"image_{index:03d}{ext}"
                        file_path = images_dir / filename
                        
                        # Save image
                        async with aiofiles.open(file_path, 'wb') as f:
                            await f.write(content)
                        
                        # Update image data
                        image_data.local_path = str(file_path)
                        image_data.filename = filename
                        image_data.size_bytes = len(content)
                        image_data.download_success = True
                        
                        return image_data
        
        except Exception as e:
            print(f"Failed to download image {image_data.url}: {e}")
        
        return image_data
    
    def _generate_page_id(self, url: str, index: int = 0) -> str:
        """Generate a unique page ID"""
        parsed = urlparse(url)
        
        # Create a readable page identifier
        path = parsed.path.strip('/')
        if not path:
            path = 'index'
        
        # Sanitize path
        path = self._sanitize_filename(path.replace('/', '_'))
        
        # Add index if provided
        if index > 0:
            return f"page_{index:03d}_{path}"
        else:
            return path if path != 'index' else 'homepage'
    
    def _content_to_json(self, content: ScrapedContent, images: List[ImageData]) -> dict:
        """Convert scraped content to JSON format"""
        
        # Convert images to serializable format
        images_data = []
        for img in images:
            images_data.append({
                'url': img.url,
                'alt_text': img.alt_text,
                'title': img.title,
                'local_path': img.local_path,
                'filename': img.filename,
                'size_bytes': img.size_bytes,
                'download_success': img.download_success
            })
        
        return {
            'page_info': {
                'url': content.url,
                'title': content.title,
                'description': content.description,
                'scraped_at': content.scraped_at.isoformat()
            },
            'content': {
                'text': content.content,
                'word_count': len(content.content.split()) if content.content else 0,
                'char_count': len(content.content) if content.content else 0
            },
            'images': {
                'total_found': len(images),
                'total_downloaded': sum(1 for img in images if img.download_success),
                'details': images_data
            },
            'metadata': content.metadata,
            'social_data': self._serialize_social_data(content.social_data) if content.social_data else None
        }
    
    def _content_to_markdown(self, content: ScrapedContent, images: List[ImageData], page_id: str) -> str:
        """Convert scraped content to Markdown format"""
        
        md_lines = []
        
        # Header
        md_lines.append(f"# {content.title or 'Untitled Page'}")
        md_lines.append("")
        
        # Metadata
        md_lines.append("## Page Information")
        md_lines.append("")
        md_lines.append(f"- **URL**: {content.url}")
        md_lines.append(f"- **Scraped At**: {content.scraped_at.strftime('%Y-%m-%d %H:%M:%S')}")
        if content.description:
            md_lines.append(f"- **Description**: {content.description}")
        md_lines.append("")
        
        # Content
        if content.content:
            md_lines.append("## Content")
            md_lines.append("")
            md_lines.append(content.content)
            md_lines.append("")
        
        # Images
        if images:
            md_lines.append("## Images")
            md_lines.append("")
            md_lines.append(f"Found {len(images)} images on this page:")
            md_lines.append("")
            
            for i, img in enumerate(images, 1):
                md_lines.append(f"### Image {i}")
                md_lines.append("")
                
                # Always show the image URL
                md_lines.append(f"**URL**: {img.url}")
                
                if img.download_success and img.local_path:
                    # Use relative path for markdown with alt text
                    relative_path = f"../images/{img.filename}"
                    alt_text = img.alt_text or f"Image {i}"
                    md_lines.append(f"**Local Image**: ![{alt_text}]({relative_path})")
                
                if img.alt_text:
                    md_lines.append(f"**Alt Text**: {img.alt_text}")
                if img.title:
                    md_lines.append(f"**Title**: {img.title}")
                if img.download_success:
                    md_lines.append(f"**Local File**: {img.filename} ({img.size_bytes:,} bytes)")
                else:
                    md_lines.append("**Download Status**: Failed")
                
                md_lines.append("")
        
        # Metadata
        if content.metadata:
            md_lines.append("## Metadata")
            md_lines.append("")
            for key, value in content.metadata.items():
                md_lines.append(f"- **{key}**: {value}")
            md_lines.append("")
        
        return "\n".join(md_lines)
    
    def _serialize_social_data(self, social_data) -> dict:
        """Convert social data to serializable format"""
        if not social_data:
            return None
        
        return {
            'platform': social_data.platform,
            'username': social_data.username,
            'followers': social_data.followers,
            'profile_image': social_data.profile_image,
            'bio': social_data.bio,
            'posts': [
                {
                    'id': post.id,
                    'content': post.content,
                    'images': post.images,
                    'likes': post.likes,
                    'comments': post.comments,
                    'shares': post.shares,
                    'created_at': post.created_at.isoformat() if post.created_at else None
                }
                for post in social_data.posts
            ]
        }
    
    async def store_single_page(
        self, 
        content: ScrapedContent, 
        project_id: str = None,
        download_images: bool = True,
        page_index: int = 0
    ) -> dict:
        """Store a single scraped page with all data"""
        
        # Generate project ID if not provided
        if not project_id:
            project_id = self._generate_project_id(content.url)
        
        # Create project structure
        dirs = self._create_project_structure(project_id)
        
        # Generate page ID
        page_id = self._generate_page_id(content.url, page_index)
        
        print(f"💾 Storing page: {content.title or 'Untitled'}")
        print(f"📁 Project: {project_id}")
        print(f"📄 Page ID: {page_id}")
        
        # Extract images with metadata
        images = []
        if content.content:  # Use raw HTML if available, otherwise fall back to extracted content
            # For now, we'll work with the images URLs we have and try to enhance them
            images = self._extract_images_from_scraped_content(content)
        else:
            images = self._extract_images_from_scraped_content(content)
        
        # Download images if requested
        downloaded_count = 0
        if download_images and images:
            print(f"📸 Downloading {len(images)} images...")
            
            # Create page-specific images directory
            page_images_dir = dirs['images'] / page_id
            page_images_dir.mkdir(exist_ok=True)
            
            # Download images
            for i, image_data in enumerate(images):
                updated_image = await self._download_image(image_data, page_images_dir, i + 1)
                images[i] = updated_image
                if updated_image.download_success:
                    downloaded_count += 1
            
            print(f"✅ Downloaded {downloaded_count}/{len(images)} images")
        
        # Save JSON format
        json_data = self._content_to_json(content, images)
        json_file = dirs['json'] / f"{page_id}.json"
        
        async with aiofiles.open(json_file, 'w', encoding='utf-8') as f:
            await f.write(json.dumps(json_data, indent=2, ensure_ascii=False))
        
        # Save Markdown format
        markdown_content = self._content_to_markdown(content, images, page_id)
        markdown_file = dirs['markdown'] / f"{page_id}.md"
        
        async with aiofiles.open(markdown_file, 'w', encoding='utf-8') as f:
            await f.write(markdown_content)
        
        # Create page summary with content data for consolidated markdown
        summary = {
            'project_id': project_id,
            'page_id': page_id,
            'url': content.url,
            'title': content.title,
            'description': content.description,
            'scraped_at': content.scraped_at.isoformat() if hasattr(content.scraped_at, 'isoformat') else str(content.scraped_at),
            'content_length': len(content.content) if content.content else 0,
            'word_count': content.word_count,
            'char_count': content.char_count,
            'text': content.text,  # Include the actual text content
            'content': content.content,  # Include raw HTML content for structured conversion
            'metadata': content.metadata,  # Include page metadata
            'images_found': len(images),
            'images_downloaded': downloaded_count,
            'images_metadata': [  # Include enhanced image metadata
                {
                    'url': img.url,
                    'alt_text': img.alt_text,
                    'title': img.title,
                    'local_path': img.local_path,
                    'filename': img.filename,
                    'download_success': img.download_success
                } for img in images
            ],
            'files_created': {
                'json': str(json_file),
                'markdown': str(markdown_file),
                'images_dir': str(dirs['images'] / page_id) if images else None
            },
            'storage_directory': str(dirs['project'])
        }
        
        # Generate consolidated markdown for single page
        project_metadata = {
            'project_id': project_id,
            'start_url': content.url,
            'total_pages': 1,
            'total_images': len(images),
            'total_downloads': downloaded_count,
            'created_at': content.scraped_at.isoformat() if hasattr(content.scraped_at, 'isoformat') else str(content.scraped_at),
            'project_type': 'single_page'
        }
        
        # Create consolidated content for single page
        consolidated_content = self._generate_consolidated_markdown(project_metadata, [summary])
        consolidated_file = dirs['project'] / 'consolidated.md'
        
        async with aiofiles.open(consolidated_file, 'w', encoding='utf-8') as f:
            await f.write(consolidated_content)
        
        # Add consolidated file to summary
        summary['files_created']['consolidated'] = str(consolidated_file)
        
        print(f"✅ Page stored successfully (including consolidated.md)")
        
        return summary
    
    async def store_crawl_result(
        self, 
        crawl_result: CrawlResult, 
        project_id: str = None,
        download_images: bool = True
    ) -> dict:
        """Store a complete crawl result with all pages"""
        
        # Generate project ID if not provided
        if not project_id:
            project_id = self._generate_project_id(crawl_result.start_url)
        
        # Create project structure
        dirs = self._create_project_structure(project_id)
        
        print(f"🕷️ Storing crawl result")
        print(f"📁 Project: {project_id}")
        print(f"📄 Pages: {len(crawl_result.pages)}")
        
        # Store each page
        page_summaries = []
        total_images_found = 0
        total_images_downloaded = 0
        
        for i, page in enumerate(crawl_result.pages):
            page_summary = await self.store_single_page(
                page, 
                project_id, 
                download_images, 
                i + 1
            )
            
            page_summaries.append(page_summary)
            total_images_found += page_summary['images_found']
            total_images_downloaded += page_summary['images_downloaded']
        
        # Create project metadata
        project_metadata = {
            'project_info': {
                'project_id': project_id,
                'start_url': crawl_result.start_url,
                'created_at': datetime.now().isoformat(),
                'total_pages': len(crawl_result.pages),
                'crawl_depth': crawl_result.crawl_depth,
                'total_time': crawl_result.total_time
            },
            'statistics': {
                'successful_pages': len(crawl_result.pages),
                'failed_urls': crawl_result.failed_urls,
                'total_images_found': total_images_found,
                'total_images_downloaded': total_images_downloaded,
                'download_success_rate': (total_images_downloaded / total_images_found * 100) if total_images_found > 0 else 0
            },
            'pages': page_summaries
        }
        
        # Save project metadata
        metadata_file = dirs['metadata'] / f"{project_id}_project.json"
        async with aiofiles.open(metadata_file, 'w', encoding='utf-8') as f:
            await f.write(json.dumps(project_metadata, indent=2, ensure_ascii=False))
        
        # Create project README
        readme_content = self._generate_project_readme(project_metadata)
        readme_file = dirs['project'] / 'README.md'
        async with aiofiles.open(readme_file, 'w', encoding='utf-8') as f:
            await f.write(readme_content)
        
        # Create consolidated markdown with all content
        print(f"� Generating consolidated markdown...")
        consolidated_content = self._generate_consolidated_markdown(project_metadata, page_summaries)
        consolidated_file = dirs['project'] / 'consolidated.md'
        async with aiofiles.open(consolidated_file, 'w', encoding='utf-8') as f:
            await f.write(consolidated_content)
        
        print(f"�📊 Project metadata saved: {metadata_file}")
        print(f"📝 Project README created: {readme_file}")
        print(f"📋 Consolidated markdown created: {consolidated_file}")
        
        return project_metadata
    
    def _generate_project_readme(self, project_metadata: dict) -> str:
        """Generate a project README file"""
        
        project_info = project_metadata['project_info']
        stats = project_metadata['statistics']
        
        readme_lines = [
            f"# {project_info['project_id']}",
            "",
            f"Scraped website data from: **{project_info['start_url']}**",
            "",
            "## Project Information",
            "",
            f"- **Project ID**: {project_info['project_id']}",
            f"- **Start URL**: {project_info['start_url']}",
            f"- **Created**: {datetime.fromisoformat(project_info['created_at']).strftime('%Y-%m-%d %H:%M:%S')}",
            f"- **Total Pages**: {project_info['total_pages']}",
            f"- **Crawl Depth**: {project_info['crawl_depth']}",
            f"- **Total Time**: {project_info['total_time']:.2f} seconds",
            "",
            "## Statistics",
            "",
            f"- **Successful Pages**: {stats['successful_pages']}",
            f"- **Failed URLs**: {len(stats['failed_urls'])}",
            f"- **Images Found**: {stats['total_images_found']}",
            f"- **Images Downloaded**: {stats['total_images_downloaded']}",
            f"- **Download Success Rate**: {stats['download_success_rate']:.1f}%",
            "",
            "## Directory Structure",
            "",
            "```",
            f"{project_info['project_id']}/",
            "├── README.md              # This file",
            "├── json/                  # JSON data for each page",
            "├── markdown/              # Markdown files for each page", 
            "├── images/                # Downloaded images organized by page",
            "├── metadata/              # Project metadata and summaries",
            "└── assets/                # Additional assets",
            "```",
            "",
            "## Pages",
            ""
        ]
        
        # Add page list
        for i, page in enumerate(project_metadata['pages'], 1):
            readme_lines.extend([
                f"### {i}. {page['title'] or 'Untitled Page'}",
                "",
                f"- **URL**: {page['url']}",
                f"- **Page ID**: {page['page_id']}",
                f"- **Content**: {page['content_length']:,} characters",
                f"- **Images**: {page['images_found']} found, {page['images_downloaded']} downloaded",
                f"- **Files**: [JSON](json/{page['page_id']}.json) | [Markdown](markdown/{page['page_id']}.md)",
                ""
            ])
        
        if stats['failed_urls']:
            readme_lines.extend([
                "## Failed URLs",
                "",
                "The following URLs could not be scraped:",
                ""
            ])
            
            for url in stats['failed_urls']:
                readme_lines.append(f"- {url}")
            
            readme_lines.append("")
        
        readme_lines.extend([
            "## Usage",
            "",
            "- **View Content**: Open `.md` files in the `markdown/` directory",
            "- **Process Data**: Use `.json` files in the `json/` directory",
            "- **View Images**: Check the `images/` directory organized by page",
            "- **Project Info**: See `metadata/` for detailed project information",
            ""
        ])
        
        return "\n".join(readme_lines)
    
    def _generate_consolidated_markdown(self, project_metadata: dict, pages_data: List[dict]) -> str:
        """Generate a consolidated markdown file with all page content and images"""
        
        project_info = project_metadata['project_info']
        stats = project_metadata['statistics']
        
        # Start building the consolidated markdown
        md_lines = []
        
        # Add header
        md_lines.extend([
            f"# {project_info['project_id'].replace('_', ' ').title()}",
            "",
            f"**Source Website**: {project_info['start_url']}",
            f"**Generated**: {datetime.fromisoformat(project_info['created_at']).strftime('%Y-%m-%d %H:%M:%S')}",
            f"**Pages**: {project_info['total_pages']}",
            f"**Images**: {stats['total_images_found']} found, {stats['total_images_downloaded']} downloaded",
            f"**Crawl Time**: {project_info['total_time']:.2f} seconds",
            "",
            "---",
            ""
        ])
        
        # Add table of contents
        md_lines.append("## Table of Contents")
        md_lines.append("")
        
        # Create TOC entries
        for i, page_data in enumerate(pages_data, 1):
            title = page_data.get('title', f'Page {i}')
            # Create anchor from title
            anchor = title.lower().replace(' ', '-').replace('|', '').replace('&', 'and').replace('/', '-')
            anchor = ''.join(c for c in anchor if c.isalnum() or c == '-')
            
            md_lines.append(f"{i}. [{title}](#{anchor})")
        
        md_lines.extend(["", "---", ""])
        
        # Add full content for each page
        for i, page_data in enumerate(pages_data, 1):
            title = page_data.get('title', f'Page {i}')
            url = page_data.get('url', '')
            
            # Create anchor from title
            anchor = title.lower().replace(' ', '-').replace('|', '').replace('&', 'and').replace('/', '-')
            anchor = ''.join(c for c in anchor if c.isalnum() or c == '-')
            
            print(f"📝 Adding page {i}/{len(pages_data)} to consolidated markdown: {title}")
            
            # Add page header
            md_lines.extend([
                f"## {title}",
                "",
                f"**URL**: {url}",
                f"**Scraped**: {page_data.get('scraped_at', 'Unknown')}",
                ""
            ])
            
            # Add page description if available
            if page_data.get('description'):
                md_lines.extend([
                    f"**Description**: {page_data['description']}",
                    ""
                ])
            
            # Add content statistics
            word_count = page_data.get('word_count', 0)
            char_count = page_data.get('char_count', 0)
            image_count = page_data.get('images_found', 0)
            
            md_lines.extend([
                f"**Content**: {word_count:,} words, {char_count:,} characters, {image_count} images",
                ""
            ])
            
            # Add main content with preserved structure
            raw_content = page_data.get('content', '')
            text_content = page_data.get('text', '')
            
            if raw_content:
                # Convert HTML to structured Markdown preserving website layout
                print(f"🏗️ Converting HTML to structured markdown for: {title}")
                structured_content = self._html_to_structured_markdown(raw_content, page_data.get('url', ''))
                
                if structured_content:
                    md_lines.extend([
                        "### Content",
                        "",
                        structured_content,
                        ""
                    ])
                else:
                    # Fallback to plain text if structured conversion fails
                    if text_content:
                        md_lines.extend([
                            "### Content",
                            "",
                            text_content,
                            ""
                        ])
            elif text_content:
                # Use plain text if no HTML content available
                md_lines.extend([
                    "### Content",
                    "",
                    text_content,
                    ""
                ])
            
            # Add images with alt text and URLs
            if page_data.get('images_metadata'):
                md_lines.extend([
                    "### Images",
                    ""
                ])
                
                for j, img_meta in enumerate(page_data['images_metadata'], 1):
                    img_url = img_meta['url']
                    alt_text = img_meta.get('alt_text', '')
                    title_attr = img_meta.get('title', '')
                    local_path = img_meta.get('local_path', '')
                    
                    # Create image markdown with alt text
                    if alt_text:
                        md_lines.append(f"{j}. ![{alt_text}]({img_url})")
                        if title_attr and title_attr != alt_text:
                            md_lines.append(f"   - **Title**: {title_attr}")
                    else:
                        md_lines.append(f"{j}. ![Image {j}]({img_url})")
                    
                    # Add local path if available
                    if local_path:
                        md_lines.append(f"   - **Local**: {local_path}")
                    
                    md_lines.append("")
            
            # Add metadata if interesting
            metadata = page_data.get('metadata', {})
            if metadata:
                # Filter interesting metadata
                interesting_meta = {}
                for key, value in metadata.items():
                    if key in ['og:title', 'og:description', 'keywords', 'author'] and value:
                        interesting_meta[key] = value
                
                if interesting_meta:
                    md_lines.extend([
                        "### Page Metadata",
                        ""
                    ])
                    for key, value in interesting_meta.items():
                        md_lines.append(f"- **{key}**: {value}")
                    md_lines.append("")
            
            # Add separator between pages (except last)
            if i < len(pages_data):
                md_lines.extend(["---", ""])
        
        # Add footer
        md_lines.extend([
            "---",
            "",
            f"*Generated from {len(pages_data)} pages on {datetime.fromisoformat(project_info['created_at']).strftime('%Y-%m-%d %H:%M:%S')}*",
            f"*Source: {project_info['start_url']}*",
            "",
            "## File Structure",
            "",
            "- `README.md` - This overview file",
            "- `consolidated.md` - All content in single file",
            "- `json/` - Individual page data in JSON format",
            "- `markdown/` - Individual page content in Markdown format", 
            "- `images/` - Downloaded images organized by page",
            "- `metadata/` - Project metadata and statistics",
            ""
        ])
        
        return '\n'.join(md_lines)

    def _html_to_structured_markdown(self, html_content: str, base_url: str = "") -> str:
        """Convert HTML content to structured Markdown preserving website layout"""
        
        if not html_content:
            return ""
        
        try:
            from bs4 import BeautifulSoup, NavigableString
            import re
            
            soup = BeautifulSoup(html_content, 'html.parser')
            
            # Remove script, style, and navigation elements that don't add content value
            for tag in soup(['script', 'style', 'nav', 'header', 'footer', 'aside']):
                tag.decompose()
            
            # Convert to markdown-like structure
            md_lines = []
            
            def process_element(element, depth=0):
                """Recursively process HTML elements and convert to Markdown"""
                
                if isinstance(element, NavigableString):
                    text = str(element).strip()
                    if text:
                        return [text]
                    return []
                
                tag_name = element.name.lower() if element.name else ''
                result = []
                
                # Handle different HTML elements
                if tag_name in ['h1', 'h2', 'h3', 'h4', 'h5', 'h6']:
                    # Convert headings to Markdown headings
                    level = int(tag_name[1])
                    # Adjust heading level to avoid conflicts with page title
                    adjusted_level = min(level + 2, 6)  # Page title is h1, so start from h3
                    heading_text = element.get_text().strip()
                    if heading_text:
                        result.append('#' * adjusted_level + ' ' + heading_text)
                        result.append('')
                
                elif tag_name == 'p':
                    # Paragraphs
                    para_content = []
                    for child in element.children:
                        para_content.extend(process_element(child, depth))
                    
                    if para_content:
                        result.extend(para_content)
                        result.append('')
                
                elif tag_name in ['ul', 'ol']:
                    # Lists
                    for i, li in enumerate(element.find_all('li', recursive=False)):
                        li_text = li.get_text().strip()
                        if li_text:
                            if tag_name == 'ul':
                                result.append(f"- {li_text}")
                            else:
                                result.append(f"{i+1}. {li_text}")
                    result.append('')
                
                elif tag_name == 'blockquote':
                    # Blockquotes
                    quote_text = element.get_text().strip()
                    if quote_text:
                        for line in quote_text.split('\n'):
                            if line.strip():
                                result.append(f"> {line.strip()}")
                        result.append('')
                
                elif tag_name == 'a':
                    # Links
                    link_text = element.get_text().strip()
                    href = element.get('href', '')
                    
                    if href and link_text:
                        # Convert relative URLs to absolute if base_url provided
                        if href.startswith('/') and base_url:
                            href = urljoin(base_url, href)
                        
                        result.append(f"[{link_text}]({href})")
                    elif link_text:
                        result.append(link_text)
                
                elif tag_name == 'img':
                    # Images (handled separately in main content)
                    alt_text = element.get('alt', '')
                    src = element.get('src', '')
                    
                    if src:
                        if src.startswith('/') and base_url:
                            src = urljoin(base_url, src)
                        
                        if alt_text:
                            result.append(f"![{alt_text}]({src})")
                        else:
                            result.append(f"![Image]({src})")
                
                elif tag_name in ['strong', 'b']:
                    # Bold text
                    text = element.get_text().strip()
                    if text:
                        result.append(f"**{text}**")
                
                elif tag_name in ['em', 'i']:
                    # Italic text
                    text = element.get_text().strip()
                    if text:
                        result.append(f"*{text}*")
                
                elif tag_name == 'code':
                    # Inline code
                    text = element.get_text().strip()
                    if text:
                        result.append(f"`{text}`")
                
                elif tag_name == 'pre':
                    # Code blocks
                    code_text = element.get_text()
                    if code_text:
                        result.append('```')
                        result.append(code_text)
                        result.append('```')
                        result.append('')
                
                elif tag_name in ['div', 'section', 'article', 'main']:
                    # Block containers - process children
                    for child in element.children:
                        result.extend(process_element(child, depth + 1))
                
                elif tag_name == 'br':
                    # Line breaks
                    result.append('')
                
                elif tag_name == 'hr':
                    # Horizontal rules
                    result.append('---')
                    result.append('')
                
                elif tag_name in ['table']:
                    # Tables (simplified)
                    table_text = element.get_text().strip()
                    if table_text:
                        result.append('**Table Content:**')
                        result.append(table_text)
                        result.append('')
                
                else:
                    # For other elements, just get the text content and process children
                    for child in element.children:
                        result.extend(process_element(child, depth))
                
                return result
            
            # Process the entire soup
            for element in soup.children:
                md_lines.extend(process_element(element))
            
            # Clean up the result
            cleaned_lines = []
            prev_empty = False
            
            for line in md_lines:
                line = line.strip()
                
                # Avoid consecutive empty lines
                if not line:
                    if not prev_empty:
                        cleaned_lines.append('')
                    prev_empty = True
                else:
                    cleaned_lines.append(line)
                    prev_empty = False
            
            # Remove trailing empty lines
            while cleaned_lines and cleaned_lines[-1] == '':
                cleaned_lines.pop()
            
            return '\n'.join(cleaned_lines)
            
        except Exception as e:
            print(f"⚠️ Error converting HTML to structured markdown: {e}")
            # Fallback to plain text extraction
            soup = BeautifulSoup(html_content, 'html.parser')
            return soup.get_text().strip()

    def get_projects_list(self) -> List[dict]:
        """Get list of all stored projects"""
        projects = []
        
        for project_dir in self.base_storage_dir.iterdir():
            if project_dir.is_dir():
                metadata_file = project_dir / 'metadata' / f"{project_dir.name}_project.json"
                
                if metadata_file.exists():
                    try:
                        with open(metadata_file, 'r', encoding='utf-8') as f:
                            metadata = json.load(f)
                        
                        projects.append({
                            'project_id': project_dir.name,
                            'start_url': metadata['project_info']['start_url'],
                            'created_at': metadata['project_info']['created_at'],
                            'total_pages': metadata['project_info']['total_pages'],
                            'total_images': metadata['statistics']['total_images_found'],
                            'directory': str(project_dir)
                        })
                    except Exception as e:
                        print(f"Error reading project metadata for {project_dir.name}: {e}")
        
        # Sort by creation date (newest first)
        projects.sort(key=lambda x: x['created_at'], reverse=True)
        
        return projects

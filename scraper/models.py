from dataclasses import dataclass, field
from datetime import datetime
from typing import Optional, List, Dict, Any

@dataclass
class SocialPost:
    id: str
    content: str
    images: List[str] = field(default_factory=list)
    likes: Optional[int] = None
    comments: Optional[int] = None
    shares: Optional[int] = None
    created_at: Optional[datetime] = None

@dataclass
class SocialMediaData:
    platform: str
    username: Optional[str] = None
    followers: Optional[int] = None
    posts: List[SocialPost] = field(default_factory=list)
    profile_image: Optional[str] = None
    bio: Optional[str] = None

@dataclass
class ScrapedContent:
    url: str
    title: Optional[str] = None
    description: Optional[str] = None
    content: Optional[str] = None
    text: Optional[str] = None  # Extracted plain text content
    word_count: int = 0
    char_count: int = 0
    images: List[str] = field(default_factory=list)  # URLs only for backward compatibility
    images_metadata: List[Dict[str, str]] = field(default_factory=list)  # URLs with alt text
    links: List[Dict[str, str]] = field(default_factory=list)  # Links with text and URLs
    metadata: Dict[str, Any] = field(default_factory=dict)
    social_data: Optional[SocialMediaData] = None
    scraped_at: datetime = field(default_factory=datetime.now)

@dataclass
class ScraperOptions:
    timeout: int = 30
    user_agent: str = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"
    max_retries: int = 3
    wait_time: float = 1.0
    extract_images: bool = True
    max_images: int = 10
    use_proxy: bool = False
    proxy_url: Optional[str] = None

@dataclass 
class CrawlerOptions:
    """Configuration options for the crawler service"""
    max_pages: int = 50
    max_depth: int = 3
    delay_between_requests: float = 1.0
    follow_external_links: bool = False
    follow_pagination: bool = True
    allowed_domains: List[str] = field(default_factory=list)
    blocked_patterns: List[str] = field(default_factory=list)
    respect_robots_txt: bool = True

@dataclass
class BatchCrawlerOptions:
    """Configuration options for batch crawling"""
    max_concurrent: int = 5
    delay_between_batches: float = 1.0
    timeout_per_url: float = 300.0
    website_max_pages: int = 10
    website_max_depth: int = 2
    website_delay: float = 2.0
    social_max_posts: int = 20
    download_images: bool = True
    storage_base_dir: str = "batch_results"
    skip_duplicates: bool = True
    allowed_domains: List[str] = field(default_factory=list)
    blocked_domains: List[str] = field(default_factory=list)

@dataclass
class ImageData:
    """Image data structure for storage service"""
    url: str
    alt_text: str = ""
    title: str = ""
    downloaded_path: Optional[str] = None
    download_error: Optional[str] = None

@dataclass
class BatchResult:
    """Result of a batch crawling operation"""
    total_urls: int = 0
    successful_urls: int = 0
    failed_urls: List[str] = field(default_factory=list)
    total_time: float = 0.0
    results_directory: Optional[str] = None
    summary_file: Optional[str] = None

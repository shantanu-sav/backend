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

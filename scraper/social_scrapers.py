import re
import json
from urllib.parse import urlparse
from bs4 import BeautifulSoup
from typing import Optional

from .base_scraper import BaseScraper
from .models import ScrapedContent, SocialMediaData

class TwitterScraper(BaseScraper):
    def scrape_twitter_profile(self, url: str) -> ScrapedContent:
        """Scrape Twitter profile"""
        html = self.scrape_with_selenium(url)
        soup = BeautifulSoup(html, 'html.parser')
        
        username = self._extract_username_from_url(url)
        profile_data = self._extract_twitter_profile_data(soup)
        
        social_data = SocialMediaData(
            platform="twitter",
            username=username,
            **profile_data
        )
        
        return ScrapedContent(
            url=url,
            title=f"Twitter - {username}",
            social_data=social_data
        )

    def _extract_username_from_url(self, url: str) -> str:
        """Extract username from Twitter URL"""
        path = urlparse(url).path
        username = path.strip('/').split('/')[0]
        return username.replace('@', '')

    def _extract_twitter_profile_data(self, soup: BeautifulSoup) -> dict:
        """Extract Twitter profile data"""
        data = {}
        
        try:
            # Bio
            bio_element = soup.find('div', {'data-testid': 'UserDescription'})
            if bio_element:
                data['bio'] = bio_element.get_text().strip()
            
            # Followers count
            followers_element = soup.find('a', href=re.compile(r'/followers'))
            if followers_element:
                followers_text = followers_element.get_text()
                data['followers'] = self._parse_count(followers_text)
                
        except Exception as e:
            self.logger.warning(f"Error extracting Twitter data: {e}")
        
        return data

    def _parse_count(self, count_text: str) -> Optional[int]:
        """Parse follower/following counts"""
        if not count_text:
            return None
        
        count_text = count_text.lower().replace(',', '')
        
        if 'k' in count_text:
            return int(float(count_text.replace('k', '')) * 1000)
        elif 'm' in count_text:
            return int(float(count_text.replace('m', '')) * 1000000)
        else:
            try:
                return int(count_text)
            except ValueError:
                return None

class InstagramScraper(BaseScraper):
    def scrape_instagram_profile(self, url: str) -> ScrapedContent:
        """Scrape Instagram profile"""
        html = self.scrape_with_selenium(url)
        soup = BeautifulSoup(html, 'html.parser')
        
        username = self._extract_username_from_url(url)
        profile_data = self._extract_instagram_profile_data(soup)
        
        social_data = SocialMediaData(
            platform="instagram",
            username=username,
            **profile_data
        )
        
        return ScrapedContent(
            url=url,
            title=f"Instagram - {username}",
            social_data=social_data
        )

    def _extract_username_from_url(self, url: str) -> str:
        """Extract username from Instagram URL"""
        path = urlparse(url).path
        parts = path.strip('/').split('/')
        return parts[0] if parts else ""

    def _extract_instagram_profile_data(self, soup: BeautifulSoup) -> dict:
        """Extract Instagram profile data"""
        data = {}
        
        try:
            script_tags = soup.find_all('script', type='application/ld+json')
            for script in script_tags:
                try:
                    json_data = json.loads(script.string)
                    if isinstance(json_data, dict) and 'author' in json_data:
                        author = json_data['author']
                        if 'name' in author:
                            data['username'] = author['name']
                        if 'description' in author:
                            data['bio'] = author['description']
                except json.JSONDecodeError:
                    continue
                    
        except Exception as e:
            self.logger.warning(f"Error extracting Instagram data: {e}")
        
        return data

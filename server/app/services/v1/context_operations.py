"""
Context Operations - Checkpoint operations and helper methods for context generation.
Separates business logic from the main ContextService for better organization.
"""

import re
import json
import logging
import requests
from urllib.parse import urlparse
from app.utils.model_manager import ModelManager
from app.prompts.v1.fallback_business_prompt import fallback_business_prompt
from app.core.exceptions import AppException
from app.utils.context_utils import scrape_links
from scraper.batch_crawler_simple import get_crawler_results_optimized as get_crawler_results

logger = logging.getLogger(__name__)


class ContextOperations:
    """
    Handles all checkpoint operations and helper methods for context generation.
    Each operation method can be retried independently.
    """
    
    def __init__(self, model_manager: ModelManager = None):
        """
        Initialize context operations.
        
        Args:
            model_manager: ModelManager instance (optional, will create if not provided)
        """
        self.model_manager = model_manager or ModelManager()
    
    # ============================================================================
    # CHECKPOINT OPERATION METHODS - Wrapped with retry logic
    # ============================================================================
    
    async def web_search_operation(self, formatted_prompt: str, user_prompt: str) -> str:
        """
        Web search operation - can be retried on failure.
        Data is in memory (formatted_prompt, user_prompt), so retry uses same inputs.
        
        Args:
            formatted_prompt: Formatted prompt for the model
            user_prompt: Original user prompt for fallback
            
        Returns:
            Generated content from web search
            
        Raises:
            AppException: If OpenAI provider not available for fallback
        """
        generated_content = self.model_manager.query_model(
            prompt=formatted_prompt,
            model_type="openai"
        )
        logger.info(f"Web Search Prompt: {formatted_prompt[:200]}...")
        logger.info(f"Generated Content: {generated_content[:500]}...")

        # Check if no business data was found
        if (("No official data available online" in generated_content or 
            "no business found" in generated_content.lower()) and
            len(generated_content.strip()) < 50):
            
            logger.info("No business data found, calling OpenAI provider with fallback prompt")
            
            formatted_fallback_prompt = fallback_business_prompt.format(user_prompt=user_prompt)
            
            # Use OpenAI provider directly
            openai_provider = self.model_manager.providers.get("openai")
            if openai_provider and openai_provider.is_available():
                generated_content = openai_provider.generate(formatted_fallback_prompt)
                logger.info(f"Fallback Generated Content: {generated_content[:500]}...")
            else:
                logger.error("OpenAI provider not available for fallback")
                raise AppException(
                    500, 
                    "OpenAI provider not available for fallback", 
                    "OPENAI_PROVIDER_ERROR"
                )

        return generated_content
    
    async def scraping_operation(self, links_to_scrape: list) -> dict:
        """
        Scraping operation - can be retried on failure.
        Data is in memory (links_to_scrape), so retry uses same inputs.
        
        Args:
            links_to_scrape: List of URLs to scrape
            
        Returns:
            Dictionary with scraped content
        """
        if links_to_scrape:
            logger.info(f"Scraping {len(links_to_scrape)} links...")
            extra_context = await scrape_links(links_to_scrape)
            logger.info(f"Extra Context: {len(str(extra_context))} characters scraped")
            return extra_context
        else:
            logger.info("No links to scrape")
            return {}
    
    async def generate_questions_operation(self, formatted_question_prompt: str) -> dict:
        """
        Questions generation operation - can be retried on failure.
        Data is in memory (formatted_question_prompt), so retry uses same inputs.
        
        Args:
            formatted_question_prompt: Formatted prompt for question generation
            
        Returns:
            Parsed questions dictionary
            
        Raises:
            json.JSONDecodeError: If questions cannot be parsed
        """
        questions_content = self.model_manager.query_model_question(
            prompt=formatted_question_prompt,
            model_type="openai"
        )
        logger.info(f"Questions Response: {questions_content[:500]}...")
        
        try:
            cleaned_questions_json_string = self.clean_json_string(questions_content)
            parsed_once_questions = json.loads(cleaned_questions_json_string)
            logger.info(f"✅ Parsed {len(parsed_once_questions.get('follow_up_questions', []))} questions")
            return parsed_once_questions
        except json.JSONDecodeError as e:
            logger.error(f"❌ JSON parsing failed: {e}")
            logger.error(f"Full response: {questions_content}")
            raise
    
    # ============================================================================
    # HELPER METHODS
    # ============================================================================
    
    def clean_json_string(self, json_str: str) -> str:
        """
        Clean and fix common JSON formatting issues.
        
        Args:
            json_str: Raw JSON string from AI model
            
        Returns:
            Cleaned JSON string ready for parsing
        """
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
    
    def extract_links(self, generated_content: str) -> list:
        """
        Extract links from the generated content.
        
        Args:
            generated_content: Generated content from web search
            
        Returns:
            List of unique URLs found in content
        """
        links = re.findall(r'(https?://[^\s]+)', generated_content)
        links = list(set(links))
        logger.info(f"Extracted {len(links)} unique links")
        return links

    async def scrape_links(self, links: list) -> dict:
        """
        Scrape additional information from the extracted links.
        
        Args:
            links: List of URLs to scrape
            
        Returns:
            Dictionary with scraped results
        """
        results = await get_crawler_results(
            links, 
            max_concurrent=3, 
            timeout=30, 
            max_pages=1
        )
        logger.info(f"Scraped {len(results)} results")
        return results
    
    def fetch_official_site(self, generated_content: str) -> str:
        """
        Extract official website URL from generated content.
        
        Args:
            generated_content: Generated content to search in
            
        Returns:
            Official website URL or None if not found
        """
        try:
            # Use the working regex pattern provided by user
            pattern = r"Official Website URL:\s*(https?://[^\s\\]+)"
            match = re.search(pattern, generated_content, re.IGNORECASE | re.MULTILINE)
            
            if match:
                official_url = match.group(1)
                logger.info(f"Extracted official URL: {official_url}")
                return official_url
            else:
                logger.warning(f"No official website URL found in content")
                return None

        except Exception as e:
            logger.error(f"Error extracting official site URL: {e}")
            return None
    
    def fetch_logo(self, url: str) -> str:
        """
        Fetch logo URL using Google favicon service, fallback to Clearbit if not available.
        
        Args:
            url: Website URL to get logo for
            
        Returns:
            Logo URL or None if not found
        """
        try:
            parsed = urlparse(url)
            domain = parsed.netloc or parsed.path
            if domain.startswith('www.'):
                domain = domain[4:]
            
            # Google favicon service
            google_favicon_url = f"https://t2.gstatic.com/faviconV2?client=SOCIAL&type=FAVICON&fallback_opts=TYPE,SIZE,URL&url=https://{domain}/&size=128"
            logger.info(f"Trying Google favicon: {google_favicon_url}")
            
            response = requests.head(
                google_favicon_url, 
                timeout=5, 
                headers={"User-Agent": "Mozilla/5.0"}
            )
            
            if response.status_code == 200:
                logger.info(f"Found Google favicon: {google_favicon_url}")
                return google_favicon_url
            
            # Fallback to Clearbit
            clearbit_url = f"https://logo.clearbit.com/{domain}"
            logger.info(f"Trying Clearbit logo: {clearbit_url}")
            
            response = requests.head(
                clearbit_url, 
                timeout=5, 
                headers={"User-Agent": "Mozilla/5.0"}
            )
            
            if response.status_code == 200:
                logger.info(f"Found Clearbit logo: {clearbit_url}")
                return clearbit_url
            else:
                logger.warning(f"No logo found for: {domain}")
                return None
                
        except Exception as e:
            logger.error(f"Error getting logo for {url}: {e}")
            return None


# Create singleton instance
context_operations = ContextOperations()

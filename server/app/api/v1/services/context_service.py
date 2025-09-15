import uuid
import re
from app.utils.model_manager import ModelManager
from app.prompts.poc_prompts import discover_prompt, question_prompt
from app.core.exceptions import AppException
from app.api.v1.services.memory_service import memory_service, MemoryPhase
import json
from scraper.batch_crawler_simple import get_crawler_results_optimized as get_crawler_results
import requests
from .cloudinary_service import cloudinary_service
# logger = logging.getLogger(__name__)
import logging

# Configure basic logging to a file
from .context_logging import *
import logging
logger = get_logger(__name__)  # Use a module-specific logger
logger.info("ContextService module loaded.")

class ContextService:
    def __init__(self):
        self.model_manager = ModelManager()
    
    async def generate_business_context(
        self, 
        user_prompt: str, 
        project_id: str = None, 
        user_id: str = None,
        isqa: bool = False,
        questions: str = None
    ) -> dict:
        """Generate business context and follow-up questions"""
        try:
            # Generate project ID
            final_project_id = project_id or str(uuid.uuid4())[:8]


            if isqa:
                # Store QA answers in QA phase
                memory_service.add_conversation_turn(
                    session_id=None,
                    user_message="QA Session Answers",
                    ai_response=questions,
                    project_id=final_project_id,
                    phase=MemoryPhase.QA
                )

                return {
                    "success": True,
                    "project_id": final_project_id,
                    "questions": {"follow_up_questions": []},
                    "message": "Context and questions generated successfully",
                    "type": "business_context"
                }

            
            # Step 1: Generate business context
            formatted_prompt = discover_prompt.format(user_prompt=user_prompt)
            generated_content = self.model_manager.query_model(
                prompt=formatted_prompt,
                model_type="openai"
            )
            logger.info(f"Prompt: {formatted_prompt}")

            logger.info(f"Generated Content: {generated_content}")

            # Extract image URLs from savimg tags
            image_urls = self._extract_image_urls(generated_content)
            logger.info(f"Extracted Image URLs: {image_urls}")

            fetch_official_site = self.fetch_official_site(generated_content)
            logger.info(f"Official Site: {fetch_official_site}")
            if fetch_official_site is not None:
                logo_url = self.fetch_logo(fetch_official_site)
                if logo_url:
                    logger.info(f"Logo URL: {logo_url}")
                    generated_content += f"\n- Logo URL: {logo_url}"
                else:
                    logger.warning("No logo URL found")

            #step 1.1 Call scraper to get extra context.
            
            links = self._extract_links(generated_content)
            logger.info(f"Links: {links}")
            extra_context = await self._scrape_links(links)
            logger.info(f"Extra Context: {extra_context}")

            # Extract crawled image URLs from extra_context
            crawled_image_urls = self._extract_crawled_image_urls(extra_context)
            logger.info(f"Extracted Crawled Image URLs: {crawled_image_urls}")

            # 🚀 CLOUDINARY INTEGRATION FLOW
            logger.info("=" * 60)
            logger.info("🚀 STARTING CLOUDINARY INTEGRATION FLOW")
            logger.info("=" * 60)
            
            # Complete Cloudinary flow: Extract → Upload → Get CDN URLs → Create useimg tags
            cloudinary_useimg_tags = await self._upload_images_to_cloudinary(image_urls, crawled_image_urls)
            
            if cloudinary_useimg_tags:
                logger.info("✅ Cloudinary integration completed successfully!")
            else:
                logger.warning("⚠️  No Cloudinary URLs generated (no images uploaded)")
            
            logger.info("=" * 60)

            # Step 2: Generate follow-up questions
            
            # Build context with original structure but replace URLs
            scraped_context_generated_context = str(generated_content) + "\n" + str(extra_context)
            
            # 🔄 Replace old URLs with Cloudinary URLs if available
            if cloudinary_useimg_tags:
                logger.info("🔄 Replacing old image URLs with Cloudinary URLs...")
                scraped_context_generated_context = await self._replace_urls_with_cloudinary(
                    scraped_context_generated_context, 
                    image_urls, 
                    crawled_image_urls, 
                    cloudinary_useimg_tags
                )
            else:
                logger.info("ℹ️  No Cloudinary URLs available for replacement")

            # Store business context in BUSINESS phase (persistent)
            memory_service.add_conversation_turn(
                session_id=None,
                user_message=f"Business Context: {user_prompt}",
                ai_response=scraped_context_generated_context,
                project_id=final_project_id,
                phase=MemoryPhase.BUSINESS
            )
            formatted_question_prompt = question_prompt.format(business_info=scraped_context_generated_context)
            logger.info(f"formatted_question_prompt: {formatted_question_prompt}")
           
            generated_questions = self.model_manager.query_model_question(
                prompt=formatted_question_prompt,
                model_type="claude"
            )
            logger.info(f"Generated Questions (raw): {generated_questions}")
            cleaned_questions = self._clean_json_string(generated_questions)
            try:
                parsed_once_questions = json.loads(cleaned_questions)
            except Exception as e:
                logger.error(f"Error parsing generated questions JSON: {e}\nRaw: {generated_questions}\nCleaned: {cleaned_questions}")
                raise AppException(500, f"Failed to parse questions JSON: {str(e)}", "QUESTION_JSON_PARSE_ERROR")

            return {
                "success": True,
                "project_id": final_project_id,
                "questions": parsed_once_questions,
                "message": "Context and questions generated successfully",
                "type": "business_context"
            }
            
        except Exception as e:
            logger.error(f"Error generating business context: {e}", exc_info=True)
            raise AppException(500, f"Failed to generate context: {str(e)}", "CONTEXT_GENERATION_ERROR")

    async def _replace_urls_with_cloudinary(self, content: str, image_urls: list, crawled_image_urls: list, cloudinary_useimg_tags: str) -> str:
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
            cloudinary_urls = self._extract_cloudinary_urls_from_useimg(cloudinary_useimg_tags)
            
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
            updated_content = self._replace_urls_in_tags(updated_content, 'savimg', image_urls, url_mapping)
            
            # Replace URLs in <crwalimg> tags  
            updated_content = self._replace_urls_in_tags(updated_content, 'crwalimg', crawled_image_urls, url_mapping)
        
            return updated_content
            
        except Exception as e:
            logger.error(f"Error replacing URLs with Cloudinary: {e}")
            return content
    
    def _extract_cloudinary_urls_from_useimg(self, useimg_tags: str) -> list:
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
    
    def _replace_urls_in_tags(self, content: str, tag_name: str, old_urls: list, url_mapping: dict) -> str:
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

    def _clean_json_string(self, json_str: str) -> str:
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
        
    def _extract_links(self, generated_content: str) -> list:
        """Extract links from the generated content"""
        #get al links from string called generated_content
        links = re.findall(r'(https?://[^\s]+)', generated_content)
        links = list(set(links))
        logger.info(f"Extracted links: {links} {len(links)}")
        return links
    
    def _extract_image_urls(self, generated_content: str) -> list:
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
    
    def _extract_crawled_image_urls(self, extra_context: str) -> list:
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

    async def _upload_images_to_cloudinary(self, image_urls: list, crawled_image_urls: list) -> str:
        """
        Complete flow: Extract original images → Upload to Cloudinary → Extract Cloudinary URLs → Create useimg tags
        
        Args:
            image_urls: URLs from <savimg> tags (generated content)
            crawled_image_urls: URLs from <crwalimg> tags (scraped content)
            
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
                folder="vibe_coder_context"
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

    async def _scrape_links(self, links: list) -> dict:
        """Scrape additional information from the extracted links"""
        # Dummy implementation - replace with actual scraping logic
        results = await get_crawler_results(links, max_concurrent=3,timeout=30, max_pages=1)
        logger.info(f"Scraped results: {results}")
        return results
    

    def fetch_official_site(self, generated_content):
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
    
    def fetch_logo(self, url: str) -> str | None:
        """Fetch logo URL using Google favicon service, fallback to Clearbit if not available"""
        try:
            from urllib.parse import urlparse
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

    def get_project_context(self, project_id: str, phase: str) -> str:
        """Get context for specific phase"""
        try:
            return memory_service.get_phase_memory(project_id, phase)
        except Exception as e:
            logger.error(f"Error getting project context: {e}")
            return ""
    
    def clear_web_content(self, project_id: str):
        """Clear web content to regenerate"""
        try:
            memory_service.replace_phase_memory(project_id, MemoryPhase.WEB, "", "")
            logger.info(f"Cleared web content for project {project_id}")
        except Exception as e:
            logger.error(f"Error clearing web content: {e}")
# Create singleton instance
context_service = ContextService()

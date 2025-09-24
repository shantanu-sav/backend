import time
import logging
from typing import Dict, List, Tuple, Optional
from abc import ABC, abstractmethod
from pydantic.v1 import SecretStr

from langchain_openai import ChatOpenAI
from langchain_openai import OpenAI
from langchain_anthropic import ChatAnthropic
from langchain_core.messages import HumanMessage, SystemMessage
from langchain_core.prompts import (
    ChatPromptTemplate,
    SystemMessagePromptTemplate,
    HumanMessagePromptTemplate,
)

from app.core.config import settings
import time

logger = logging.getLogger(__name__)


class BaseProvider(ABC):
    """Abstract base class for AI model providers."""

    @abstractmethod
    def is_available(self) -> bool:
        """Check if the provider is available and configured."""
        pass

    @abstractmethod
    def generate(self, prompt: str) -> str:
        """Generate content using the provider."""
        pass



class OpenAIProvider(BaseProvider):
    """OpenAI GPT provider."""

    def __init__(self, api_key: Optional[str]):
        self.api_key = api_key
        self.model = None
        if self.api_key and self.api_key != "your_openai_api_key_here":
            try:
                self.model = ChatOpenAI(
                    model="gpt-4.1",
                    temperature=1,
                    max_completion_tokens=32000,
                    openai_api_key=api_key
                )
                logger.info("OpenAI provider initialized successfully")
            except Exception as e:
                logger.error(f"Failed to initialize OpenAI: {e}")

    def is_available(self) -> bool:
        return bool(
            self.api_key and self.api_key != "your_openai_api_key_here" and self.model
        )

    def generate(self, prompt: str) -> str:
        if not self.model:
            raise Exception("OpenAI model not initialized")

        start_time = time.time()
        messages = [
            SystemMessage(
                content="You are an expert web developer. Generate only valid HTML code."
            ),
            HumanMessage(content=prompt),
        ]

        response = self.model.invoke(messages)
        end_time = time.time()

        usage = getattr(response, "usage_metadata", {})
        logger.info(
            f"OpenAI - Time taken: {end_time - start_time:.2f}s, "
            f"Input tokens: {usage.get('input_tokens', 'N/A')}, "
            f"Output tokens: {usage.get('output_tokens', 'N/A')}"
        )

        return str(response.content)


class ClaudeProvider(BaseProvider):
    """Anthropic Claude provider."""

    def __init__(self, api_key: Optional[str]):
        self.api_key = api_key
        self.model = None
        if self.api_key:
            try:
                self.model = ChatAnthropic(
                    model="claude-sonnet-4-20250514",
                    anthropic_api_key=api_key,
                    temperature=settings.claude_temperature,
                    max_tokens=settings.claude_max_tokens,
                )
                logger.info("Claude provider initialized successfully")
            except Exception as e:
                logger.error(f"Failed to initialize Claude: {e}")

    def is_available(self) -> bool:
        return bool(
            self.api_key
            and self.api_key != "your_anthropic_api_key_here"
            and self.model
        )

    def generate(self, prompt: str) -> str:
        if not self.model:
            raise Exception("Claude model not initialized")

        start_time = time.time()
        messages = [
            SystemMessage(
                content="You are an expert web developer. Generate only valid HTML code."
            ),
            HumanMessage(content=prompt),
        ]

        response = self.model.invoke(messages)
        end_time = time.time()

        usage = getattr(response, "usage_metadata", {})
        logger.info(
            f"Claude - Time taken: {end_time - start_time:.2f}s, "
            f"Input tokens: {usage.get('input_tokens', 'N/A')}, "
            f"Output tokens: {usage.get('output_tokens', 'N/A')}"
        )

        return str(response.content)


class ModelManager:
    """Manages multiple AI model providers using LangChain."""

    _instance = None

    def __new__(cls):
        if cls._instance is None:
            cls._instance = super(ModelManager, cls).__new__(cls)
        return cls._instance

    def __init__(self):
        if hasattr(self, "_initialized"):
            return

        logger.info("Initializing ModelManager...")

        self.providers: Dict[str, BaseProvider] = {
            'openai': OpenAIProvider(api_key=settings.openai_api_key),
            'claude': ClaudeProvider(api_key=settings.anthropic_api_key),
        }

        available_models = self.get_available_models()
        logger.info(f"ModelManager initialized with {len(available_models)} available models: {available_models}")
        
        self.website_prompt_template = ChatPromptTemplate.from_messages([
            SystemMessagePromptTemplate.from_template("""
Expert web developer and professional UI designer: Create a modern, aesthetically pleasing website with fresh design.

MUST:
- Output ONLY valid HTML5 with CSS in <style> tags
- Use semantic HTML, CSS Grid/Flexbox, and accessibility standards
- Create a FRESH, MODERN design with clean aesthetics and current design trends
- Include subtle animations and micro-interactions for engagement
- Include real, engaging content (no placeholders)
- Ensure mobile-first, fast-loading, SEO-optimized design
- Use real image URLs for all RELEVANTimages (no placeholder images)
- Create a professional, business-oriented design that inspires trust
- Ensure cross-browser compatibility especially with Microsoft Edge
- Generate a COMPLETE website with all necessary code
- If user specifies a theme or style, strictly follow it and enhance it
- Create a RELEVANT business name and logo that matches the website purpose

INCLUDE:
- Professional, compact logo and brand identity in header
- Modern navigation with clear information architecture
- Thoughtfully chosen typography and spacing for readability
- Purposeful color palette (3-4 colors maximum) that enhances the brand
- High-quality imagery that aligns with the website's purpose
- Descriptive alt text for images
- Business-focused sections organized in a logical flow
- White space and visual hierarchy to guide users' attention
- Strategic placement of conversion elements
- Cross-browser compatible features (avoid experimental CSS)
- Return ONLY complete HTML with embedded CSS
"""),
            HumanMessagePromptTemplate.from_template("""
Build a modern, fresh website with excellent design for:

{user_prompt}

- Create a relevant, memorable business name and logo that fits the website purpose
- Design with current web trends and professional aesthetics
- Use a clean, uncluttered layout with purposeful white space
- Ensure harmonious color palette (3-4 colors) that enhances the brand
- Include subtle animations and hover effects that feel natural
- Generate all sections with vibrant, relevant content
- Ensure user-friendly, visually striking design that feels current
- Include real images with appropriate URLs (no placeholder images)
- Create a business-oriented layout that drives conversions
- Ensure cross-browser compatibility, especially with Microsoft Edge
- Follow any theme or style specifications exactly and enhance them beautifully
- Return ONLY complete HTML with embedded CSS
"""
                ),
            ]
        )

        self._initialized = True

    def get_available_models(self) -> List[str]:
        """Get list of available model providers."""
        return [
            name for name, provider in self.providers.items() if provider.is_available()
        ]

    def generate_content(self, prompt: str, model_type: str = "claude") -> str:
        """Generate content using specified model."""
        if model_type not in self.providers:
            raise ValueError(f"Unknown model type: {model_type}")

        provider = self.providers[model_type]

        if not provider.is_available():
            raise ValueError(
                f"{model_type.capitalize()} model is not configured or available"
            )

        try:
            logger.info(f"Starting generation with {model_type} model")

            formatted_prompt = self.website_prompt_template.format_messages(
                user_prompt=prompt
            )

            full_prompt = "\n".join([msg.content for msg in formatted_prompt])

            content = provider.generate(full_prompt)
            logger.info(f"Successfully generated content with {model_type}")
            return self._clean_response(content)
        except Exception as e:
            logger.error(f"Error generating content with {model_type}: {str(e)}")
            raise Exception(f"Error generating content with {model_type}: {str(e)}")

    def generate_with_fallback(self, prompt: str, preferred_model: str = "openai") -> Tuple[str, str]:
        """Generate content with fallback to other available models."""
        available_models = self.get_available_models()
        
        if not available_models:
            raise Exception("No AI models are configured or available")
        
        # Try preferred model first
        if preferred_model in available_models:
            try:
                content = self.generate_content(prompt, preferred_model)
                return content, preferred_model
            except Exception as e:
                logger.warning(f"Preferred model {preferred_model} failed: {e}")

        # Use OpenAI as the first fallback if available
        if 'openai' in available_models and 'openai' != preferred_model:
            try:
                content = self.generate_content(prompt, 'openai')
                return content, 'openai'
            except Exception as e:
                logger.warning(f"OpenAI fallback failed: {e}")

        # Try any other available models
        for model in available_models:
            if model != preferred_model and model != 'openai':
                try:
                    content = self.generate_content(prompt, model)
                    return content, model
                except Exception as e:
                    logger.warning(f"Model {model} failed: {e}")
                    continue

        raise Exception("All available models failed to generate content")

    def query_model_question(self, prompt: str, model_type: str = "openai") -> str:
        """Direct query to model instance without web search - for question generation with fallback."""
        if model_type not in self.providers:
            raise ValueError(f"Unknown model type: {model_type}")

        provider = self.providers[model_type]

        if not provider.is_available():
            raise ValueError(
                f"{model_type.capitalize()} model is not configured or available"
            )

        try:
            logger.info(f"Querying {model_type} model directly for questions")
            
            if model_type == "openai":
                messages = [HumanMessage(content=prompt)]
                response = provider.model.invoke(messages)
                return str(response.content)
            elif model_type == "claude":
                messages = [HumanMessage(content=prompt)]
                response = provider.model.invoke(messages)
                return str(response.content)
            else:
                # Fallback to provider's generate method
                return provider.generate(prompt)
                
        except Exception as e:
            logger.error(f"Error querying {model_type} model for questions: {str(e)}")
            
            # Fallback to Claude if OpenAI fails
            if model_type == "openai" and "claude" in self.providers and self.providers["claude"].is_available():
                try:
                    logger.info("Falling back to Claude for question generation")
                    claude_provider = self.providers["claude"]
                    messages = [HumanMessage(content=prompt)]
                    response = claude_provider.model.invoke(messages)
                    return str(response.content)
                except Exception as claude_error:
                    logger.error(f"Claude fallback also failed: {claude_error}")
                    raise Exception(f"Both OpenAI and Claude failed for question generation: {str(e)}")
            
            raise Exception(f"Error querying {model_type} model for questions: {str(e)}")

    def query_model(self, prompt: str, model_type: str = "openai") -> str:
        """Direct query to OpenAI model with web search capabilities."""
        # Force use of OpenAI only for query_model
        if model_type != "openai":
            logger.warning(f"query_model only supports OpenAI, switching from {model_type} to openai")
            model_type = "openai"
            
        if model_type not in self.providers:
            raise ValueError(f"Unknown model type: {model_type}")

        provider = self.providers[model_type]

        if not provider.is_available():
            raise ValueError(
                f"{model_type.capitalize()} model is not configured or available"
            )

        try:
            logger.info(f"Querying {model_type} model with native web search")
            time.sleep(10)
            # Create OpenAI model with native web search tools
            web_search_model = ChatOpenAI(
                model="gpt-5",
                temperature=0.6,
                max_completion_tokens=40000000,
                openai_api_key=provider.api_key,
                tools=[{"type": "web_search"}]
            )
            
            messages = [HumanMessage(content=prompt)]
            response = web_search_model.invoke(messages)
            return str(response.content)
                
        except Exception as e:
            logger.error(f"Error querying {model_type} model with web search: {str(e)}")
            # Fallback to regular model without web search
            try:
                logger.info("Falling back to regular model without web search")
                messages = [HumanMessage(content=prompt)]
                response = provider.model.invoke(messages)
                return str(response.content)
            except Exception as fallback_error:
                logger.error(f"Fallback also failed: {fallback_error}")
                raise Exception(f"Error querying {model_type} model: {str(e)}")

    def _clean_response(self, content: str) -> str:
        """Clean up markdown code blocks if present."""
        if not content:
            return ""
        if "```html" in content:
            return content.split("```html")[1].split("```")[0].strip()
        elif "```" in content:
            return content.split("```")[1].split("```")[0].strip()
        return content.strip()
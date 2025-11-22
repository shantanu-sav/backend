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


class ModelCallResult:
    """Container for model call results including metadata"""
    def __init__(
        self, 
        content: str, 
        execution_time: float,
        input_tokens: Optional[int] = None,
        output_tokens: Optional[int] = None,
        model_name: str = ""
    ):
        self.content = content
        self.execution_time = execution_time
        self.input_tokens = input_tokens
        self.output_tokens = output_tokens
        self.model_name = model_name


class BaseProvider(ABC):
    """Abstract base class for AI model providers."""

    @abstractmethod
    def is_available(self) -> bool:
        """Check if the provider is available and configured."""
        pass

    @abstractmethod
    def generate(self, prompt: str) -> ModelCallResult:
        """Generate content using the provider and return result with metadata."""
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

    def generate(self, prompt: str) -> ModelCallResult:
        if not self.model:
            raise Exception("OpenAI model not initialized")

        start_time = time.time()
        messages = [
            HumanMessage(content=prompt),
        ]

        response = self.model.invoke(messages)
        end_time = time.time()
        execution_time = end_time - start_time

        usage = getattr(response, "usage_metadata", {})
        input_tokens = usage.get('input_tokens', 0)
        output_tokens = usage.get('output_tokens', 0)
        
        logger.info(
            f"OpenAI - Time taken: {execution_time:.2f}s, "
            f"Input tokens: {input_tokens}, "
            f"Output tokens: {output_tokens}"
        )

        return ModelCallResult(
            content=str(response.content),
            execution_time=execution_time,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            model_name="gpt-4.1"
        )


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

    def generate(self, prompt: str) -> ModelCallResult:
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
        execution_time = end_time - start_time

        usage = getattr(response, "usage_metadata", {})
        input_tokens = usage.get('input_tokens', 0)
        output_tokens = usage.get('output_tokens', 0)
        
        logger.info(
            f"Claude - Time taken: {execution_time:.2f}s, "
            f"Input tokens: {input_tokens}, "
            f"Output tokens: {output_tokens}"
        )

        return ModelCallResult(
            content=str(response.content),
            execution_time=execution_time,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            model_name="claude-sonnet-4-20250514"
        )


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

        self._initialized = True

    def get_available_models(self) -> List[str]:
        """Get list of available model providers."""
        return [
            name for name, provider in self.providers.items() if provider.is_available()
        ]

    def generate_content(self, prompt: str, model_type: str = "claude") -> Tuple[str, Optional[Dict]]:
        """Generate content using specified model and return content with metadata."""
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

            result = provider.generate(full_prompt)
            logger.info(f"Successfully generated content with {model_type}")
            
            metadata = {
                "execution_time": result.execution_time,
                "input_tokens": result.input_tokens,
                "output_tokens": result.output_tokens,
                "model_name": result.model_name,
                "provider": model_type
            }
            
            return self._clean_response(result.content), metadata
        except Exception as e:
            logger.error(f"Error generating content with {model_type}: {str(e)}")
            raise Exception(f"Error generating content with {model_type}: {str(e)}")

    def generate_with_fallback(self, prompt: str, preferred_model: str = "openai") -> Tuple[str, str, Optional[Dict]]:
        """Generate content with fallback to other available models. Returns (content, model_used, metadata)."""
        available_models = self.get_available_models()
        
        if not available_models:
            raise Exception("No AI models are configured or available")
        
        # Try preferred model first
        if preferred_model in available_models:
            try:
                content, metadata = self.generate_content(prompt, preferred_model)
                return content, preferred_model, metadata
            except Exception as e:
                logger.warning(f"Preferred model {preferred_model} failed: {e}")

        # Use OpenAI as the first fallback if available
        if 'openai' in available_models and 'openai' != preferred_model:
            try:
                content, metadata = self.generate_content(prompt, 'openai')
                return content, 'openai', metadata
            except Exception as e:
                logger.warning(f"OpenAI fallback failed: {e}")

        # Try any other available models
        for model in available_models:
            if model != preferred_model and model != 'openai':
                try:
                    content, metadata = self.generate_content(prompt, model)
                    return content, model, metadata
                except Exception as e:
                    logger.warning(f"Model {model} failed: {e}")
                    continue

        raise Exception("All available models failed to generate content")

    def query_model_question(self, prompt: str, model_type: str = "openai") -> Tuple[str, Optional[Dict]]:
        """Direct query to model instance without web search - for question generation with fallback. Returns (content, metadata)."""
        if model_type not in self.providers:
            raise ValueError(f"Unknown model type: {model_type}")

        provider = self.providers[model_type]

        if not provider.is_available():
            raise ValueError(
                f"{model_type.capitalize()} model is not configured or available"
            )

        try:
            logger.info(f"Querying {model_type} model directly for questions")
            
            start_time = time.time()
            messages = [HumanMessage(content=prompt)]
            response = provider.model.invoke(messages)
            end_time = time.time()
            
            usage = getattr(response, "usage_metadata", {})
            metadata = {
                "execution_time": end_time - start_time,
                "input_tokens": usage.get('input_tokens', 0),
                "output_tokens": usage.get('output_tokens', 0),
                "model_name": "gpt-4.1" if model_type == "openai" else "claude-sonnet-4",
                "provider": model_type
            }
            
            return str(response.content), metadata
                
        except Exception as e:
            logger.error(f"Error querying {model_type} model for questions: {str(e)}")
            
            # Fallback to Claude if OpenAI fails
            if model_type == "openai" and "claude" in self.providers and self.providers["claude"].is_available():
                try:
                    logger.info("Falling back to Claude for question generation")
                    claude_provider = self.providers["claude"]
                    start_time = time.time()
                    messages = [HumanMessage(content=prompt)]
                    response = claude_provider.model.invoke(messages)
                    end_time = time.time()
                    
                    usage = getattr(response, "usage_metadata", {})
                    metadata = {
                        "execution_time": end_time - start_time,
                        "input_tokens": usage.get('input_tokens', 0),
                        "output_tokens": usage.get('output_tokens', 0),
                        "model_name": "claude-sonnet-4",
                        "provider": "claude"
                    }
                    
                    return str(response.content), metadata
                except Exception as claude_error:
                    logger.error(f"Claude fallback also failed: {claude_error}")
                    raise Exception(f"Both OpenAI and Claude failed for question generation: {str(e)}")
            
            raise Exception(f"Error querying {model_type} model for questions: {str(e)}")

    def query_model(self, prompt: str, model_type: str = "openai") -> Tuple[str, Optional[Dict]]:
        """Direct query to OpenAI model with web search capabilities. Returns (content, metadata)."""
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
            
            start_time = time.time()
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
            end_time = time.time()
            
            usage = getattr(response, "usage_metadata", {})
            metadata = {
                "execution_time": end_time - start_time,
                "input_tokens": usage.get('input_tokens', 0),
                "output_tokens": usage.get('output_tokens', 0),
                "model_name": "gpt-5",
                "provider": model_type
            }
            
            return str(response.content), metadata
                
        except Exception as e:
            logger.error(f"Error querying {model_type} model with web search: {str(e)}")
            # Fallback to regular model without web search
            try:
                logger.info("Falling back to regular model without web search")
                start_time = time.time()
                messages = [HumanMessage(content=prompt)]
                response = provider.model.invoke(messages)
                end_time = time.time()
                
                usage = getattr(response, "usage_metadata", {})
                metadata = {
                    "execution_time": end_time - start_time,
                    "input_tokens": usage.get('input_tokens', 0),
                    "output_tokens": usage.get('output_tokens', 0),
                    "model_name": "gpt-4.1",
                    "provider": model_type
                }
                
                return str(response.content), metadata
            except Exception as fallback_error:
                logger.error(f"Fallback also failed: {fallback_error}")
                raise Exception(f"Error querying {model_type} model: {str(e)}")
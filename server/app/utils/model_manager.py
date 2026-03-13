import time
import logging
import json
from typing import Dict, List, Tuple, Optional, Iterator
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
from anthropic import Anthropic

import httpx

from app.core.config import settings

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

    def is_active(self) -> bool:
        """Check if the provider is active and ready to handle requests.
        
        This performs configuration validation only (API keys, initialization).
        Runtime errors (token issues, rate limits, outages) are caught during
        actual streaming and trigger automatic fallback to other providers.
        """
        return self.is_available()

    @abstractmethod
    def generate(self, prompt: str, model: Optional[str] = None) -> ModelCallResult:
        """Generate content using the provider and return result with metadata."""
        pass

    def stream(self, prompt: str, model: Optional[str] = None) -> Iterator[str]:
        """Stream content chunks using the provider."""
        raise NotImplementedError("Streaming not supported for this provider")



class OpenAIProvider(BaseProvider):
    """OpenAI GPT provider with streaming support."""

    def __init__(self, api_key: Optional[str]):
        self.api_key = api_key
        self.model = None
        if self.api_key and self.api_key != "your_openai_api_key_here":
            try:
                self.model = ChatOpenAI(
                    model="gpt-5.1",
                    temperature=0.8,
                    max_completion_tokens=64000,
                    openai_api_key=api_key
                )
                logger.info("OpenAI GPT-5.1 provider initialized successfully")
            except Exception as e:
                logger.error(f"Failed to initialize OpenAI GPT-5.1: {e}")

    def is_available(self) -> bool:
        return bool(
            self.api_key and self.api_key != "your_openai_api_key_here" and self.model
        )

    def is_active(self) -> bool:
        """Check if OpenAI provider is active (configuration check only).
        
        Runtime errors will be caught during actual streaming and trigger fallback.
        """
        return self.is_available()

    def generate(self, prompt: str, model: Optional[str] = None) -> ModelCallResult:
        if not self.model:
            raise Exception("OpenAI model not initialized")

        # Use custom model if provided, otherwise use default
        model_name = model or "gpt-5.1"
        model_instance = self.model
        if model and model != "gpt-5.1":
            # Create a new instance with the specified model
            model_instance = ChatOpenAI(
                model=model,
                temperature=0.8,
                max_completion_tokens=64000,
                openai_api_key=self.api_key
            )

        start_time = time.time()
        messages = [
            HumanMessage(content=prompt),
        ]

        response = model_instance.invoke(messages)
        end_time = time.time()
        execution_time = end_time - start_time

        usage = getattr(response, "usage_metadata", {})
        input_tokens = usage.get('input_tokens', 0)
        output_tokens = usage.get('output_tokens', 0)
        
        logger.info(
            f"OpenAI {model_name} - Time taken: {execution_time:.2f}s, "
            f"Input tokens: {input_tokens}, "
            f"Output tokens: {output_tokens}"
        )

        return ModelCallResult(
            content=str(response.content),
            execution_time=execution_time,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            model_name=model_name
        )

    def stream(self, prompt: str, model: Optional[str] = None) -> Iterator[str]:
        if not self.model:
            raise Exception("OpenAI model not initialized")

        # Use custom model if provided, otherwise use default
        model_name = model or "gpt-5.1"
        model_instance = self.model
        if model and model != "gpt-5.1":
            # Create a new instance with the specified model
            model_instance = ChatOpenAI(
                model=model,
                temperature=0.8,
                max_completion_tokens=64000,
                openai_api_key=self.api_key
            )

        messages = [
            HumanMessage(content=prompt),
        ]

        def _stream() -> Iterator[str]:
            start_time = time.time()
            aggregated_chunks: List[str] = []
            for chunk in model_instance.stream(messages):
                chunk_text = getattr(chunk, "content", "") or ""
                if not chunk_text:
                    continue
                aggregated_chunks.append(chunk_text)
                yield chunk_text
            end_time = time.time()
            total_chars = sum(len(part) for part in aggregated_chunks)
            logger.info(
                f"OpenAI {model_name} streaming completed in {end_time - start_time:.2f}s "
                f"with {total_chars} characters streamed"
            )

        return _stream()

    def query_with_web_search(self, prompt: str) -> str:
        """Query OpenAI model with native web search capabilities."""
        if not self.api_key:
            raise Exception("OpenAI API key not configured")

        try:
            logger.info("Querying OpenAI model with native web search")
            time.sleep(10)
            # Create OpenAI model with native web search tools
            web_search_model = ChatOpenAI(
                model="gpt-5",
                temperature=0.6,
                max_completion_tokens=40000000,
                openai_api_key=self.api_key,
                tools=[{"type": "web_search"}]
            )
            
            messages = [HumanMessage(content=prompt)]
            response = web_search_model.invoke(messages)
            return str(response.content)
                
        except Exception as e:
            logger.error(f"Error querying OpenAI model with web search: {e}")
            # Fallback to regular model without web search
            if not self.model:
                raise Exception(f"OpenAI model not initialized and web search failed: {e}")
            
            try:
                logger.info("Falling back to regular model without web search")
                messages = [HumanMessage(content=prompt)]
                response = self.model.invoke(messages)
                return str(response.content)
            except Exception as fallback_error:
                logger.error(f"Fallback also failed: {fallback_error}")
                raise Exception(f"Error querying OpenAI model: {e}")


class ClaudeProvider(BaseProvider):
    """Anthropic Claude provider."""

    def __init__(self, api_key: Optional[str]):
        self.api_key = api_key
        self.model = None
        self.anthropic_client = None
        if self.api_key:
            try:
                self.model = ChatAnthropic(
                    model="claude-sonnet-4-5-20250929",
                    anthropic_api_key=api_key,
                    temperature=settings.claude_temperature,
                    max_tokens=settings.claude_max_tokens,
                    # Prompt caching enabled (default=True) for faster repeated classifications
                )
                # Direct SDK client for proper prompt caching support (30s timeout)
                self.anthropic_client = Anthropic(api_key=api_key, timeout=30.0)
                logger.info("Claude provider initialized successfully with prompt caching enabled")
            except Exception as e:
                logger.error(f"Failed to initialize Claude: {e}")

    def is_available(self) -> bool:
        return bool(
            self.api_key
            and self.api_key != "your_anthropic_api_key_here"
            and self.model
        )

    def is_active(self) -> bool:
        """Check if Claude provider is active (configuration check only).
        
        Runtime errors will be caught during actual streaming and trigger fallback.
        """
        return self.is_available()

    def generate(self, prompt: str, model: Optional[str] = None, system_prompt: Optional[str] = None) -> ModelCallResult:
        if not self.model:
            raise Exception("Claude model not initialized")

        # Use custom model if provided, otherwise use default
        model_name = model or "claude-sonnet-4-5-20250929"
        model_instance = self.model
        if model and model != "claude-sonnet-4-5-20250929":
            # Create a new instance with the specified model
            model_instance = ChatAnthropic(
                model=model,
                anthropic_api_key=self.api_key,
                temperature=settings.claude_temperature,
                max_tokens=settings.claude_max_tokens,
            )

        start_time = time.time()
        
        # Build messages with optional prompt caching on system message
        if system_prompt:
            # Use provided system prompt with cache_control for faster repeated requests
            messages = [
                SystemMessage(
                    content=system_prompt,
                    additional_kwargs={"cache_control": {"type": "ephemeral"}}
                ),
                HumanMessage(content=prompt),
            ]
            logger.debug(f"Claude: Using custom system prompt ({len(system_prompt)} chars) with cache_control")
        else:
            # Fallback to default system message (legacy behavior)
            messages = [
                SystemMessage(
                    content="You are an expert web developer. Generate only valid HTML code."
                ),
                HumanMessage(content=prompt),
            ]

        response = model_instance.invoke(messages)
        end_time = time.time()
        execution_time = end_time - start_time

        usage = getattr(response, "usage_metadata", {})
        input_tokens = usage.get('input_tokens', 0)
        output_tokens = usage.get('output_tokens', 0)
        cache_creation_tokens = usage.get('cache_creation_input_tokens', 0)
        cache_read_tokens = usage.get('cache_read_input_tokens', 0)
        
        cache_info = ""
        if cache_creation_tokens > 0:
            cache_info = f", Cache write: {cache_creation_tokens}"
        if cache_read_tokens > 0:
            cache_info = f", Cache read: {cache_read_tokens}"
        
        logger.info(
            f"Claude {model_name} - Time taken: {execution_time:.2f}s, "
            f"Input tokens: {input_tokens}, "
            f"Output tokens: {output_tokens}{cache_info}"
        )

        return ModelCallResult(
            content=str(response.content),
            execution_time=execution_time,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            model_name=model_name
        )

    def generate_with_caching(self, user_prompt: str, system_prompt: str, model: Optional[str] = None) -> ModelCallResult:
        """
        Generate using Anthropic SDK directly with proper prompt caching support.
        Uses cache_control on system message for <2.5s latency on cache hits.
        """
        if not self.anthropic_client:
            raise Exception("Anthropic SDK client not initialized")

        model_name = model or "claude-sonnet-4-5-20250929"
        
        start_time = time.time()
        
        # Build system with cache_control (requires >1024 tokens to cache)
        response = self.anthropic_client.messages.create(
            model=model_name,
            max_tokens=settings.claude_max_tokens,
            temperature=settings.claude_temperature,
            system=[{
                "type": "text",
                "text": system_prompt,
                "cache_control": {"type": "ephemeral"}
            }],
            messages=[{
                "role": "user",
                "content": user_prompt
            }]
        )
        
        end_time = time.time()
        execution_time = end_time - start_time
        
        # Extract usage data including cache metrics
        input_tokens = response.usage.input_tokens
        output_tokens = response.usage.output_tokens
        cache_creation_tokens = response.usage.cache_creation_input_tokens or 0
        cache_read_tokens = response.usage.cache_read_input_tokens or 0
        
        cache_info = ""
        if cache_creation_tokens > 0:
            cache_info = f", Cache WRITE: {cache_creation_tokens} tokens"
        if cache_read_tokens > 0:
            cache_info = f", Cache READ: {cache_read_tokens} tokens (saved ~{cache_read_tokens//4*3}ms)"
        
        logger.info(
            f"Claude {model_name} (SDK) - Time taken: {execution_time:.2f}s, "
            f"Input tokens: {input_tokens}, "
            f"Output tokens: {output_tokens}{cache_info}"
        )
        
        # Extract text content
        content = response.content[0].text if response.content else ""
        
        return ModelCallResult(
            content=content,
            execution_time=execution_time,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            model_name=model_name
        )

    def stream(self, prompt: str, model: Optional[str] = None, system_prompt: Optional[str] = None) -> Iterator[str]:
        if not self.model:
            raise Exception("Claude model not initialized")

        # Use custom model if provided, otherwise use default
        model_name = model or "claude-sonnet-4-5-20250929"
        model_instance = self.model
        if model and model != "claude-sonnet-4-5-20250929":
            # Create a new instance with the specified model
            model_instance = ChatAnthropic(
                model=model,
                anthropic_api_key=self.api_key,
                temperature=settings.claude_temperature,
                max_tokens=settings.claude_max_tokens,
            )

        # Build messages with optional prompt caching on system message
        if system_prompt:
            messages = [
                SystemMessage(
                    content=system_prompt,
                    additional_kwargs={"cache_control": {"type": "ephemeral"}}
                ),
                HumanMessage(content=prompt),
            ]
        else:
            messages = [
                SystemMessage(
                    content="You are an expert web developer. Generate only valid HTML code."
                ),
                HumanMessage(content=prompt),
            ]

        def _stream() -> Iterator[str]:
            start_time = time.time()
            aggregated_chunks: List[str] = []
            try:
                for chunk in model_instance.stream(messages):
                    chunk_text = getattr(chunk, "content", "") or ""
                    if not chunk_text:
                        continue
                    aggregated_chunks.append(chunk_text)
                    yield chunk_text
            except httpx.StreamError as e:
                # httpx.StreamError is the base for ResponseNotRead, StreamConsumed,
                # and StreamClosed — all raised during transport cleanup after the
                # stream has already delivered all content.  Treat as success when
                # we got real data.  (httpx 0.27.0 / langchain-anthropic)
                if aggregated_chunks:
                    total_chars = sum(len(p) for p in aggregated_chunks)
                    logger.warning(
                        f"Claude stream cleanup error ({type(e).__name__}) after "
                        f"{len(aggregated_chunks)} chunks ({total_chars} chars) "
                        f"— treating as success: {e}"
                    )
                else:
                    raise
            except Exception as e:
                error_msg = str(e)
                # Fallback: guard against the Anthropic SDK wrapping the httpx
                # error in a generic Exception (observed message: "Attempted to
                # access streaming response content, without having called
                # `read()`").  Only suppress when we already received data.
                if "without having called" in error_msg and aggregated_chunks:
                    total_chars = sum(len(p) for p in aggregated_chunks)
                    logger.warning(
                        f"Claude stream cleanup error (wrapped) after "
                        f"{len(aggregated_chunks)} chunks ({total_chars} chars) "
                        f"— treating as success: {e}"
                    )
                else:
                    raise
            end_time = time.time()
            total_chars = sum(len(part) for part in aggregated_chunks)
            logger.info(
                f"Claude {model_name} streaming completed in {end_time - start_time:.2f}s "
                f"with {total_chars} characters"
            )

        return _stream()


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

    def generate_content(self, prompt: str, model_type: str = "claude", model_name: Optional[str] = None, system_prompt: Optional[str] = None) -> Tuple[str, Optional[Dict]]:
        """Generate content using specified model and return content with metadata."""
        if model_type not in self.providers:
            raise ValueError(f"Unknown model type: {model_type}")

        provider = self.providers[model_type]

        if not provider.is_available():
            raise ValueError(
                f"{model_type.capitalize()} model is not configured or available"
            )

        try:
            logger.info(f"Starting generation with {model_type} model" + (f" ({model_name})" if model_name else ""))

            # Pass system_prompt to provider if supported (Claude)
            if hasattr(provider.generate, '__code__') and 'system_prompt' in provider.generate.__code__.co_varnames:
                result = provider.generate(prompt, model=model_name, system_prompt=system_prompt)
            else:
                result = provider.generate(prompt, model=model_name)
            logger.info(f"Successfully generated content with {model_type}")
            
            metadata = {
                "execution_time": result.execution_time,
                "input_tokens": result.input_tokens,
                "output_tokens": result.output_tokens,
                "model_name": result.model_name,
                "provider": model_type
            }
            
            return result.content, metadata
        except Exception as e:
            logger.error(f"Error generating content with {model_type}: {str(e)}")
            raise Exception(f"Error generating content with {model_type}: {str(e)}")

    def _get_stream_provider(self, model_type: str) -> BaseProvider:
        """Retrieve a provider ready for streaming."""
        if model_type not in self.providers:
            raise ValueError(f"Unknown model type: {model_type}")

        provider = self.providers[model_type]

        if not provider.is_available():
            raise ValueError(
                f"{model_type.capitalize()} model is not configured or available"
            )

        stream_callable = getattr(provider, "stream", None)
        provider_stream_impl = getattr(provider.__class__, "stream", None)
        if (
            not callable(stream_callable)
            or provider_stream_impl is None
            or provider_stream_impl is BaseProvider.stream
        ):
            raise ValueError(f"{model_type} does not support streaming responses")

        return provider

    def _apply_website_template(self, prompt: str) -> str:
        """Return prompt as-is (template removed for simplicity)."""
        return prompt

    def stream_content(self, prompt: str, model_type: str = "openai", model_name: Optional[str] = None, *, apply_template: bool = True) -> Iterator[str]:
        """Stream content chunks using the specified model without fallback."""
        provider = self._get_stream_provider(model_type)

        full_prompt = self._apply_website_template(prompt) if apply_template else prompt
        return provider.stream(full_prompt, model=model_name)

    def stream_with_fallback(
        self,
        prompt: str,
        preferred_model: str = "openai",
        model_name: Optional[str] = None,
        *,
        apply_template: bool = False,
    ) -> Iterator[str]:
        """Stream content with automatic fallbacks across providers."""

        full_prompt = self._apply_website_template(prompt) if apply_template else prompt

        normalized_preferred = (preferred_model or "").lower() or "openai"

        # Build fallback order prioritizing preferred model and major providers
        fallback_candidates: List[str] = []
        prioritized = [normalized_preferred, "openai", "claude"]
        for name in prioritized:
            if name and name in self.providers and name not in fallback_candidates:
                fallback_candidates.append(name)

        for name in self.providers.keys():
            if name not in fallback_candidates:
                fallback_candidates.append(name)

        streaming_candidates = []
        for name in fallback_candidates:
            provider = self.providers.get(name)
            provider_stream_impl = getattr(provider.__class__, "stream", None) if provider else None
            if (
                provider
                and provider_stream_impl
                and provider_stream_impl is not BaseProvider.stream
            ):
                streaming_candidates.append(name)

        if not streaming_candidates:
            raise Exception("No streaming-capable providers are configured")

        def _stream_with_fallback() -> Iterator[str]:
            last_error: Optional[Tuple[str, Exception]] = None

            for model_type in streaming_candidates:
                # Check if provider is active (no token issues/outages)
                provider_instance = self.providers.get(model_type)
                if provider_instance and not provider_instance.is_active():
                    logger.warning(
                        f"Skipping {model_type} for streaming: provider not active (token/quota/outage issue)"
                    )
                    last_error = (model_type, Exception("Provider not active"))
                    continue

                try:
                    provider = self._get_stream_provider(model_type)
                except Exception as availability_error:
                    logger.warning(
                        f"Skipping {model_type} for streaming: {availability_error}"
                    )
                    last_error = (model_type, availability_error)
                    continue

                try:
                    logger.info(
                        f"Streaming with {model_type} provider" + (f" ({model_name})" if model_name else "") +
                        f" (preferred: {normalized_preferred})"
                    )
                    has_yielded = False
                    for chunk in provider.stream(full_prompt, model=model_name):
                        has_yielded = True
                        yield chunk
                    logger.info(f"Streaming completed with {model_type}")
                    return
                except Exception as stream_error:
                    if has_yielded:
                        logger.error(
                            f"Streaming interrupted mid-response by {model_type}: {stream_error}"
                        )
                        raise
                    
                    # Check if error is due to token/quota/outage issues that warrant fallback
                    error_msg = str(stream_error).lower()
                    is_recoverable_error = any(keyword in error_msg for keyword in [
                        "authentication", "unauthorized", "invalid api key", "invalid_api_key",
                        "quota", "rate limit", "rate_limit", "insufficient_quota",
                        "overloaded", "overloaded_error", "service unavailable",
                        "timeout", "connection", "503", "502", "500"
                    ])
                    
                    if is_recoverable_error:
                        logger.warning(
                            f"Streaming failed for {model_type} due to recoverable error (will try fallback): {stream_error}"
                        )
                    else:
                        logger.warning(
                            f"Streaming failed for {model_type}: {stream_error}"
                        )
                    
                    last_error = (model_type, stream_error)
                    continue

            error_detail = (
                f"Last error from {last_error[0]}: {last_error[1]}"
                if last_error
                else "No streaming providers succeeded"
            )
            raise Exception(f"All streaming providers failed. {error_detail}")

        return _stream_with_fallback()

    def generate_with_fallback(self, prompt: str, preferred_model: str = "openai", model_name: Optional[str] = None, system_prompt: Optional[str] = None) -> Tuple[str, str, Optional[Dict]]:
        """Generate content with fallback to other available models. Returns (content, model_used, metadata)."""
        available_models = self.get_available_models()
        
        if not available_models:
            raise Exception("No AI models are configured or available")
        
        # Try preferred model first
        if preferred_model in available_models:
            try:
                content, metadata = self.generate_content(prompt, preferred_model, model_name=model_name, system_prompt=system_prompt)
                return content, preferred_model, metadata
            except Exception as e:
                logger.warning(f"Preferred model {preferred_model} failed: {e}")

        # Use OpenAI as the first fallback if available
        if 'openai' in available_models and 'openai' != preferred_model:
            try:
                content, metadata = self.generate_content(prompt, 'openai', model_name=model_name, system_prompt=system_prompt)
                return content, 'openai', metadata
            except Exception as e:
                logger.warning(f"OpenAI fallback failed: {e}")

        # Try any other available models
        for model in available_models:
            if model != preferred_model and model != 'openai':
                try:
                    content, metadata = self.generate_content(prompt, model, model_name=model_name, system_prompt=system_prompt)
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
                "model_name": "gpt-5.1" if model_type == "openai" else "claude-sonnet-4",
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
                        "model_name": "claude-sonnet-4.5",
                        "provider": "claude"
                    }
                    
                    return str(response.content), metadata
                except Exception as claude_error:
                    logger.error(f"Claude fallback also failed: {claude_error}")
                    raise Exception(f"Both OpenAI and Claude failed for question generation: {str(e)}")
            
            raise Exception(f"Error querying {model_type} model for questions: {str(e)}")

    def query_with_web_search(self, prompt: str, model_type: str = "openai") -> Tuple[str, Optional[Dict]]:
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
                    "model_name": "gpt-5.1",
                    "provider": model_type
                }
                
                return str(response.content), metadata
            except Exception as fallback_error:
                logger.error(f"Fallback also failed: {fallback_error}")
                raise Exception(f"Error querying {model_type} model: {str(e)}")
"""
Third-Party Integration Detection Service

Detects third-party services (Stripe, Twilio, Redis, etc.) from user prompts
using dynamic AI analysis. No fixed catalog - handles ANY service.
"""
import json
import logging
import time
from typing import List, Optional

from app.schemas.v1.third_party import DetectedService, ThirdPartyDetectionResult
from app.utils.model_manager import ModelManager
from app.prompts.v1.third_party_detection_prompt import ThirdPartyDetectionPrompt

logger = logging.getLogger(__name__)


class ThirdPartyDetectionService:
    """
    Service for detecting third-party integrations from user prompts.
    
    Uses dynamic AI analysis to identify:
    - Payment processors (Stripe, PayPal)
    - Communication services (Twilio, SendGrid)
    - Databases (Redis, MongoDB, Supabase)
    - Auth providers (Auth0, Clerk)
    - Custom APIs
    
    Key Features:
    - No fixed catalog - handles ANY service
    - Single AI call (~500ms)
    - Returns structured JSON with env vars and setup instructions
    """
    
    def __init__(self):
        self.model_manager = ModelManager()
    
    def detect_integrations(self, user_prompt: str, preferred_model: str = "openai") -> ThirdPartyDetectionResult:
        """
        Detect third-party services from user prompt using AI analysis.
        
        Args:
            user_prompt: The user's original request
            preferred_model: Preferred AI model for detection (default: "openai")
            
        Returns:
            ThirdPartyDetectionResult with detected services
            
        Raises:
            Exception: If AI call fails after retries
        """
        start_time = time.time()
        
        try:
            logger.info(f"🔍 Starting third-party detection for prompt: {user_prompt[:100]}...")
            
            # Build detection prompt
            detection_prompt = ThirdPartyDetectionPrompt.build_detection_prompt(user_prompt)
            
            # Call AI with fallback (use non-streaming for fast JSON response)
            logger.info(f"🤖 Calling AI for detection (model: {preferred_model})")
            response_tuple = self.model_manager.generate_with_fallback(
                detection_prompt,
                preferred_model=preferred_model
            )
            
            # Unpack tuple response (content, model_used, metadata)
            response = response_tuple[0] if isinstance(response_tuple, tuple) else response_tuple
            
            # Parse JSON response
            services = self._parse_detection_response(response)
            
            # Calculate metrics
            detection_time_ms = (time.time() - start_time) * 1000
            total_env_vars = sum(len(service.env_variables) for service in services)
            
            # Log detailed detection results for debugging
            if services:
                logger.info(f"✅ Detection complete: {len(services)} services found in {detection_time_ms:.0f}ms")
                for service in services:
                    deployment = getattr(service, 'deployment_target', 'unknown')
                    logger.info(f"   📦 {service.service_name} ({service.npm_package or 'no-package'}) - {deployment} - {len(service.env_variables)} env vars")
            else:
                logger.info(f"✅ Detection complete: No services detected in {detection_time_ms:.0f}ms")
            
            result = ThirdPartyDetectionResult(
                services=services,
                total_services=len(services),
                total_env_vars=total_env_vars,
                detection_time_ms=detection_time_ms
            )
            
            return result
            
        except Exception as e:
            logger.error(f"❌ Third-party detection failed: {e}", exc_info=True)
            
            # Return empty result on failure (fail gracefully)
            detection_time_ms = (time.time() - start_time) * 1000
            return ThirdPartyDetectionResult(
                services=[],
                total_services=0,
                total_env_vars=0,
                detection_time_ms=detection_time_ms
            )
    
    @staticmethod
    def _parse_detection_response(response: str) -> List[DetectedService]:
        """
        Parse AI response into structured DetectedService objects.
        
        Args:
            response: AI response (expected to be JSON array)
            
        Returns:
            List of DetectedService objects
            
        Raises:
            ValueError: If response is not valid JSON
        """
        try:
            # Clean response (remove markdown code blocks if present)
            cleaned_response = response.strip()
            if cleaned_response.startswith("```json"):
                cleaned_response = cleaned_response[7:]
            if cleaned_response.startswith("```"):
                cleaned_response = cleaned_response[3:]
            if cleaned_response.endswith("```"):
                cleaned_response = cleaned_response[:-3]
            cleaned_response = cleaned_response.strip()
            
            # Parse JSON
            parsed_data = json.loads(cleaned_response)
            
            # Handle both array and object responses
            if isinstance(parsed_data, dict):
                if "services" in parsed_data:
                    parsed_data = parsed_data["services"]
                else:
                    # Single service object
                    parsed_data = [parsed_data]
            
            if not isinstance(parsed_data, list):
                logger.warning(f"⚠️ Unexpected response format: {type(parsed_data)}")
                return []
            
            # Validate and create DetectedService objects
            services = []
            for item in parsed_data:
                try:
                    service = DetectedService(**item)
                    services.append(service)
                except Exception as e:
                    logger.warning(f"⚠️ Skipping invalid service entry: {e}")
                    continue
            
            return services
            
        except json.JSONDecodeError as e:
            logger.error(f"❌ Failed to parse JSON response: {e}")
            logger.debug(f"Raw response: {response[:500]}")
            return []
        except Exception as e:
            logger.error(f"❌ Unexpected error parsing response: {e}")
            return []


# Singleton instance
third_party_detection_service = ThirdPartyDetectionService()

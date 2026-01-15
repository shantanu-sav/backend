"""
Unit tests for third-party detection service
"""
import pytest
import json
from app.services.v1.third_party_detection_service import ThirdPartyDetectionService, third_party_detection_service
from app.schemas.v1.third_party import DetectedService, ThirdPartyDetectionResult
from app.prompts.v1.third_party_detection_prompt import ThirdPartyDetectionPrompt


class TestThirdPartyDetectionService:
    """Test third-party detection service"""
    
    def test_build_detection_prompt(self):
        """Test detection prompt building"""
        user_prompt = "Build payment system with Stripe"
        prompt = ThirdPartyDetectionPrompt.build_detection_prompt(user_prompt)
        
        assert "Stripe" in prompt
        assert "payment" in prompt.lower()
        assert "JSON array" in prompt
        assert "env_variables" in prompt
    
    def test_parse_detection_response_valid_json(self):
        """Test parsing valid JSON response"""
        response = json.dumps([
            {
                "service_name": "Stripe",
                "npm_package": "stripe",
                "env_variables": ["STRIPE_SECRET_KEY", "STRIPE_PUBLIC_KEY"],
                "credential_message": "Get from https://dashboard.stripe.com/apikeys",
                "setup_code_summary": "Initialize Stripe client"
            }
        ])
        
        services = ThirdPartyDetectionService._parse_detection_response(response)
        
        assert len(services) == 1
        assert services[0].service_name == "Stripe"
        assert services[0].npm_package == "stripe"
        assert len(services[0].env_variables) == 2
        assert "STRIPE_SECRET_KEY" in services[0].env_variables
    
    def test_parse_detection_response_empty_array(self):
        """Test parsing empty array (no services detected)"""
        response = "[]"
        services = ThirdPartyDetectionService._parse_detection_response(response)
        
        assert len(services) == 0
    
    def test_parse_detection_response_with_markdown(self):
        """Test parsing response with markdown code blocks"""
        response = """```json
[
    {
        "service_name": "Twilio",
        "npm_package": "twilio",
        "env_variables": ["TWILIO_ACCOUNT_SID", "TWILIO_AUTH_TOKEN"],
        "credential_message": "Get from https://console.twilio.com"
    }
]
```"""
        
        services = ThirdPartyDetectionService._parse_detection_response(response)
        
        assert len(services) == 1
        assert services[0].service_name == "Twilio"
    
    def test_parse_detection_response_invalid_json(self):
        """Test parsing invalid JSON returns empty list"""
        response = "This is not valid JSON"
        services = ThirdPartyDetectionService._parse_detection_response(response)
        
        assert len(services) == 0
    
    def test_parse_detection_response_missing_fields(self):
        """Test parsing response with missing required fields"""
        response = json.dumps([
            {
                "service_name": "Redis",
                # Missing other fields
            }
        ])
        
        # Should skip invalid entries gracefully
        services = ThirdPartyDetectionService._parse_detection_response(response)
        assert len(services) == 0
    
    def test_parse_detection_response_multiple_services(self):
        """Test parsing multiple services"""
        response = json.dumps([
            {
                "service_name": "Stripe",
                "npm_package": "stripe",
                "env_variables": ["STRIPE_SECRET_KEY"],
                "credential_message": "Get from Stripe dashboard"
            },
            {
                "service_name": "Twilio",
                "npm_package": "twilio",
                "env_variables": ["TWILIO_ACCOUNT_SID"],
                "credential_message": "Get from Twilio console"
            }
        ])
        
        services = ThirdPartyDetectionService._parse_detection_response(response)
        
        assert len(services) == 2
        assert services[0].service_name == "Stripe"
        assert services[1].service_name == "Twilio"
    
    def test_singleton_instance(self):
        """Test singleton instance exists"""
        assert third_party_detection_service is not None
        assert isinstance(third_party_detection_service, ThirdPartyDetectionService)


class TestDetectedServiceSchema:
    """Test DetectedService Pydantic schema"""
    
    def test_valid_service(self):
        """Test creating valid DetectedService"""
        service = DetectedService(
            service_name="Stripe",
            npm_package="stripe",
            env_variables=["STRIPE_SECRET_KEY"],
            credential_message="Get from dashboard"
        )
        
        assert service.service_name == "Stripe"
        assert service.npm_package == "stripe"
        assert len(service.env_variables) == 1
    
    def test_service_with_optional_fields(self):
        """Test service with optional fields"""
        service = DetectedService(
            service_name="Custom API",
            credential_message="Contact admin"
        )
        
        assert service.service_name == "Custom API"
        assert service.npm_package is None
        assert len(service.env_variables) == 0


class TestThirdPartyDetectionResult:
    """Test ThirdPartyDetectionResult schema"""
    
    def test_empty_result(self):
        """Test empty detection result"""
        result = ThirdPartyDetectionResult()
        
        assert result.total_services == 0
        assert result.total_env_vars == 0
        assert len(result.services) == 0
    
    def test_result_with_services(self):
        """Test result with detected services"""
        services = [
            DetectedService(
                service_name="Stripe",
                npm_package="stripe",
                env_variables=["STRIPE_SECRET_KEY", "STRIPE_PUBLIC_KEY"],
                credential_message="Get from Stripe"
            ),
            DetectedService(
                service_name="Twilio",
                npm_package="twilio",
                env_variables=["TWILIO_SID"],
                credential_message="Get from Twilio"
            )
        ]
        
        result = ThirdPartyDetectionResult(
            services=services,
            total_services=2,
            total_env_vars=3,
            detection_time_ms=500.5
        )
        
        assert result.total_services == 2
        assert result.total_env_vars == 3
        assert result.detection_time_ms == 500.5
        assert len(result.services) == 2


if __name__ == "__main__":
    pytest.main([__file__, "-v"])

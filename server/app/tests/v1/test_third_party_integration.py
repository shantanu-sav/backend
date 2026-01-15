"""
Integration test example for third-party detection

This file demonstrates how the third-party detection works end-to-end.
Run this manually to test with real AI models (requires API keys).
"""
import asyncio
import logging
from app.services.v1.third_party_detection_service import third_party_detection_service

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


async def test_stripe_detection():
    """Test Stripe detection"""
    print("\n" + "="*80)
    print("TEST 1: Stripe Payment Detection")
    print("="*80)
    
    prompt = "Build a payment system with Stripe integration"
    print(f"Prompt: {prompt}\n")
    
    result = await asyncio.to_thread(
        third_party_detection_service.detect_integrations,
        user_prompt=prompt,
        preferred_model="openai"
    )
    
    print(f"✅ Detection complete in {result.detection_time_ms:.0f}ms")
    print(f"   Services found: {result.total_services}")
    print(f"   Total env vars: {result.total_env_vars}\n")
    
    for service in result.services:
        print(f"📦 {service.service_name}")
        print(f"   Package: {service.npm_package}")
        print(f"   Env vars: {', '.join(service.env_variables)}")
        print(f"   Credentials: {service.credential_message}")
        print()


async def test_multiple_services():
    """Test multiple service detection"""
    print("\n" + "="*80)
    print("TEST 2: Multiple Services Detection")
    print("="*80)
    
    prompt = "Build e-commerce site with Stripe payments and Twilio SMS notifications"
    print(f"Prompt: {prompt}\n")
    
    result = await asyncio.to_thread(
        third_party_detection_service.detect_integrations,
        user_prompt=prompt,
        preferred_model="openai"
    )
    
    print(f"✅ Detection complete in {result.detection_time_ms:.0f}ms")
    print(f"   Services found: {result.total_services}")
    print(f"   Total env vars: {result.total_env_vars}\n")
    
    for service in result.services:
        print(f"📦 {service.service_name}")
        print(f"   Package: {service.npm_package}")
        print(f"   Env vars: {', '.join(service.env_variables)}")
        print(f"   Credentials: {service.credential_message}")
        print()


async def test_no_integrations():
    """Test prompt with no integrations"""
    print("\n" + "="*80)
    print("TEST 3: No Integrations")
    print("="*80)
    
    prompt = "Build a simple portfolio website with React"
    print(f"Prompt: {prompt}\n")
    
    result = await asyncio.to_thread(
        third_party_detection_service.detect_integrations,
        user_prompt=prompt,
        preferred_model="openai"
    )
    
    print(f"✅ Detection complete in {result.detection_time_ms:.0f}ms")
    print(f"   Services found: {result.total_services}")
    
    if result.total_services == 0:
        print("   ✓ Correctly detected no third-party services")
    print()


async def test_database_integration():
    """Test database integration detection"""
    print("\n" + "="*80)
    print("TEST 4: Database Integration")
    print("="*80)
    
    prompt = "Connect to MongoDB database and Redis cache"
    print(f"Prompt: {prompt}\n")
    
    result = await asyncio.to_thread(
        third_party_detection_service.detect_integrations,
        user_prompt=prompt,
        preferred_model="openai"
    )
    
    print(f"✅ Detection complete in {result.detection_time_ms:.0f}ms")
    print(f"   Services found: {result.total_services}")
    print(f"   Total env vars: {result.total_env_vars}\n")
    
    for service in result.services:
        print(f"📦 {service.service_name}")
        print(f"   Package: {service.npm_package}")
        print(f"   Env vars: {', '.join(service.env_variables)}")
        print(f"   Credentials: {service.credential_message}")
        print()


async def main():
    """Run all integration tests"""
    print("\n🧪 Third-Party Detection Integration Tests")
    print("=" * 80)
    print("This will test the detection service with real AI models")
    print("Make sure you have API keys configured in your environment")
    print("=" * 80)
    
    try:
        await test_stripe_detection()
        await test_multiple_services()
        await test_no_integrations()
        await test_database_integration()
        
        print("\n" + "="*80)
        print("✅ All integration tests completed successfully!")
        print("="*80)
        
    except Exception as e:
        print(f"\n❌ Integration test failed: {e}")
        import traceback
        traceback.print_exc()


if __name__ == "__main__":
    # Run the integration tests
    asyncio.run(main())

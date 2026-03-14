#!/usr/bin/env python3
"""
100 Integration Tests for Intent Agent
Tests the full end-to-end classification with real LLM calls
"""

import sys
import time
import statistics
import requests
from typing import List, Dict, Any

# Server configuration
BASE_URL = "http://localhost:8000"
INTENT_ENDPOINT = f"{BASE_URL}/test/intent"

# 100 Comprehensive Test Cases
TEST_CASES = [
    # ==================== E-COMMERCE (10 tests) ====================
    {
        "id": 1,
        "category": "ecommerce",
        "prompt": "Build an online store for handmade jewelry with Stripe payments",
        "expected": {"intent": "new_project", "business_type": "ecommerce", "needs_backend": True, "needs_database": True}
    },
    {
        "id": 2,
        "category": "ecommerce",
        "prompt": "Create a bookstore website with shopping cart and PayPal integration",
        "expected": {"intent": "new_project", "business_type": "ecommerce", "needs_backend": True, "needs_database": True}
    },
    {
        "id": 3,
        "category": "ecommerce",
        "prompt": "I need an electronics shop with product reviews and wishlist feature",
        "expected": {"intent": "new_project", "business_type": "ecommerce", "needs_backend": True, "needs_database": True}
    },
    {
        "id": 4,
        "category": "ecommerce",
        "prompt": "Build a fashion boutique with inventory management and Stripe subscriptions",
        "expected": {"intent": "new_project", "business_type": "ecommerce", "needs_backend": True, "needs_database": True}
    },
    {
        "id": 5,
        "category": "ecommerce",
        "prompt": "Create a simple product catalog for my craft store, no checkout needed",
        "expected": {"intent": "new_project", "business_type": "ecommerce", "needs_backend": False, "needs_database": False}
    },
    {
        "id": 6,
        "category": "ecommerce",
        "prompt": "Build a marketplace for vintage items with seller dashboards",
        "expected": {"intent": "new_project", "business_type": "marketplace", "needs_backend": True, "needs_database": True}
    },
    {
        "id": 7,
        "category": "ecommerce",
        "prompt": "I want a pet supplies store with subscription boxes and auto-reorder",
        "expected": {"intent": "new_project", "business_type": "ecommerce", "needs_backend": True, "needs_database": True}
    },
    {
        "id": 8,
        "category": "ecommerce",
        "prompt": "Create a grocery delivery platform with real-time order tracking",
        "expected": {"intent": "new_project", "business_type": "ecommerce", "needs_backend": True, "needs_database": True}
    },
    {
        "id": 9,
        "category": "ecommerce",
        "prompt": "Build an organic food store with farmer profiles and seasonal products",
        "expected": {"intent": "new_project", "business_type": "ecommerce", "needs_backend": True, "needs_database": True}
    },
    {
        "id": 10,
        "category": "ecommerce",
        "prompt": "I need a merch store for my band with limited edition drops",
        "expected": {"intent": "new_project", "business_type": "ecommerce", "needs_backend": True, "needs_database": True}
    },
    
    # ==================== PORTFOLIO (10 tests) ====================
    {
        "id": 11,
        "category": "portfolio",
        "prompt": "Create a photography portfolio with dark theme and minimal design",
        "expected": {"intent": "new_project", "business_type": "portfolio", "needs_backend": False, "needs_database": False, "complexity": "simple"}
    },
    {
        "id": 12,
        "category": "portfolio",
        "prompt": "I need a developer portfolio showcasing my GitHub projects",
        "expected": {"intent": "new_project", "business_type": "portfolio", "needs_backend": False, "needs_database": False}
    },
    {
        "id": 13,
        "category": "portfolio",
        "prompt": "Build a creative portfolio for my design work with case studies",
        "expected": {"intent": "new_project", "business_type": "portfolio", "needs_backend": False, "needs_database": False}
    },
    {
        "id": 14,
        "category": "portfolio",
        "prompt": "Create a video production portfolio with embedded Vimeo videos",
        "expected": {"intent": "new_project", "business_type": "portfolio", "needs_backend": False, "needs_database": False}
    },
    {
        "id": 15,
        "category": "portfolio",
        "prompt": "I want a writing portfolio with blog integration and newsletter signup",
        "expected": {"intent": "new_project", "business_type": "portfolio", "needs_backend": False, "needs_database": False}
    },
    {
        "id": 16,
        "category": "portfolio",
        "prompt": "Build an architecture portfolio with 3D model viewers",
        "expected": {"intent": "new_project", "business_type": "portfolio", "needs_backend": False, "needs_database": False}
    },
    {
        "id": 17,
        "category": "portfolio",
        "prompt": "Create an artist portfolio with gallery and contact form",
        "expected": {"intent": "new_project", "business_type": "portfolio", "needs_backend": False, "needs_database": False}
    },
    {
        "id": 18,
        "category": "portfolio",
        "prompt": "I need a music producer portfolio with audio samples",
        "expected": {"intent": "new_project", "business_type": "portfolio", "needs_backend": False, "needs_database": False}
    },
    {
        "id": 19,
        "category": "portfolio",
        "prompt": "Build a UX designer portfolio with interactive prototypes",
        "expected": {"intent": "new_project", "business_type": "portfolio", "needs_backend": False, "needs_database": False}
    },
    {
        "id": 20,
        "category": "portfolio",
        "prompt": "Create a chef portfolio with recipe cards and cooking videos",
        "expected": {"intent": "new_project", "business_type": "portfolio", "needs_backend": False, "needs_database": False}
    },
    
    # ==================== SAAS (10 tests) ====================
    {
        "id": 21,
        "category": "saas",
        "prompt": "Build a project management tool with team collaboration features",
        "expected": {"intent": "new_project", "business_type": "saas", "needs_backend": True, "needs_database": True, "complexity": "complex"}
    },
    {
        "id": 22,
        "category": "saas",
        "prompt": "Create a CRM dashboard with contact management and analytics",
        "expected": {"intent": "new_project", "business_type": "saas", "needs_backend": True, "needs_database": True}
    },
    {
        "id": 23,
        "category": "saas",
        "prompt": "I need an invoicing platform with Stripe billing and subscriptions",
        "expected": {"intent": "new_project", "business_type": "saas", "needs_backend": True, "needs_database": True}
    },
    {
        "id": 24,
        "category": "saas",
        "prompt": "Build a time tracking app with team reports and export to CSV",
        "expected": {"intent": "new_project", "business_type": "saas", "needs_backend": True, "needs_database": True}
    },
    {
        "id": 25,
        "category": "saas",
        "prompt": "Create a social media scheduler with multi-account support",
        "expected": {"intent": "new_project", "business_type": "saas", "needs_backend": True, "needs_database": True}
    },
    {
        "id": 26,
        "category": "saas",
        "prompt": "I want a helpdesk platform with ticket management and live chat",
        "expected": {"intent": "new_project", "business_type": "saas", "needs_backend": True, "needs_database": True}
    },
    {
        "id": 27,
        "category": "saas",
        "prompt": "Build an email marketing tool with campaign analytics",
        "expected": {"intent": "new_project", "business_type": "saas", "needs_backend": True, "needs_database": True}
    },
    {
        "id": 28,
        "category": "saas",
        "prompt": "Create a form builder with conditional logic and integrations",
        "expected": {"intent": "new_project", "business_type": "saas", "needs_backend": True, "needs_database": True}
    },
    {
        "id": 29,
        "category": "saas",
        "prompt": "I need a booking management system for service businesses",
        "expected": {"intent": "new_project", "business_type": "saas", "needs_backend": True, "needs_database": True}
    },
    {
        "id": 30,
        "category": "saas",
        "prompt": "Build a knowledge base platform with search and categories",
        "expected": {"intent": "new_project", "business_type": "saas", "needs_backend": True, "needs_database": True}
    },
    
    # ==================== RESTAURANT (10 tests) ====================
    {
        "id": 31,
        "category": "restaurant",
        "prompt": "Create a restaurant website with online table reservations",
        "expected": {"intent": "new_project", "business_type": "restaurant", "needs_backend": True, "needs_database": True}
    },
    {
        "id": 32,
        "category": "restaurant",
        "prompt": "Build a pizza delivery site with online ordering and payment",
        "expected": {"intent": "new_project", "business_type": "restaurant", "needs_backend": True, "needs_database": True}
    },
    {
        "id": 33,
        "category": "restaurant",
        "prompt": "I need a cafe website with menu display and contact form",
        "expected": {"intent": "new_project", "business_type": "restaurant", "needs_backend": False, "needs_database": False}
    },
    {
        "id": 34,
        "category": "restaurant",
        "prompt": "Create a fine dining restaurant site with chef profiles and wine list",
        "expected": {"intent": "new_project", "business_type": "restaurant", "needs_backend": False, "needs_database": False}
    },
    {
        "id": 35,
        "category": "restaurant",
        "prompt": "Build a food truck website with live location tracking",
        "expected": {"intent": "new_project", "business_type": "restaurant", "needs_backend": True, "needs_database": True}
    },
    {
        "id": 36,
        "category": "restaurant",
        "prompt": "I want a sushi restaurant with online ordering and loyalty program",
        "expected": {"intent": "new_project", "business_type": "restaurant", "needs_backend": True, "needs_database": True}
    },
    {
        "id": 37,
        "category": "restaurant",
        "prompt": "Create a bakery website showcasing daily specials and pre-orders",
        "expected": {"intent": "new_project", "business_type": "restaurant", "needs_backend": True, "needs_database": True}
    },
    {
        "id": 38,
        "category": "restaurant",
        "prompt": "Build a brunch spot website with waitlist management",
        "expected": {"intent": "new_project", "business_type": "restaurant", "needs_backend": True, "needs_database": True}
    },
    {
        "id": 39,
        "category": "restaurant",
        "prompt": "I need a steakhouse site with private dining room bookings",
        "expected": {"intent": "new_project", "business_type": "restaurant", "needs_backend": True, "needs_database": True}
    },
    {
        "id": 40,
        "category": "restaurant",
        "prompt": "Create a vegan restaurant website with nutritional information",
        "expected": {"intent": "new_project", "business_type": "restaurant", "needs_backend": False, "needs_database": False}
    },
    
    # ==================== BLOG/CONTENT (10 tests) ====================
    {
        "id": 41,
        "category": "blog",
        "prompt": "Build a personal blog about travel adventures",
        "expected": {"intent": "new_project", "business_type": "blog", "complexity": "simple"}
    },
    {
        "id": 42,
        "category": "blog",
        "prompt": "Create a tech blog with code syntax highlighting",
        "expected": {"intent": "new_project", "business_type": "blog"}
    },
    {
        "id": 43,
        "category": "blog",
        "prompt": "I need a food blog with recipe cards and ratings",
        "expected": {"intent": "new_project", "business_type": "blog", "needs_backend": True, "needs_database": True}
    },
    {
        "id": 44,
        "category": "blog",
        "prompt": "Build a fashion blog with Instagram integration",
        "expected": {"intent": "new_project", "business_type": "blog"}
    },
    {
        "id": 45,
        "category": "blog",
        "prompt": "Create a parenting blog with newsletter and comments",
        "expected": {"intent": "new_project", "business_type": "blog", "needs_backend": True}
    },
    {
        "id": 46,
        "category": "blog",
        "prompt": "I want a photography blog with image galleries",
        "expected": {"intent": "new_project", "business_type": "blog"}
    },
    {
        "id": 47,
        "category": "blog",
        "prompt": "Build a minimalist writing blog with dark mode",
        "expected": {"intent": "new_project", "business_type": "blog", "complexity": "simple"}
    },
    {
        "id": 48,
        "category": "blog",
        "prompt": "Create a gaming blog with video embeds and Twitch integration",
        "expected": {"intent": "new_project", "business_type": "blog"}
    },
    {
        "id": 49,
        "category": "blog",
        "prompt": "I need a finance blog with stock charts and analysis",
        "expected": {"intent": "new_project", "business_type": "blog"}
    },
    {
        "id": 50,
        "category": "blog",
        "prompt": "Build a wellness blog with meditation guides and resources",
        "expected": {"intent": "new_project", "business_type": "blog"}
    },
    
    # ==================== LANDING PAGES (10 tests) ====================
    {
        "id": 51,
        "category": "landing",
        "prompt": "Create a product launch landing page with email capture",
        "expected": {"intent": "new_project", "business_type": "landing", "complexity": "simple"}
    },
    {
        "id": 52,
        "category": "landing",
        "prompt": "Build a SaaS landing page with pricing tiers and demo video",
        "expected": {"intent": "new_project", "business_type": "landing"}
    },
    {
        "id": 53,
        "category": "landing",
        "prompt": "I need a webinar registration landing page",
        "expected": {"intent": "new_project", "business_type": "landing", "complexity": "simple"}
    },
    {
        "id": 54,
        "category": "landing",
        "prompt": "Create an app download page with app store badges",
        "expected": {"intent": "new_project", "business_type": "landing", "complexity": "simple"}
    },
    {
        "id": 55,
        "category": "landing",
        "prompt": "Build a coming soon page with countdown timer",
        "expected": {"intent": "new_project", "business_type": "landing", "complexity": "simple"}
    },
    {
        "id": 56,
        "category": "landing",
        "prompt": "I want an ebook download landing page with lead magnet",
        "expected": {"intent": "new_project", "business_type": "landing", "complexity": "simple"}
    },
    {
        "id": 57,
        "category": "landing",
        "prompt": "Create a black Friday sale landing page with urgency timer",
        "expected": {"intent": "new_project", "business_type": "landing", "complexity": "simple"}
    },
    {
        "id": 58,
        "category": "landing",
        "prompt": "Build a course enrollment landing page with testimonials",
        "expected": {"intent": "new_project", "business_type": "landing"}
    },
    {
        "id": 59,
        "category": "landing",
        "prompt": "I need a consultation booking landing page for my service",
        "expected": {"intent": "new_project", "business_type": "landing"}
    },
    {
        "id": 60,
        "category": "landing",
        "prompt": "Create a newsletter signup page with social proof",
        "expected": {"intent": "new_project", "business_type": "landing", "complexity": "simple"}
    },
    
    # ==================== FITNESS/HEALTH (5 tests) ====================
    {
        "id": 61,
        "category": "fitness",
        "prompt": "Build a gym website with class schedules and membership signup",
        "expected": {"intent": "new_project", "business_type": "fitness", "needs_backend": True, "needs_database": True}
    },
    {
        "id": 62,
        "category": "fitness",
        "prompt": "Create a yoga studio site with online booking and instructor bios",
        "expected": {"intent": "new_project", "business_type": "fitness", "needs_backend": True, "needs_database": True}
    },
    {
        "id": 63,
        "category": "fitness",
        "prompt": "I need a personal trainer website with client portal",
        "expected": {"intent": "new_project", "business_type": "fitness", "needs_backend": True, "needs_database": True}
    },
    {
        "id": 64,
        "category": "fitness",
        "prompt": "Build a CrossFit gym site with workout tracking",
        "expected": {"intent": "new_project", "business_type": "fitness", "needs_backend": True, "needs_database": True}
    },
    {
        "id": 65,
        "category": "fitness",
        "prompt": "Create a wellness center with appointment booking and packages",
        "expected": {"intent": "new_project", "business_type": "fitness", "needs_backend": True, "needs_database": True}
    },
    
    # ==================== EDUCATION (5 tests) ====================
    {
        "id": 66,
        "category": "education",
        "prompt": "Build an online course platform with video lessons and quizzes",
        "expected": {"intent": "new_project", "business_type": "education", "needs_backend": True, "needs_database": True}
    },
    {
        "id": 67,
        "category": "education",
        "prompt": "Create a tutoring website with booking and payment",
        "expected": {"intent": "new_project", "business_type": "education", "needs_backend": True, "needs_database": True}
    },
    {
        "id": 68,
        "category": "education",
        "prompt": "I need a school website with calendar and announcements",
        "expected": {"intent": "new_project", "business_type": "education", "needs_backend": True, "needs_database": True}
    },
    {
        "id": 69,
        "category": "education",
        "prompt": "Build a language learning platform with flashcards",
        "expected": {"intent": "new_project", "business_type": "education", "needs_backend": True, "needs_database": True}
    },
    {
        "id": 70,
        "category": "education",
        "prompt": "Create a coding bootcamp site with curriculum and enrollment",
        "expected": {"intent": "new_project", "business_type": "education", "needs_backend": True, "needs_database": True}
    },
    
    # ==================== NONPROFIT/EVENT (5 tests) ====================
    {
        "id": 71,
        "category": "nonprofit",
        "prompt": "Build a charity website with donation processing",
        "expected": {"intent": "new_project", "business_type": "nonprofit", "needs_backend": True, "needs_database": True}
    },
    {
        "id": 72,
        "category": "nonprofit",
        "prompt": "Create an environmental nonprofit site with volunteer signup",
        "expected": {"intent": "new_project", "business_type": "nonprofit", "needs_backend": True, "needs_database": True}
    },
    {
        "id": 73,
        "category": "event",
        "prompt": "I need a conference website with ticket sales and schedule",
        "expected": {"intent": "new_project", "business_type": "event", "needs_backend": True, "needs_database": True}
    },
    {
        "id": 74,
        "category": "event",
        "prompt": "Build a wedding website with RSVP and gift registry",
        "expected": {"intent": "new_project", "business_type": "event", "needs_backend": True, "needs_database": True}
    },
    {
        "id": 75,
        "category": "event",
        "prompt": "Create a music festival site with lineup and map",
        "expected": {"intent": "new_project", "business_type": "event", "needs_backend": False, "needs_database": False}
    },
    
    # ==================== REAL ESTATE/AGENCY (5 tests) ====================
    {
        "id": 76,
        "category": "realestate",
        "prompt": "Build a real estate website with property listings and search",
        "expected": {"intent": "new_project", "business_type": "realestate", "needs_backend": True, "needs_database": True}
    },
    {
        "id": 77,
        "category": "realestate",
        "prompt": "Create a property management site with tenant portal",
        "expected": {"intent": "new_project", "business_type": "realestate", "needs_backend": True, "needs_database": True}
    },
    {
        "id": 78,
        "category": "agency",
        "prompt": "I need a marketing agency website with case studies",
        "expected": {"intent": "new_project", "business_type": "agency", "needs_backend": False, "needs_database": False}
    },
    {
        "id": 79,
        "category": "agency",
        "prompt": "Build a creative agency site with portfolio and contact form",
        "expected": {"intent": "new_project", "business_type": "agency", "needs_backend": False, "needs_database": False}
    },
    {
        "id": 80,
        "category": "agency",
        "prompt": "Create a recruitment agency platform with job board",
        "expected": {"intent": "new_project", "business_type": "agency", "needs_backend": True, "needs_database": True}
    },
    
    # ==================== PLAN MODE (5 tests) ====================
    {
        "id": 81,
        "category": "plan",
        "prompt": "Help me plan out a SaaS dashboard with billing and analytics",
        "expected": {"intent": "plan", "valid_prompt": True}
    },
    {
        "id": 82,
        "category": "plan",
        "prompt": "Let's discuss ideas for a marketplace platform",
        "expected": {"intent": "plan", "valid_prompt": True}
    },
    {
        "id": 83,
        "category": "plan",
        "prompt": "What would you recommend for a social media app?",
        "expected": {"intent": "plan", "valid_prompt": True}
    },
    {
        "id": 84,
        "category": "plan",
        "prompt": "I'm thinking about building a community platform, what features should I include?",
        "expected": {"intent": "plan", "valid_prompt": True}
    },
    {
        "id": 85,
        "category": "plan",
        "prompt": "Help me brainstorm a booking system for my business",
        "expected": {"intent": "plan", "valid_prompt": True}
    },
    
    # ==================== FRONTEND_ONLY (5 tests) ====================
    {
        "id": 86,
        "category": "frontend_only",
        "prompt": "Change the homepage button colors to blue and make navigation sticky",
        "expected": {"intent": "frontend_only", "complexity": "simple"}
    },
    {
        "id": 87,
        "category": "frontend_only",
        "prompt": "Update the hero section font size and add animations",
        "expected": {"intent": "frontend_only", "complexity": "simple"}
    },
    {
        "id": 88,
        "category": "frontend_only",
        "prompt": "Redesign the pricing page with gradient backgrounds",
        "expected": {"intent": "frontend_only"}
    },
    {
        "id": 89,
        "category": "frontend_only",
        "prompt": "Add a modal popup for newsletter signup on the homepage",
        "expected": {"intent": "frontend_only"}
    },
    {
        "id": 90,
        "category": "frontend_only",
        "prompt": "Make the website mobile responsive and fix padding issues",
        "expected": {"intent": "frontend_only"}
    },
    
    # ==================== INVALID/EDGE CASES (10 tests) ====================
    {
        "id": 91,
        "category": "invalid",
        "prompt": "Hello",
        "expected": {"valid_prompt": False, "intent": None}
    },
    {
        "id": 92,
        "category": "invalid",
        "prompt": "How are you?",
        "expected": {"valid_prompt": False, "intent": None}
    },
    {
        "id": 93,
        "category": "invalid",
        "prompt": "Should I use React or Vue?",
        "expected": {"valid_prompt": False, "intent": None}
    },
    {
        "id": 94,
        "category": "invalid",
        "prompt": "What's the best payment processor?",
        "expected": {"valid_prompt": False, "intent": None}
    },
    {
        "id": 95,
        "category": "invalid",
        "prompt": "Tell me about web development",
        "expected": {"valid_prompt": False, "intent": None}
    },
    {
        "id": 96,
        "category": "ambiguous",
        "prompt": "website",
        "expected": {"valid_prompt": True, "intent": "new_project", "complexity": "simple"}
    },
    {
        "id": 97,
        "category": "ambiguous",
        "prompt": "Build something cool",
        "expected": {"valid_prompt": True, "intent": "new_project"}
    },
    {
        "id": 98,
        "category": "marketplace",
        "prompt": "Build an Airbnb-like platform for boats",
        "expected": {"intent": "new_project", "business_type": "marketplace", "complexity": "complex", "needs_backend": True}
    },
    {
        "id": 99,
        "category": "hybrid",
        "prompt": "Gym website with merchandise store and class bookings",
        "expected": {"intent": "new_project", "business_type": "fitness", "needs_backend": True, "needs_database": True}
    },
    {
        "id": 100,
        "category": "directory",
        "prompt": "Create a business directory with search and filters",
        "expected": {"intent": "new_project", "business_type": "directory", "needs_backend": True, "needs_database": True}
    }
]


def check_server_health() -> bool:
    """Check if server is running"""
    try:
        response = requests.get(f"{BASE_URL}/health", timeout=5)
        return response.status_code == 200
    except:
        return False


def run_test(test: Dict[str, Any]) -> Dict[str, Any]:
    """Run a single test case"""
    start_time = time.time()
    
    try:
        response = requests.post(
            INTENT_ENDPOINT,
            json={"prompt": test["prompt"]},
            timeout=30
        )
        latency = time.time() - start_time
        
        if response.status_code != 200:
            return {
                "id": test["id"],
                "category": test["category"],
                "prompt": test["prompt"][:50] + "..." if len(test["prompt"]) > 50 else test["prompt"],
                "status": "FAIL",
                "error": f"HTTP {response.status_code}",
                "latency": latency
            }
        
        result = response.json()
        
        # Extract the actual intent output from the response
        if "result" in result:
            intent_output = result["result"]
        else:
            intent_output = result
        
        # Check expected values
        passed = True
        mismatches = []
        
        for key, expected_value in test["expected"].items():
            actual_value = intent_output.get(key)
            if actual_value != expected_value:
                passed = False
                mismatches.append(f"{key}: expected {expected_value}, got {actual_value}")
        
        return {
            "id": test["id"],
            "category": test["category"],
            "prompt": test["prompt"][:50] + "..." if len(test["prompt"]) > 50 else test["prompt"],
            "status": "PASS" if passed else "FAIL",
            "latency": latency,
            "mismatches": mismatches if mismatches else None,
            "result": intent_output
        }
        
    except Exception as e:
        return {
            "id": test["id"],
            "category": test["category"],
            "prompt": test["prompt"][:50] + "..." if len(test["prompt"]) > 50 else test["prompt"],
            "status": "ERROR",
            "error": str(e),
            "latency": time.time() - start_time
        }


def print_progress_bar(current: int, total: int, latency: float):
    """Print a progress bar"""
    percent = (current / total) * 100
    bar_length = 40
    filled = int(bar_length * current / total)
    bar = '█' * filled + '░' * (bar_length - filled)
    print(f'\r[{bar}] {current}/{total} ({percent:.1f}%) - Last: {latency:.2f}s', end='', flush=True)


def main():
    print("=" * 80)
    print("100 INTEGRATION TESTS FOR INTENT AGENT")
    print("=" * 80)
    print()
    
    # Check server
    print("Checking server health...", end=" ")
    if not check_server_health():
        print("❌ FAILED")
        print("\nERROR: Server is not running on", BASE_URL)
        print("Please start the server first:")
        print("  cd /Users/shantanu/agentic_vibe_backend/vibe_coder_backend/server")
        print("  PYTHONPATH=$PWD /Users/shantanu/agentic_vibe_backend/vibe_coder_backend/.venv/bin/uvicorn app.main:app --host 0.0.0.0 --port 8000")
        sys.exit(1)
    print("✅ OK")
    print()
    
    # Run tests
    print("Running 100 tests...")
    print()
    
    results = []
    latencies = []
    
    for i, test in enumerate(TEST_CASES, 1):
        result = run_test(test)
        results.append(result)
        
        if result["status"] in ["PASS", "FAIL"]:
            latencies.append(result["latency"])
            print_progress_bar(i, len(TEST_CASES), result["latency"])
    
    print()  # New line after progress bar
    print()
    
    # Analyze results
    passed = sum(1 for r in results if r["status"] == "PASS")
    failed = sum(1 for r in results if r["status"] == "FAIL")
    errors = sum(1 for r in results if r["status"] == "ERROR")
    
    print("=" * 80)
    print("SUMMARY")
    print("=" * 80)
    print(f"Total tests:  {len(results)}")
    print(f"Passed:       {passed} ({passed/len(results)*100:.1f}%)")
    print(f"Failed:       {failed} ({failed/len(results)*100:.1f}%)")
    print(f"Errors:       {errors} ({errors/len(results)*100:.1f}%)")
    print()
    
    # Latency statistics
    if latencies:
        print("LATENCY STATISTICS:")
        print(f"  Mean:     {statistics.mean(latencies):.2f}s")
        print(f"  Median:   {statistics.median(latencies):.2f}s")
        print(f"  Min:      {min(latencies):.2f}s")
        print(f"  Max:      {max(latencies):.2f}s")
        print(f"  Stdev:    {statistics.stdev(latencies):.2f}s" if len(latencies) > 1 else "  Stdev:    N/A")
        print(f"  P95:      {sorted(latencies)[int(len(latencies) * 0.95)]:.2f}s")
        print(f"  Total:    {sum(latencies):.2f}s")
        print()
    
    # Category breakdown
    category_stats = {}
    for result in results:
        cat = result.get("category", "unknown")
        if cat not in category_stats:
            category_stats[cat] = {"total": 0, "passed": 0}
        category_stats[cat]["total"] += 1
        if result["status"] == "PASS":
            category_stats[cat]["passed"] += 1
    
    print("CATEGORY BREAKDOWN:")
    for cat in sorted(category_stats.keys()):
        stats = category_stats[cat]
        pct = (stats["passed"] / stats["total"] * 100) if stats["total"] > 0 else 0
        print(f"  {cat:20s}: {stats['passed']:2d}/{stats['total']:2d} ({pct:5.1f}%)")
    print()
    
    # Show failures
    if failed > 0:
        print("=" * 80)
        print("FAILED TESTS:")
        print("=" * 80)
        for result in results:
            if result["status"] == "FAIL":
                print(f"\n[Test #{result['id']}] {result['category']}")
                print(f"  Prompt: {result['prompt']}")
                if result.get("mismatches"):
                    print(f"  Mismatches:")
                    for mismatch in result["mismatches"]:
                        print(f"    - {mismatch}")
        print()
    
    # Show errors
    if errors > 0:
        print("=" * 80)
        print("ERRORS:")
        print("=" * 80)
        for result in results:
            if result["status"] == "ERROR":
                print(f"\n[Test #{result['id']}]")
                print(f"  Error: {result.get('error', 'Unknown error')}")
        print()
    
    print("=" * 80)
    if passed == len(results):
        print("✅ ALL TESTS PASSED!")
    elif passed / len(results) >= 0.9:
        print("⚠️  MOST TESTS PASSED (90%+)")
    else:
        print("❌ MANY TESTS FAILED")
    print("=" * 80)


if __name__ == "__main__":
    main()

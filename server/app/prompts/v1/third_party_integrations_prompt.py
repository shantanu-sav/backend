"""
Third-Party Integrations Prompt - Injected when third_party_services detected
This module contains third-party service integration instructions that are dynamically added
to the main prompt when external services (Stripe, PayPal, SendGrid, etc.) are required.
"""

def get_third_party_context(third_party_services: list) -> str:
    """
    Build third-party integration context based on detected services
    
    Args:
        third_party_services: List of service objects with service_name, npm_package, env_variables, credential_message
        
    Returns:
        Formatted prompt string with service-specific instructions
    """
    if not third_party_services or len(third_party_services) == 0:
        return ""
    
    context = "\n\n" + "="*80 + "\n"
    context += "THIRD-PARTY SERVICE INTEGRATION REQUIRED\n"
    context += "="*80 + "\n\n"
    context += "DETECTED SERVICES:\n"
    
    for idx, service in enumerate(third_party_services, 1):
        context += f"\nService {idx}: {service.service_name}\n"
        if service.npm_package:
            context += f"  - NPM Package: {service.npm_package}\n"
        context += f"  - Environment Variables: {', '.join(service.env_variables)}\n"
        context += f"  - Credential Source: {service.credential_message}\n"
    
    context += "\n" + "="*80 + "\n"
    context += "THIRD-PARTY INTEGRATION REQUIREMENTS (ALL SERVICES)\n"
    context += "="*80 + "\n\n"
    
    context += """Apply these rules for ANY third-party service (Stripe, PayPal, SendGrid, Twilio, 
Google Analytics, AWS, Firebase, Auth0, etc.):

⚠️ CRITICAL: DON'T MIX FRONTEND & BACKEND SECRETS
- Stripe, Twilio, SendGrid → backend/.env ONLY (secret keys stay server-side)
- Mixpanel, Google Analytics, Intercom → client/.env ONLY (public tokens, VITE_ prefix)
- Firebase, Supabase → ONLY if user explicitly requests BOTH client + server SDKs, otherwise choose one side
- Default rule: Pick ONE side (frontend OR backend), not both unless specifically needed

─────────────────────────────────────────────────────────────────────────────
📦 PACKAGE INSTALLATION
─────────────────────────────────────────────────────────────────────────────
✓ Client (package.json): Add official npm package with current stable version
  Example: "stripe": "^14.0.0", "@sendgrid/mail": "^8.0.0"
  
✓ Backend (requirements.txt): Add Python SDK if backend integration needed
  Example: stripe==7.0.0, sendgrid==6.11.0, twilio==8.11.0
  Include: bcrypt==4.1.2, passlib==1.7.4, email-validator==2.1.0 (if auth)

─────────────────────────────────────────────────────────────────────────────
🔐 ENVIRONMENT VARIABLES (CRITICAL)
─────────────────────────────────────────────────────────────────────────────
✓ ALWAYS create .env.example files with placeholder values:
  - client/.env.example - Template for required frontend variables
  - backend/.env.example - Template for required backend variables (when backend exists)

✓ Client Environment (client/.env.example):
  - MUST use VITE_ prefix for frontend access
  - Use descriptive placeholder values
  - Format: VITE_[SERVICE]_[KEY_TYPE]=your_token_here
  - Examples:
    * VITE_MIXPANEL_TOKEN=your_mixpanel_token_here
    * VITE_GOOGLE_ANALYTICS_ID=your_ga_id_here
    * VITE_INTERCOM_APP_ID=your_intercom_id_here
    * VITE_FIREBASE_API_KEY=your_firebase_key_here

✓ Backend Environment (backend/.env.example - if backend needed):
  - NO VITE_ prefix for backend variables
  - Use descriptive placeholder values
  - Examples:
    * STRIPE_SECRET_KEY=your_stripe_secret_here
    * SENDGRID_API_KEY=your_sendgrid_key_here
    * AWS_ACCESS_KEY_ID=your_aws_key_here
    * JWT_SECRET_KEY=your_jwt_secret_here
    * DATABASE_URL=postgresql://user:pass@localhost:5432/dbname
  - NEVER include: POSTGRES_USER, POSTGRES_PASSWORD, POSTGRES_DB
    (these go in docker-compose.yml only)

─────────────────────────────────────────────────────────────────────────────
💳 SERVICE CONFIGURATION & CODE USAGE
─────────────────────────────────────────────────────────────────────────────
✓ ALWAYS use environment variables in code (NEVER hardcode tokens):
  
  Frontend (React/Vite):
  ```javascript
  import mixpanel from 'mixpanel-browser';
  
  // ✅ CORRECT - Load from environment variable
  const token = import.meta.env.VITE_MIXPANEL_TOKEN;
  if (token) {
    mixpanel.init(token, {
      debug: true,
      track_pageview: true,
      persistence: 'localStorage',
    });
  }
  ```
  
  ❌ WRONG - NEVER hardcode:
  ```javascript
  const MIXPANEL_TOKEN = 'YOUR_MIXPANEL_TOKEN'; // NEVER DO THIS
  mixpanel.init(MIXPANEL_TOKEN); // WRONG
  ```

✓ Create config file: client/src/config/[serviceName].js
  Structure:
  ```javascript
  // Check if service is properly configured
  export const isConfigured = () => {
    return !!import.meta.env.VITE_[SERVICE]_KEY;
  };
  
  // Initialize service client
  export const initService = () => {
    if (!isConfigured()) return null;
    return new ServiceSDK(import.meta.env.VITE_[SERVICE]_KEY);
  };
  
  export const serviceClient = initService();
  ```

✓ Component Integration:
  - ALWAYS check isConfigured() before using service
  - Show setup instructions if not configured
  - Display credential dashboard link in error state
  - Graceful fallback UI when service unavailable

─────────────────────────────────────────────────────────────────────────────
🔒 SECURITY & CREDENTIALS
─────────────────────────────────────────────────────────────────────────────
✓ NEVER hardcode:
  - API keys, secret keys, tokens
  - Price IDs, Product IDs, Plan IDs (use environment variables)
  - Database credentials
  - Service-specific identifiers

✓ Dynamic Loading:
  - All IDs from env: import.meta.env.VITE_STRIPE_PRICE_ID_MONTHLY
  - Backend secrets from config: settings.stripe_secret_key
  - Validate env vars at startup, fail fast if missing critical keys

✓ NEVER log or print sensitive data:
  - NO console.log() or print() with API keys, tokens, passwords
  - NO error messages exposing secrets
  - Sanitize logs: Log "API_KEY: ***" instead of actual value
  - For debugging: Only log masked values like "sk_test_****abcd"
  - Use proper logging levels (debug/info) without secrets in production

─────────────────────────────────────────────────────────────────────────────
🐳 DOCKER & DATABASE
─────────────────────────────────────────────────────────────────────────────
✓ docker-compose.yml:
  - REMOVE: "version: '3.8'" field (obsolete)
  - POSTGRES_* vars go in postgres service environment section ONLY
  - Backend service uses DATABASE_URL from .env file

✓ CORS Configuration (backend/app/main.py):
  - Add origins: ["http://localhost:3000", "http://localhost:5173"]
  - Place CORS middleware before route registration

─────────────────────────────────────────────────────────────────────────────
🔍 VERSION CONTROL (.gitignore)
─────────────────────────────────────────────────────────────────────────────
✓ Exclude: .env, node_modules/, __pycache__/, .pytest_cache/, *.log
✓ Include: .env.example, README.md, docker-compose.yml

═════════════════════════════════════════════════════════════════════════════

─────────────────────────────────────────────────────────────────────────────
⚠️ COMMON ISSUES PREVENTION (CRITICAL)
─────────────────────────────────────────────────────────────────────────────
✓ Environment Files:
  - ALWAYS create .env from .env.example (not just .env.example)
  - Document in README: "Copy .env.example to .env and fill values"
  - Fail fast if required env vars missing at startup

✓ Circular Imports (Python backend):
  - NEVER import from same module (e.g., auth.py importing from auth.py)
  - Keep __init__.py files minimal or empty
  - Use local imports inside functions if absolutely needed
  - Structure: utils → services → routes (one direction only)

✓ CORS Configuration:
  - Include ALL frontend origins: ["http://localhost:3000", "http://localhost:5173"]
  - Place CORS middleware BEFORE route registration
  - Document CORS_ORIGINS in .env.example

✓ Field Name Consistency:
  - Frontend camelCase ↔ Backend snake_case conversion required
  - Create serializer/transformer layer in frontend API service
  - Example: birthDate → birth_date before API call
  - Document field mapping in API service comments

✓ Response Schema Validation:
  - Ensure backend response fields match Pydantic schema exactly
  - Common issue: Database returns _id but schema expects id
  - Transform in service layer: Convert _id to id before returning
  - Use field_serializer or computed_field for transformations

✓ OpenAI Library Compatibility:
  - Use OpenAI >= 1.50.0 with httpx ~= 0.27.0 (compatible versions)
  - AVOID module-level OpenAI client initialization (causes httpx conflicts)
  - Use lazy loading pattern with get_openai_client() function
  - Example:
    ```python
    def get_openai_client():
        from openai import OpenAI
        return OpenAI(api_key=settings.openai_api_key)
    
    # In route/service:
    client = get_openai_client()
    response = client.chat.completions.create(...)
    ```

✓ Password Hashing (bcrypt):
  - Use bcrypt directly (bcrypt.hashpw/checkpw), NOT passlib wrapper
  - Validate password length: 8-72 characters (bcrypt 72-byte limit)
  - Add field_validator in Pydantic schema to enforce limits
  - Include deployed frontend URL in CORS origins (not just localhost)

✓ Phone Number Formatting (SMS/Twilio):
  - Store phone numbers in E.164 format: +[country code][number]
  - Example: +19062993949 (US), +442071234567 (UK)
  - Add format_phone_number() helper: Auto-detect US (10 digits) or add + prefix
  - Validate in Pydantic schema with field_validator (E.164 regex)
  - Ensure FROM/TO numbers different in .env (Twilio requirement)

Before completing, verify:
[ ] .env file created from .env.example (not just template)
[ ] No circular imports in Python backend code
[ ] CORS includes localhost:3000 AND localhost:5173 + deployed URL
[ ] Field name transformers added for camelCase ↔ snake_case
[ ] Response serializers convert _id to id consistently
[ ] OpenAI client uses lazy loading pattern (not module-level)
[ ] All package versions compatible (OpenAI 1.50+, httpx 0.27+)
[ ] bcrypt used directly with 8-72 character password validation
[ ] Phone numbers stored in E.164 format with validation helper

"""
    
    return context

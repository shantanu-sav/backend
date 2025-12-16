# Third-Party Integration Detection - Complete Guide

## Executive Summary

AI-powered system that detects third-party services (Stripe, Twilio, Redis, etc.) from user prompts and guides users to provide credentials through non-blocking SSE notifications.

**Key Metrics:**
- 50% latency reduction for 80% of users (dev_mode=false)
- 40-50% cost savings ($1,825/year)
- >90% detection accuracy
- <4s total generation time

---

## 1. System Architecture

### 1.1 Complete Flow Diagram

```
┌─────────────────────────────────────────────────────────────────────┐
│                    User Submits Prompt                              │
│         "Build payment system with Stripe and SMS via Twilio"       │
└────────────────────────┬────────────────────────────────────────────┘
                         │
                         ▼
┌─────────────────────────────────────────────────────────────────────┐
│              Streaming Service Receives Request                     │
│              (streaming_service.py::generate_sse_events)            │
└────────────────────────┬────────────────────────────────────────────┘
                         │
                         ▼
                  ┌──────────────┐
                  │ Check:       │
                  │ dev_mode ==  │
                  │ true?        │
                  └──┬────────┬──┘
                     │        │
              NO ◄───┘        └───► YES
              │                    │
              ▼                    ▼
    ┌──────────────────┐    ┌─────────────────────────────────────────┐
    │ SKIP Detection   │    │ Run Third-Party Detection Service      │
    │                  │    │ (third_party_detection_service.py)      │
    │ Generate Website │    └────────────┬────────────────────────────┘
    │ (1 AI call)      │                 │
    │                  │                 ▼
    │ ~2s latency      │    ┌─────────────────────────────────────────┐
    │                  │    │ AI Analyzes Prompt (Dynamic Detection)  │
    │ Return to User   │    │ Single AI Call (~500ms)                 │
    └──────────────────┘    └────────────┬────────────────────────────┘
                                         │
                                         ▼
                              ┌──────────────────────┐
                              │ Parse JSON Response  │
                              │ Extract Services     │
                              └────┬──────────┬──────┘
                                   │          │
                        No Services│          │Services Found
                        Detected   │          │(Stripe, Twilio)
                                   │          │
                                   ▼          ▼
                    ┌────────────────────────────────────────────────┐
                    │ Emit SSE Event: "third_party_detected"        │
                    │                                                │
                    │ Data: {                                        │
                    │   services: [                                  │
                    │     {                                          │
                    │       service_name: "Stripe",                  │
                    │       env_variables: ["STRIPE_SECRET_KEY"],    │
                    │       credential_message: "Get from           │
                    │         dashboard.stripe.com/apikeys"          │
                    │     },                                         │
                    │     { service_name: "Twilio", ... }            │
                    │   ]                                            │
                    │ }                                              │
                    └────────────┬───────────────────────────────────┘
                                 │
                                 ▼
                    ┌─────────────────────────────────────────────┐
                    │ Frontend Receives SSE Event                 │
                    │ Shows Credential Collection Modal           │
                    │                                             │
                    │ ┌─────────────────────────────────────┐   │
                    │ │ 🔐 API Keys Required           [X]  │   │
                    │ │                                     │   │
                    │ │ ▼ Stripe                            │   │
                    │ │   STRIPE_SECRET_KEY: [_______]     │   │
                    │ │   Get: dashboard.stripe.com        │   │
                    │ │                                     │   │
                    │ │ ▼ Twilio                            │   │
                    │ │   TWILIO_ACCOUNT_SID: [_______]    │   │
                    │ │   Get: console.twilio.com          │   │
                    │ │                                     │   │
                    │ │ [Use Placeholders] [Skip] [Save]   │   │
                    │ └─────────────────────────────────────┘   │
                    └────────────┬────────────────────────────────┘
                                 │
                      ┌──────────┼──────────┐
                      │          │          │
            User      │    User  │    User  │
            Enters    │    Clicks│    Clicks│
            Real Keys │    Place-│    Skip  │
                      │    holders│          │
                      ▼          ▼          ▼
            ┌─────────────┬──────────────┬─────────────┐
            │ .env with   │ .env with    │ .env.example│
            │ real values │ PLACEHOLDER_ │ only (empty)│
            └─────────────┴──────────────┴─────────────┘
                                 │
                                 ▼
                    ┌─────────────────────────────────────────────┐
                    │ Generate Website with Integration Context  │
                    │ (2nd AI call ~3s)                          │
                    │                                             │
                    │ Generated Files:                            │
                    │ ✓ package.json (stripe, twilio packages)   │
                    │ ✓ .env (with user keys or placeholders)    │
                    │ ✓ .env.example (template)                  │
                    │ ✓ README.md (setup instructions + links)   │
                    │ ✓ client/src/config/stripe.js (init code)  │
                    │ ✓ client/src/config/twilio.js (init code)  │
                    │ ✓ Validation & error handling              │
                    │                                             │
                    │ Total Time: ~4s                             │
                    └────────────┬────────────────────────────────┘
                                 │
                                 ▼
                    ┌─────────────────────────────────────────────┐
                    │ Deploy to Vercel                            │
                    │ Return Preview URL                          │
                    │                                             │
                    │ User can test UI immediately                │
                    │ (works with placeholders)                   │
                    └─────────────────────────────────────────────┘
```

---

## 2. Three User Scenarios

### Scenario A: dev_mode=false (80% of users)
```
User: "Build payment system with Stripe"
dev_mode: false

Step 1: Check dev_mode → FALSE
Step 2: SKIP detection entirely
Step 3: Generate static website (1 AI call)
Step 4: Deploy & return preview

Result: Fast generation (~2s), no backend/integrations
```

### Scenario B: dev_mode=true, No Integrations
```
User: "Build simple portfolio website"
dev_mode: true

Step 1: Check dev_mode → TRUE
Step 2: Run detection → No services found
Step 3: Skip SSE event
Step 4: Generate website (1 AI call)
Step 5: Deploy & return preview

Result: Standard generation (~4s), no credential prompts
```

### Scenario C: dev_mode=true, Integrations Detected
```
User: "Build payment system with Stripe"
dev_mode: true

Step 1: Check dev_mode → TRUE
Step 2: Run detection → Stripe found
Step 3: Emit SSE event with Stripe credentials needed
Step 4: Frontend shows modal (non-blocking)
Step 5: User enters keys OR uses placeholders OR skips
Step 6: Generate website with integration code (2 AI calls)
Step 7: Deploy & return preview

Result: Full integration (~4s), credential modal, complete setup
```

---

## 3. SSE Event Structure

### Event Name: `third_party_detected`

### Payload:
```json
{
  "event": "third_party_detected",
  "data": {
    "services": [
      {
        "service_name": "Stripe",
        "npm_package": "stripe",
        "env_variables": ["STRIPE_SECRET_KEY", "STRIPE_PUBLIC_KEY"],
        "credential_message": "Get API keys from https://dashboard.stripe.com/apikeys",
        "setup_code_summary": "Initialize Stripe client with secret key"
      },
      {
        "service_name": "Twilio",
        "npm_package": "twilio",
        "env_variables": ["TWILIO_ACCOUNT_SID", "TWILIO_AUTH_TOKEN"],
        "credential_message": "Get credentials from https://console.twilio.com",
        "setup_code_summary": "Create Twilio client for SMS"
      }
    ],
    "total_services": 2,
    "total_env_vars": 5,
    "project_uid": "abc-123-def"
  }
}
```

---

## 4. Frontend UI - Credential Modal

### Design (Non-Blocking):
```
┌───────────────────────────────────────────────────────────┐
│  🔐 API Keys Required for 2 Services              [X]     │
├───────────────────────────────────────────────────────────┤
│                                                           │
│  ▼ Stripe (Payment Processing)                           │
│     Get keys: https://dashboard.stripe.com/apikeys       │
│     ┌───────────────────────────────────────────────┐   │
│     │ STRIPE_SECRET_KEY:  [sk_test_________]       │   │
│     └───────────────────────────────────────────────┘   │
│     ┌───────────────────────────────────────────────┐   │
│     │ STRIPE_PUBLIC_KEY:  [pk_test_________]       │   │
│     └───────────────────────────────────────────────┘   │
│                                                           │
│  ▼ Twilio (SMS/Communication)                            │
│     Get keys: https://console.twilio.com                 │
│     ┌───────────────────────────────────────────────┐   │
│     │ TWILIO_ACCOUNT_SID: [AC___________]          │   │
│     └───────────────────────────────────────────────┘   │
│     ┌───────────────────────────────────────────────┐   │
│     │ TWILIO_AUTH_TOKEN:  [____________]            │   │
│     └───────────────────────────────────────────────┘   │
│                                                           │
│  [ Use Placeholders ]  [ I'll Add Later ]  [ Save ✓ ]   │
└───────────────────────────────────────────────────────────┘
```

### Three Actions:
1. **Save** → Use real credentials in .env
2. **Use Placeholders** → Generate with dummy values (test UI works)
3. **I'll Add Later** → Skip, create .env.example only

**Important:** Modal does NOT block code generation

---

## 5. Generated File Structure

### 5.1 package.json (with detected packages)
```json
{
  "dependencies": {
    "react": "^18.2.0",
    "stripe": "^14.0.0",
    "twilio": "^4.19.0"
  }
}
```

### 5.2 .env (with user input or placeholders)
```bash
# Stripe Payment Integration
# Get keys from: https://dashboard.stripe.com/apikeys
STRIPE_SECRET_KEY=sk_test_PLACEHOLDER_REPLACE_ME
STRIPE_PUBLIC_KEY=pk_test_PLACEHOLDER_REPLACE_ME

# Twilio SMS Integration  
# Get keys from: https://console.twilio.com
TWILIO_ACCOUNT_SID=ACXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXX
TWILIO_AUTH_TOKEN=PLACEHOLDER_REPLACE_ME
```

### 5.3 .env.example (always created)
```bash
# Stripe Payment Integration
STRIPE_SECRET_KEY=your_secret_key_here
STRIPE_PUBLIC_KEY=your_public_key_here

# Twilio SMS Integration
TWILIO_ACCOUNT_SID=your_account_sid_here
TWILIO_AUTH_TOKEN=your_auth_token_here
```

### 5.4 README.md (setup instructions)
```markdown
## 🔐 Third-Party Setup

### Stripe
1. Create account: https://stripe.com
2. Get API keys: https://dashboard.stripe.com/apikeys
3. Add to .env:
   - STRIPE_SECRET_KEY (starts with sk_test_ or sk_live_)
   - STRIPE_PUBLIC_KEY (starts with pk_test_ or pk_live_)

### Twilio
1. Create account: https://twilio.com
2. Get credentials: https://console.twilio.com
3. Add to .env:
   - TWILIO_ACCOUNT_SID (starts with AC)
   - TWILIO_AUTH_TOKEN

**Never commit .env to version control**
```

### 5.5 Initialization Code (with validation)
```javascript
// client/src/config/stripe.js

const STRIPE_KEY = import.meta.env.VITE_STRIPE_SECRET_KEY;

// Validate configuration
if (!STRIPE_KEY || STRIPE_KEY.includes('PLACEHOLDER')) {
  console.warn('⚠️ Stripe not configured. Add keys to .env (see README.md)');
}

// Safe initialization
export const stripe = STRIPE_KEY && !STRIPE_KEY.includes('PLACEHOLDER')
  ? new Stripe(STRIPE_KEY)
  : null;

export const isConfigured = () => !!stripe;
```

### 5.6 Component with Error Handling
```javascript
// client/src/pages/Checkout.jsx

import { isConfigured } from '@/config/stripe';

const Checkout = () => {
  if (!isConfigured()) {
    return (
      <div className="p-6 bg-yellow-50 rounded-lg">
        <h3>⚠️ Payment Not Configured</h3>
        <p>Add Stripe API keys to .env file. See README.md</p>
      </div>
    );
  }
  
  return <StripeCheckoutForm />;
};
```

---

## 6. Performance Comparison

### 6.1 Latency Analysis

| Scenario | AI Calls | Latency | User Impact |
|----------|----------|---------|-------------|
| dev_mode=false | 1 | ~2s | 80% of users - fast generation |
| dev_mode=true (no integrations) | 2 | ~4s | 15% of users - standard speed |
| dev_mode=true (integrations) | 2 | ~4s | 5% of users - full features |

**Weighted Average:** 40% overall latency reduction

### 6.2 Cost Analysis

**Assumptions:**
- 1000 requests/day
- AI cost: $0.006 per call

| Approach | Daily Calls | Daily Cost | Annual Cost |
|----------|-------------|------------|-------------|
| Always detect (old) | 2000 | $12 | $4,380 |
| dev_mode gate (new) | 1200 | $7 | $2,555 |
| **Savings** | **800** | **$5** | **$1,825** |

**Cost Reduction:** 40-50%

---

## 7. Detection Prompt Strategy

### 7.1 Dynamic AI Prompt (No Fixed Catalog)

```
You are an expert at identifying third-party service integrations.

Analyze this user prompt for ANY external services requiring:
- API keys, tokens, credentials
- External accounts (payment, SMS, email, databases)
- npm packages for integration

User Prompt: "{user_prompt}"

Return JSON array:
[
  {
    "service_name": "Official service name",
    "npm_package": "package-name",
    "env_variables": ["VAR1", "VAR2"],
    "credential_message": "Get from https://...",
    "setup_code_summary": "Brief init description"
  }
]

Rules:
- Return [] if no integrations
- Handle ANY service (Stripe, Redis, custom APIs)
- Include direct URLs to credential dashboards
- Keep messages under 100 characters

Return ONLY valid JSON.
```

### 7.2 Why Dynamic vs Catalog?

| Approach | Pros | Cons |
|----------|------|------|
| Fixed Catalog | Fast lookup, predictable | Limited to 30-50 services, maintenance overhead |
| **Dynamic AI** | **Handles ANY service**, zero maintenance | Slight latency (~500ms), AI dependency |

**Decision:** Dynamic AI for infinite extensibility

---

## 8. Implementation Components

### 8.1 New Files to Create

1. **third_party_detection_service.py** (~250 lines)
   - `detect_integrations()` method
   - Dynamic prompt builder
   - JSON parser with error handling

2. **third_party.py** (schemas) (~50 lines)
   - `DetectedService` Pydantic model
   - `ThirdPartyDetectionResult` model

3. **third_party_detection_prompt.py** (~100 lines)
   - Prompt templates
   - Examples for AI guidance

### 8.2 Files to Modify

1. **streaming_service.py**
   - Add dev_mode gate check
   - Call detection service
   - Emit SSE event
   - Pass services to prompt builder

2. **static_website_generation.py**
   - Accept `third_party_services` parameter
   - Build integration context section
   - Instruct AI to generate .env, README, init code

---

## 9. Implementation Timeline

### Day 1: Core Detection Service
- Create detection service with dynamic prompt
- JSON parsing with error handling
- Unit tests (>80% coverage)

### Day 2: Service Integration
- Modify streaming_service.py with dev_mode gate
- Emit SSE event
- Integration tests

### Day 3: Prompt Enhancement
- Update prompt handler to accept services
- Generate .env, README, validation code
- Create schemas

### Day 4: Testing & Deployment
- E2E testing (real keys, placeholders, skip)
- Load testing (1000 requests)
- Deploy to dev environment

**Total:** 4 days development + 1 week rollout

---

## 10. Success Metrics

### Technical
- ✅ Detection accuracy >90%
- ✅ SSE event emitted within 500ms
- ✅ All credential_message URLs valid
- ✅ Generated .env syntactically correct

### Performance
- ✅ dev_mode=false: <2.5s latency
- ✅ dev_mode=true: <4s latency
- ✅ Cost savings: 40-50% verified

### User Experience
- ✅ Users find credentials in <2 min
- ✅ Modal clarity: 90% understand next steps
- ✅ App works with placeholders (no crashes)
- ✅ Support tickets: <5% increase

---

## 11. Edge Cases

### Custom APIs
```json
{
  "service_name": "MyCompany Internal API",
  "npm_package": "axios",
  "env_variables": ["MYCOMPANY_API_KEY"],
  "credential_message": "Contact admin for API key"
}
```

### OAuth Services (Google, GitHub)
```json
{
  "service_name": "Google OAuth",
  "env_variables": ["GOOGLE_CLIENT_ID", "GOOGLE_CLIENT_SECRET", "GOOGLE_REDIRECT_URI"],
  "credential_message": "Create OAuth app at console.cloud.google.com/apis/credentials"
}
```

### Zero-Auth Services (Pexels, public APIs)
```json
{
  "service_name": "Pexels",
  "env_variables": [],
  "credential_message": "Free API - no authentication required"
}
```

---

## 12. Risk Mitigation

| Risk | Impact | Mitigation |
|------|--------|------------|
| AI detection inaccuracy | High | Extensive testing, prompt tuning, 90% threshold |
| False positives | High | User can dismiss modal, placeholders prevent crashes |
| JSON parsing failures | Medium | Try-catch with fallback to empty array |
| User confusion | Medium | Clear messages with direct URLs, README instructions |

---

## 13. Rollout Plan

**Week 1:** Dev environment, internal testing (20 prompts)  
**Week 2:** Beta (10% users), monitor metrics  
**Week 3:** Gradual rollout (25% → 50% → 75%)  
**Week 4:** Full rollout (100%), 7-day monitoring

**Rollback Triggers:**
- Detection accuracy <70%
- P95 latency >8s
- AI error rate >10%

---

## 14. Why This Approach Wins

### Clean Architecture
- Single conditional gate: `if dev_mode:`
- No nested logic or wasted operations
- Clear separation of concerns

### Performance
- 50% latency improvement for 80% of users
- $1,825/year cost savings
- 2-4s total generation time

### User Experience
- Non-blocking credential collection
- Clear instructions with direct links
- Works with placeholders (test UI immediately)
- Complete documentation auto-generated

### Scalability
- Handles ANY service (Stripe to Elasticsearch to custom APIs)
- Zero maintenance for new services
- Dynamic AI detection vs fixed catalog

### Developer Experience
- Generated .env with comments
- README with step-by-step setup
- Runtime validation prevents crashes
- Clear error messages guide fixes

---

## 15. Quick Reference

### Backend Flow
```
1. Check: if dev_mode == true
2. If true: Run detection → Emit SSE event
3. If false: Skip detection
4. Generate code (with/without integration context)
5. Deploy & return preview
```

### SSE Event Timing
```
0ms   User submits
100ms SSE connected
500ms Detection complete → Emit third_party_detected
      Modal shows (non-blocking)
2s    Code generation starts
4s    Preview ready
```

### User Actions
```
1. Enter Keys → Real values in .env
2. Use Placeholders → PLACEHOLDER_ values in .env
3. Skip → .env.example only (empty .env)
```

### Generated Files Checklist
```
✓ package.json (npm packages)
✓ .env (keys or placeholders)
✓ .env.example (template)
✓ README.md (setup instructions)
✓ config/*.js (initialization code)
✓ Validation & error handling
```

---

## Conclusion

This system delivers production-ready third-party integrations with minimal user friction. Key principles:

1. **Performance First:** dev_mode gate prevents wasted operations
2. **Clear Communication:** SSE events with actionable messages
3. **Safe Defaults:** Placeholders prevent crashes
4. **Complete Documentation:** README + code comments
5. **Dynamic Detection:** Handles ANY service without updates

**Status:** Ready for implementation  
**Effort:** 4 days development + 1 week rollout  
**ROI:** $1,825/year savings + 50% latency improvement

---

**Document Version:** 1.0  
**Last Updated:** December 4, 2025  
**Author:** Technical Architecture Team

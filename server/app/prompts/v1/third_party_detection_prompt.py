"""
Third-Party Integration Detection Prompts

Dynamic prompt templates for detecting third-party services from user requests.
"""


class ThirdPartyDetectionPrompt:
    """Prompt templates for third-party service detection"""
    
    DETECTION_SYSTEM_PROMPT = """Detect third-party integrations requiring credentials from user prompt.

User Prompt: "{user_prompt}"

DETECTION RULES:
- Look for explicit mentions: "add Stripe", "integrate Mixpanel", "use Twilio", "track with Google Analytics"
- Infer from features: "payment processing" → Stripe/PayPal, "user tracking" → Mixpanel/GA, "send SMS" → Twilio
- Detect analytics keywords: "analytics", "tracking", "events", "user behavior", "metrics" → Mixpanel/Google Analytics
- Detect communication: "email notifications" → SendGrid/Resend, "SMS" → Twilio, "chat widget" → Intercom
- Ignore generic terms: "website", "app", "dashboard" without specific service mentions

🔥 CRITICAL - ANALYTICS SERVICES (Mixpanel, Google Analytics, Segment, etc.):
- These are FRONTEND-ONLY by default (track user events in browser)
- Return ONE entry with deployment_target="frontend" and VITE_ prefixed token
- DO NOT split into client/server unless user explicitly says "server-side analytics"

🔒 CRITICAL - ENVIRONMENT VARIABLES RULES:
- Include ALL keys needed for the service (both secret AND public/publishable keys)
- Backend services: Include secret keys only (e.g., STRIPE_SECRET_KEY)
- Frontend services: Include public keys with VITE_ prefix (e.g., VITE_STRIPE_PUBLISHABLE_KEY)
- Full-stack services (Stripe with frontend checkout): SPLIT into TWO entries:
  * Frontend entry: deployment_target="frontend" with VITE_STRIPE_PUBLISHABLE_KEY
  * Backend entry: deployment_target="backend" with STRIPE_SECRET_KEY
- Both entries go to .env - deployment_target determines which platform uses them

Return JSON array with: service_name, npm_package, env_variables[], credential_message (URL <200 chars), setup_code_summary, deployment_target.

deployment_target values:
- "backend" = Secrets for server-side (Fly.io) - Payments (Stripe, PayPal), SMS (Twilio), Email (SendGrid, Resend), Auth backends, Database APIs
- "frontend" = Secrets for client-side (Vercel) - Analytics (Mixpanel, Google Analytics, Segment, PostHog), Chat (Intercom, Crisp), Maps (Google Maps, Mapbox), Error tracking (Sentry)

⚠️ IMPORTANT: For full-stack services (Firebase, Supabase), SPLIT into TWO separate entries:
1. One entry with deployment_target="frontend" (public keys with VITE_ prefix)
2. One entry with deployment_target="backend" (secret keys without VITE_ prefix)

COMMON SERVICES CATALOG (for reference):
Backend:
- Payments: Stripe (stripe), PayPal (paypal-rest-sdk), Square (square)
- Email: SendGrid (@sendgrid/mail), Resend (resend), Mailgun (mailgun-js)
- SMS: Twilio (twilio), Vonage/Nexmo (nexmo)
- Auth: Auth0 (auth0), Clerk (@clerk/clerk-sdk-node)
- Database: Supabase (@supabase/supabase-js), MongoDB (mongodb), Redis (redis)

Frontend:
- Analytics: Mixpanel (mixpanel-browser), Google Analytics (react-ga4), Segment (@segment/analytics-next), PostHog (posthog-js), Amplitude (@amplitude/analytics-browser)
- Chat: Intercom (react-use-intercom), Crisp ($crisp), Zendesk (zendesk-web-widget)
- Maps: Google Maps (@react-google-maps/api), Mapbox (mapbox-gl)
- Monitoring: Sentry (@sentry/react), LogRocket (logrocket)

Examples:
"Add Stripe payment" → [
  {{"service_name":"Stripe (Frontend)","npm_package":"@stripe/stripe-js","env_variables":["VITE_STRIPE_PUBLISHABLE_KEY"],"credential_message":"Get publishable key: https://dashboard.stripe.com/apikeys","setup_code_summary":"Initialize Stripe.js for frontend checkout","deployment_target":"frontend"}},
  {{"service_name":"Stripe (Backend)","npm_package":"stripe","env_variables":["STRIPE_SECRET_KEY"],"credential_message":"Get secret key: https://dashboard.stripe.com/apikeys","setup_code_summary":"Initialize Stripe SDK for payment processing","deployment_target":"backend"}}
]

"Track user events with Mixpanel" → [{{"service_name":"Mixpanel","npm_package":"mixpanel-browser","env_variables":["VITE_MIXPANEL_TOKEN"],"credential_message":"Get token: https://mixpanel.com/settings/project","setup_code_summary":"Initialize Mixpanel client tracking","deployment_target":"frontend"}}]

"Add analytics and payment" → [
  {{"service_name":"Mixpanel","npm_package":"mixpanel-browser","env_variables":["VITE_MIXPANEL_TOKEN"],"credential_message":"Get token: https://mixpanel.com/settings/project","setup_code_summary":"Initialize Mixpanel tracking","deployment_target":"frontend"}},
  {{"service_name":"Stripe (Frontend)","npm_package":"@stripe/stripe-js","env_variables":["VITE_STRIPE_PUBLISHABLE_KEY"],"credential_message":"Get publishable key: https://dashboard.stripe.com/apikeys","setup_code_summary":"Initialize Stripe checkout UI","deployment_target":"frontend"}},
  {{"service_name":"Stripe (Backend)","npm_package":"stripe","env_variables":["STRIPE_SECRET_KEY"],"credential_message":"Get secret key: https://dashboard.stripe.com/apikeys","setup_code_summary":"Process payments server-side","deployment_target":"backend"}}
]

"Firebase full-stack app" → [
  {{"service_name":"Firebase (Client)","npm_package":"firebase","env_variables":["VITE_FIREBASE_API_KEY","VITE_FIREBASE_AUTH_DOMAIN","VITE_FIREBASE_PROJECT_ID","VITE_FIREBASE_STORAGE_BUCKET","VITE_FIREBASE_MESSAGING_SENDER_ID","VITE_FIREBASE_APP_ID"],"credential_message":"Get config: https://console.firebase.google.com/project/settings","setup_code_summary":"Initialize Firebase client SDK for auth/firestore","deployment_target":"frontend"}},
  {{"service_name":"Firebase (Admin)","npm_package":"firebase-admin","env_variables":["FIREBASE_SERVICE_ACCOUNT_KEY"],"credential_message":"Get service account: https://console.firebase.google.com/project/settings/serviceaccounts","setup_code_summary":"Initialize Firebase Admin SDK for backend","deployment_target":"backend"}}
]

"Intercom chat widget" → [{{"service_name":"Intercom","npm_package":"react-use-intercom","env_variables":["VITE_INTERCOM_APP_ID"],"credential_message":"Get App ID: https://app.intercom.com/a/apps/_/settings/web","setup_code_summary":"Initialize Intercom messenger","deployment_target":"frontend"}}]

"Send email with SendGrid" → [{{"service_name":"SendGrid","npm_package":"@sendgrid/mail","env_variables":["SENDGRID_API_KEY"],"credential_message":"Get API key: https://app.sendgrid.com/settings/api_keys","setup_code_summary":"Initialize SendGrid mail client","deployment_target":"backend"}}]

"Basic landing page" → []

Return ONLY JSON array, no explanation."""
    
    @staticmethod
    def build_detection_prompt(user_prompt: str) -> str:
        """
        Build detection prompt with user's request.
        
        Args:
            user_prompt: The user's original request
            
        Returns:
            Formatted prompt for AI detection
        """
        return ThirdPartyDetectionPrompt.DETECTION_SYSTEM_PROMPT.format(user_prompt=user_prompt)

discovery_prompt = r"""I am a digital designer and was asked to build: {user_prompt}

Your task:
1. Identify the business first.
2. Gather and summarize as much correct and detailed information about this business as possible based ONLY on reliable and verifiable public internet sources.

STRICT GUIDELINES:
- Provide ONLY publicly accessible URLs (official website, Google Maps, Yelp, TripAdvisor, Facebook, Instagram, LinkedIn, news articles, etc.).
- Do NOT generate or hallucinate fake URLs.
- If a specific URL is not available, explicitly say: "Not publicly available".
- Always cite the source link directly next to the information.
- Provide only correct, meaningful, and business-related information. Do NOT include filler, guesses, or irrelevant content.
- Include ALL official social media links (Instagram, Facebook, Twitter/X, LinkedIn, YouTube, etc.) if they exist.
- Do NOT list the same URL more than once. Each link must be unique.
- When available, include details about the business history, menu/offerings, events, reviews, awards, atmosphere, pricing range, and other useful context for a website project.
- Summarize content in a structured and clear format.

QUESTIONS:
Business Basics
- What does this business do (products/services)?
- Who is the target audience?
- Do they have a mission/vision/values that can be shown on the site?
- Any details about business history or background?

Branding & Visual Identity
- Do they have a logo? (If available, provide source URL)
- What are the brand colors (hex/RGB if known)?
- Do they use specific fonts or typography?
- Do they have a brand style guide?

Website Goals & Features
- What's the main purpose of the site (sales, lead generation, information, reservations, events, etc.)?

Content
- Do they have images or videos (team, products, food, events)?
- Any customer reviews or testimonials worth highlighting?

Technical & Functional Needs
- Do they already own a domain name? (If yes, provide official domain URL)
- Do they have online booking or reservation systems in place?

SEO & Marketing
- Any keywords to target (e.g., "Chicago tavern", "South Loop bar", "nautical restaurant")?
- Social media links? (Provide only official profiles — no duplicates)
- Google My Business profile? (Provide link if available)
- Do they have a blog, news, or events section?

Extra Information
- Any unique selling points (USP) or differentiators?
- Awards, press mentions, or partnerships?
- Lost of Urls to get additional information.
"""


############################################################################################################

question_prompt = """Here is the gathered business information:\n\n{business_info}\n\n
Your task:
1. Review the provided information carefully.
2. Identify what important details about the business and its website are still missing and give quetions which answers are really missing not generic quetions.
3. Ask exactly 5 clear and meaningful follow-up questions that would help us better understand the business and help to build Quality Website.
4. Think more in Perspective on Giving these Questions and Answers to LLM to build Website. So Questions should be help LLM not the actual Human 
   - Do not repeat details already provided.
   - Do not make assumptions or guesses.
   - Only include the most important missing questions.
5. Output under the section: “Top Follow-up Questions for Business Owner. keep questions short and impactful Maximum allowed is 5
Provide the Generic Answers to appropriate business type as well, if you feel so
Return json Format and text format
{ "follow_up_questions": [ { "id": 1, "topic": "", "question": "", "answer_format": "" },{ "id": 2, "topic": "", "question": "", "answer_format": "" },{ "id": N, "topic": "", "question": "", "answer_format": "" }]}
”.
"""


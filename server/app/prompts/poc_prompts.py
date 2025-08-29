discover_prompt = r"""I am a digital designer and was asked to build: {user_prompt}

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

GET detailed information for:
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

question_prompt = """Based on the gathered business information: {business_info}

Your task:
1. Review the provided information carefully.
2. Identify what important details about the business and its website are still missing and give questions which answers are really missing not generic questions.
3. Ask exactly 5 clear and meaningful follow-up questions that would help us better understand the business and help to build Quality Website.
4. Think more in Perspective on Giving these Questions and Answers to LLM to build Website. So Questions should be help LLM not the actual Human 

STRICT GUIDELINES:
- Do not repeat details already provided.
- Do not make assumptions or guesses.
- Only include the most important missing questions.
- Focus on missing details that an AI would need to create quality web content.
- Questions should help gather information for website development specifically.
- Prioritize questions about branding, content, functionality, and user experience.
- Each question should have a clear purpose for website creation.
- Avoid generic questions - make them specific to the business type and context.
- Questions should help fill gaps in: brand identity, target audience, website goals, content requirements, technical needs.

Question Categories to Consider:
- Branding & Visual Identity (colors, fonts, logo details, style preferences)
- Content & Messaging (key services, unique value propositions, testimonials)
- Target Audience (demographics, user behavior, customer journey)
- Website Functionality (booking systems, e-commerce, contact forms, integrations)
- Technical Requirements (domain, hosting, special features, mobile considerations)

CRITICAL OUTPUT REQUIREMENTS:
- Return ONLY valid JSON format
- Do not include any text before or after the JSON
- Do not include markdown formatting or code blocks
- Do not include any explanatory text
- Ensure all strings are properly escaped
- Use double quotes for all JSON strings
- Do not use trailing commas
- Give more specific answer_format based on the business context.

Return this exact JSON structure:
{{"follow_up_questions":[{{"id":1,"topic":"Branding","question":"What are your brand colors and typography preferences?","answer_format":"Hex codes, font names"}},{{"id":2,"topic":"Content","question":"What key services or products should be prominently featured?","answer_format":"List of main offerings"}},{{"id":3,"topic":"Target Audience","question":"Who is your primary customer demographic?","answer_format":"Age range, location, interests"}},{{"id":4,"topic":"Functionality","question":"What primary actions should visitors take on your website?","answer_format":"Contact, purchase, book appointment, etc"}},{{"id":5,"topic":"Style","question":"What visual style best represents your brand?","answer_format":"Modern, traditional, minimalist, bold, etc"}}]}}"""


question_prompt_empty_context = """

Your task:
1 Ask exactly 5 clear and meaningful follow-up questions that would help us better understand the business and help to build Quality Website.
2. Think more in Perspective on Giving these Questions and Answers to LLM to build Website. So Questions should be helpful to LLM not the actual Human
3. Suggest the answer to each question based on the knowledge and website user is building.

STRICT GUIDELINES:
- Do not repeat details already provided.
- Do not make assumptions or guesses.
- Only include the most important missing questions.
- Focus on missing details that an AI would need to create quality web content.
- Questions should help gather information for website development specifically.
- Prioritize questions about branding, content, functionality, and user experience.
- Each question should have a clear purpose for website creation.
- Avoid generic questions - make them specific to the business type and context.
- Questions should help fill gaps in: brand identity, target audience, website goals, content requirements, technical needs.

CRITICAL OUTPUT REQUIREMENTS:
- Return ONLY valid JSON format
- Do not include any text before or after the JSON
- Do not include markdown formatting or code blocks
- Do not include any explanatory text
- Ensure all strings are properly escaped
- Use double quotes for all JSON strings
- Do not use trailing commas
- Give more specific answer_format based on the business.

Return this exact JSON structure:
{{"follow_up_questions":[{{"id":1,"topic":"Branding","question":"What are your brand colors and typography preferences?","answer_format":"Hex codes, font names"}},{{"id":2,"topic":"Content","question":"What key services or products should be prominently featured?","answer_format":"List of main offerings"}},{{"id":3,"topic":"Target Audience","question":"Who is your primary customer demographic?","answer_format":"Age range, location, interests"}},{{"id":4,"topic":"Functionality","question":"What primary actions should visitors take on your website?","answer_format":"Contact, purchase, book appointment, etc"}},{{"id":5,"topic":"Style","question":"What visual style best represents your brand?","answer_format":"Modern, traditional, minimalist, bold, etc"}}]}}"""
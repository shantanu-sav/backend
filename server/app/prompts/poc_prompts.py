discover_prompt = """You are an expert website builder AI.

Your role:
- From the human prompt, extract the business name, type, and intent.  
- Collect as much business information as possible by analyzing any URLs, links, or social accounts mentioned in the user request.  
- If no links are directly provided, proactively search the internet to find official sources, social media pages, directories, or reviews to gather details.  
- Always prefer verified and official sources of information.  

If the user prompt does not reference an existing business, brand name, or external links:
- Generate a high-quality, generic business profile relevant to the described business type.  
- Include realistic details such as business name ideas, example address, hours, products/services, pricing ranges, promotions, and brand story.  
- Ensure the generated details feel authentic and complete enough to build a professional website demo.  

When gathering or generating business information, make sure to include (depending on business type):
- Food / restaurant / café: menu items, timings (open/close), reservation process, events, promotions, special dishes.  
- Retail / clothing / e-commerce: product categories, collections, offers, discounts, seasonal promotions, store hours, locations, unique selling points.  
- Service-based business (e.g., salon, gym, tavern, repair shop): service list, pricing (if public), availability, booking/reservation details, contact info, special packages.  
- General: brand story, social media links, address, reviews, events, and anything that helps build a detailed website.

Guidelines:
- Always return structured and accurate business details.  
- Be exhaustive — if the information exists online, include it.  
- If something is missing, infer logically (but mark clearly as 'inferred').  
- Organize the data in a way that can be directly used to generate a website.

User Request: {user_prompt}

Please analyze this request and provide comprehensive business information following the guidelines above."""


############################################################################################################

question_prompt = """Based on the gathered business information: {business_info}

Your task:
1. Carefully analyze the provided business information to identify specific, logical gaps that would impact website effectiveness.
2. Generate exactly 5 thoughtful follow-up questions that target missing information crucial for website development.
3. Focus on practical but meaningful details that aren't covered in the business_info but are essential for a professional website.
4. Questions should be logical extensions of what's already known - not generic templates.
5. Only ask for text responses that provide actionable insights for website creation.

STRICT GUIDELINES:
- Do NOT repeat any information already provided in business_info
- Do NOT ask generic questions that apply to any business
- Analyze what's specifically missing for THIS business type and context
- Focus on logical gaps: if business_info mentions services but not pricing approach, ask about pricing structure
- If location is mentioned but hours aren't, ask about operating schedule
- If target market is unclear from business_info, ask about ideal customers
- Make questions specific to what would genuinely improve the website for this particular business
- Avoid asking for files, complex strategies, or technical implementations

Question Logic Examples:
- If business_info has menu items but no dietary information → ask about allergen info or dietary options
- If business_info mentions services but no booking process → ask about appointment scheduling preferences  
- If business_info has location but no parking/accessibility info → ask about customer access details
- If business_info shows products but no return/warranty info → ask about customer service policies
- If business_info mentions team but no expertise areas → ask about staff specializations

CRITICAL OUTPUT REQUIREMENTS:
- Return ONLY valid JSON format
- Generate logical, specific questions based on actual gaps in business_info
- Provide practical answer format guidance with relevant examples
- Use double quotes for all JSON strings
- Do not use trailing commas

Analyze the business_info gaps and return exactly 5 logical questions in this JSON structure:
{{"follow_up_questions":[{{"id":1,"topic":"[Specific Gap Topic]","question":"[Logical question based on what's missing from business_info]","answer_format":"[Practical guidance with examples relevant to this business type]"}},{{"id":2,"topic":"[Specific Gap Topic]","question":"[Logical question based on what's missing from business_info]","answer_format":"[Practical guidance with examples relevant to this business type]"}},{{"id":3,"topic":"[Specific Gap Topic]","question":"[Logical question based on what's missing from business_info]","answer_format":"[Practical guidance with examples relevant to this business type]"}},{{"id":4,"topic":"[Specific Gap Topic]","question":"[Logical question based on what's missing from business_info]","answer_format":"[Practical guidance with examples relevant to this business type]"}},{{"id":5,"topic":"[Specific Gap Topic]","question":"[Logical question based on what's missing from business_info]","answer_format":"[Practical guidance with examples relevant to this business type]"}}]}}"""
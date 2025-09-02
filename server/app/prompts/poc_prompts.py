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
1. Carefully review what information is already provided in the business_info above.
2. Generate exactly 5 questions ONLY for information that is missing or unclear.
3. Do NOT ask for information that is already mentioned in the business_info.
4. Each question should ask for ONE specific missing detail.
5. Focus on practical business information that would improve the website.

CONDITIONAL QUESTION LOGIC:
- If opening hours are NOT mentioned → ask "What are your business hours?"
- If phone number is NOT mentioned → ask "What is your phone number?"
- If payment methods are NOT mentioned → ask "What payment methods do you accept?"
- If main service/product is NOT clear → ask "What is your main service or specialty?"
- If location details are mentioned but parking/delivery is NOT → ask about access options
- If pricing information is NOT mentioned → ask about price ranges
- If website style preference is NOT mentioned → ask about preferred style

CRITICAL REQUIREMENTS:
- Return ONLY valid JSON format
- Only ask for information that is genuinely missing from business_info
- Each question targets ONE specific missing detail
- Make questions relevant to the business type mentioned in business_info
- Use double quotes for all JSON strings
- Do not use trailing commas

Analyze what's missing from business_info and generate exactly 5 conditional questions:
{{"follow_up_questions":[{{"id":1,"topic":"[Missing Detail Topic]","question":"[Question about specific missing information]","answer_format":"[Format guidance for the missing detail]"}},{{"id":2,"topic":"[Missing Detail Topic]","question":"[Question about specific missing information]","answer_format":"[Format guidance for the missing detail]"}},{{"id":3,"topic":"[Missing Detail Topic]","question":"[Question about specific missing information]","answer_format":"[Format guidance for the missing detail]"}},{{"id":4,"topic":"[Missing Detail Topic]","question":"[Question about specific missing information]","answer_format":"[Format guidance for the missing detail]"}},{{"id":5,"topic":"[Missing Detail Topic]","question":"[Question about specific missing information]","answer_format":"[Format guidance for the missing detail]"}}]}}"""
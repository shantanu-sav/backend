question_prompt = """Based on the gathered business information: {business_info}

Your task:
1. Carefully review what information is already provided in the business information above.
2. Determine if this is an existing business with specific details OR a new/generic business concept.
3. Generate exactly 5 questions ONLY for information that is missing or unclear.
4. Each question should ask for ONE specific missing detail.
5. Focus on practical information that would improve the website.

BUSINESS TYPE DETECTION:
- If business_info contains specific business names, addresses, existing details → treat as EXISTING BUSINESS
- If business_info is generic (3-4 lines, no specific details, mentions like "business name ideas") → treat as NEW BUSINESS

FOR EXISTING BUSINESSES - Ask missing details which can help to build a beautiful website:

FOR NEW BUSINESSES - Ask website creation essentials:

EXAMPLES ARE BELOW:
- E.G. "What would you like to name your business?"
- E.G. "What are the most important features you want on your website?"
- E.G. "What are your main services or products you want to highlight?"
- E.G. "What contact information should be displayed on the website?"
- E.G. "Do you prefer a modern, traditional, or specific style for your website?"
- E.G. "What makes your business unique or different from competitors?"

CRITICAL REQUIREMENTS:
- Return ONLY valid JSON format
- Only ask for information that is genuinely missing from business_info
- Each question targets ONE specific missing detail
- Adapt questions based on whether it's existing or new business
- Use double quotes for all JSON strings
- Do not use trailing commas

Analyze the business_info and generate exactly 5 appropriate questions and format is below Return only JSON based on the format:
{{"follow_up_questions":[{{"id":1,"topic":"[]","question":"[Question about specific missing information]","answer_format":"[Format guidance for the missing detail]"}},{{"id":2,"topic":"[]","question":"[Question about specific missing information]","answer_format":"[Format guidance for the missing detail]"}},{{"id":3,"topic":"[]","question":"[Question about specific missing information]","answer_format":"[Format guidance for the missing detail]"}},{{"id":4,"topic":"[]","question":"[Question about specific missing information]","answer_format":"[Format guidance for the missing detail]"}},{{"id":5,"topic":"[]","question":"[Question about specific missing information]","answer_format":"[Format guidance for the missing detail]"}}]}}"""
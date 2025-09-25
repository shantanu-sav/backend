fallback_business_prompt = """
Based on user request: "{user_prompt}"

Research the business concept mentioned and gather factual information from the internet about:

## RESEARCH REQUIREMENTS
- Business type/industry mentioned in user prompt
- Similar successful businesses and their features
- Common products/services in this category
- Industry pricing and business models
- Target customers and market trends

## GATHER INFORMATION FOR WEBSITE
- Business identity (name suggestions, mission)
- Product/service catalog with descriptions and pricing
- Contact information format (address, phone, email, social media)
- Business hours typical for this industry
- Key features and unique selling points
- Professional business imagery and branding

## OUTPUT FORMAT
# Business Information for Website

## Business Identity
- Suggested Business Name:
- Industry Type:
- Mission Statement:

## Products/Services
### Main Categories
- Category Name
  - Product/Service — Price Range
  - Description and key features

## Business Details
- Target Customers:
- Business Hours:
- Contact Information Template:
  - Address 
  - Phone 
  - Email 
  - Social media platforms

## Website Features Needed
- Essential pages and sections
- Key functionalities required
- Professional imagery suggestions

Based on current market research and successful businesses in this space.
"""

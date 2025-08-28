#!/usr/bin/env python3
"""
Simple example showing how to use the Batch Crawler Service.

This demonstrates:
- Basic batch crawling of multiple URLs
- Link extraction from web pages
- Image metadata collection
- Individual consolidated markdown generation for each URL
- Master all_consolidated.md file combining all crawled content
"""
import asyncio
import sys
import os
from datetime import datetime

# Add scraper module to path
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from scraper.batch_crawler import BatchCrawlerService, BatchCrawlerOptions

async def generate_all_consolidated_markdown(batch_result, base_dir):
    """Generate an all_consolidated.md file that combines all individual consolidated files"""
    
    print(f"\n📝 Generating all_consolidated.md file...")
    print(f"🔍 Debug info:")
    print(f"   • batch_result type: {type(batch_result)}")
    print(f"   • base_dir: {base_dir}")
    print(f"   • project_metadata: {getattr(batch_result, 'project_metadata', 'NOT FOUND')}")
    
    # Collect all consolidated markdown content
    all_content = []
    successful_projects = []
    
    # Add header
    all_content.append("# All Consolidated Results")
    all_content.append(f"*Generated on {datetime.now().strftime('%Y-%m-%d at %H:%M:%S')}*")
    all_content.append("")
    all_content.append(f"This file contains consolidated content from {batch_result.total_urls} crawled URLs.")
    all_content.append(f"Successfully processed: {batch_result.successful_urls}")
    all_content.append("")
    all_content.append("---")
    all_content.append("")
    
    # If project_metadata is empty, try to find directories manually
    project_metadata = getattr(batch_result, 'project_metadata', [])
    if not project_metadata:
        print(f"⚠️ project_metadata is empty, scanning {base_dir} for directories...")
        if os.path.exists(base_dir):
            for item in os.listdir(base_dir):
                item_path = os.path.join(base_dir, item)
                if os.path.isdir(item_path) and not item.startswith('.') and item != 'logs':
                    consolidated_path = os.path.join(item_path, 'consolidated.md')
                    if os.path.exists(consolidated_path):
                        # Try to extract URL from directory name
                        parts = item.split('_')
                        if len(parts) >= 1:
                            domain = parts[0].replace('.', '_')
                            url = f"https://{parts[0]}" if not parts[0].startswith('http') else parts[0]
                            project_metadata.append({
                                'output_directory': item_path,
                                'start_url': url
                            })
                            print(f"   🔍 Found directory: {item_path}")
    
    # Process each project's consolidated file
    for project_meta in project_metadata:
        print(f"🔍 Processing project_meta: {type(project_meta)}")
        
        # Handle different project metadata structures
        output_dir = None
        start_url = None
        
        if isinstance(project_meta, dict):
            # Try to get output_directory directly
            if 'output_directory' in project_meta:
                output_dir = project_meta['output_directory']
                start_url = project_meta.get('start_url', 'Unknown URL')
            # Or check if it's in project_info
            elif 'project_info' in project_meta:
                project_info = project_meta['project_info']
                start_url = project_info.get('start_url', 'Unknown URL')
                # Try to find the storage directory from pages
                if 'pages' in project_meta and project_meta['pages']:
                    first_page = project_meta['pages'][0]
                    output_dir = first_page.get('storage_directory')
                # Or construct from project_id
                elif 'project_id' in project_info:
                    output_dir = os.path.join(base_dir, project_info['project_id'])
        
        print(f"   • output_dir: {output_dir}")
        print(f"   • start_url: {start_url}")
        
        if output_dir and start_url:
            consolidated_path = os.path.join(output_dir, 'consolidated.md')
            
            print(f"🔍 Checking: {consolidated_path}")
            
            if os.path.exists(consolidated_path):
                try:
                    with open(consolidated_path, 'r', encoding='utf-8') as f:
                        content = f.read().strip()
                    
                    if content:
                        # Add section header
                        all_content.append(f"## {start_url}")
                        all_content.append(f"*Source: {output_dir}*")
                        all_content.append("")
                        
                        # Add the consolidated content
                        all_content.append(content)
                        all_content.append("")
                        all_content.append("---")
                        all_content.append("")
                        
                        successful_projects.append(start_url)
                        print(f"   ✅ Added content from: {start_url}")
                    else:
                        print(f"   ⚠️ Empty consolidated file: {consolidated_path}")
                        
                except Exception as e:
                    print(f"   ❌ Error reading {consolidated_path}: {e}")
            else:
                print(f"   ⚠️ No consolidated.md found in: {output_dir}")
        else:
            print(f"   ⚠️ Could not determine output_dir or start_url from project metadata")
    
    # Write the combined file
    if all_content and successful_projects:
        output_path = os.path.join(base_dir, 'all_consolidated.md')
        
        try:
            # Ensure the base directory exists
            os.makedirs(base_dir, exist_ok=True)
            
            with open(output_path, 'w', encoding='utf-8') as f:
                f.write('\n'.join(all_content))
            
            print(f"✅ Generated all_consolidated.md with {len(successful_projects)} websites:")
            for url in successful_projects:
                print(f"   • {url}")
            print(f"📁 Saved to: {output_path}")
            
        except Exception as e:
            print(f"❌ Error writing all_consolidated.md: {e}")
    else:
        print(f"⚠️ No consolidated content found to combine")
        print(f"   • all_content length: {len(all_content)}")
        print(f"   • successful_projects: {successful_projects}")

async def main():
    """Example usage of the Batch Crawler Service"""
    
    print("🚀 Batch Crawler Service - Example Usage")
    print("=" * 50)
    
    # Real example URLs to crawl
    urls_to_crawl = [
        "https://www.weathermarktavern.com",     # Restaurant website with links
        "https://www.facebook.com/WeatherMarkTavern/",                   # Simple example page
        "https://www.instagram.com/weathermarktavern/" ,              # Test HTML page
        "https://www.sstoncricket.com/"
    ]
    
    print(f"📋 URLs to crawl: {len(urls_to_crawl)}")
    for i, url in enumerate(urls_to_crawl, 1):
        print(f"  {i}. {url}")
    
    # Configure crawler options
    crawler_options = BatchCrawlerOptions(
        max_concurrent=4,           # Process 2 URLs at once
        timeout_per_url=40.0,       # 45 second timeout per URL
        download_images=False,      # Skip image downloads for this example
        storage_base_dir="example_crawl_results",
        website_max_pages=10         # Just scrape 1 page per website for the example
    )
    
    # Initialize the batch crawler
    crawler = BatchCrawlerService(batch_options=crawler_options)
    
    try:
        print(f"\n⏱️ Starting batch crawl at {datetime.now().strftime('%H:%M:%S')}")
        
        # Run the batch crawl
        result = await crawler.crawl_batch(urls_to_crawl)
        
        print(f"\n✅ Batch crawl completed!")
        print(f"📊 Summary:")
        print(f"   • Total URLs: {result.total_urls}")
        print(f"   • Successful: {result.successful_urls}")
        print(f"   • Failed: {len(result.failed_urls)}")
        print(f"   • Total time: {result.total_time:.2f} seconds")
        
        # Display results for each URL
        print(f"\n📄 Detailed Results:")
        for url, url_result in result.results.items():
            print(f"\n� {url}")
            
            if isinstance(url_result, dict) and url_result.get('status') == 'success':
                data = url_result.get('data', {})
                
                print(f"   ✅ Status: Success")
                print(f"   📝 Title: {data.get('title', 'No title')}")
                print(f"   📊 Word count: {data.get('word_count', 0)}")
                print(f"   🖼️ Images found: {len(data.get('images_metadata', []))}")
                print(f"   🔗 Links found: {len(data.get('links', []))}")
                
                # Show a few extracted links as example
                links = data.get('links', [])
                if links:
                    print(f"   📋 Sample links:")
                    for i, link in enumerate(links[:3], 1):
                        print(f"      {i}. {link['text'][:30]}... → {link['url']}")
                    if len(links) > 3:
                        print(f"      ... and {len(links) - 3} more")
                        
            else:
                print(f"   ❌ Status: Failed")
                error_msg = url_result.get('error', 'Unknown error') if isinstance(url_result, dict) else str(url_result)
                print(f"   🚨 Error: {error_msg}")
        
        # Show where results are stored
        if result.project_metadata:
            print(f"\n💾 Results stored in:")
            for project in result.project_metadata:
                if 'output_directory' in project:
                    print(f"   📁 {project['output_directory']}")
        else:
            print(f"\n⚠️ No project metadata found in result")
            print(f"🔍 Debugging result structure:")
            print(f"   • result type: {type(result)}")
            print(f"   • result attributes: {dir(result)}")
            print(f"   • project_metadata: {getattr(result, 'project_metadata', 'NOT FOUND')}")
        
        # Generate all_consolidated.md file that combines all individual consolidated files
        print(f"\n🔍 Debug: About to call generate_all_consolidated_markdown")
        print(f"   • result.project_metadata: {getattr(result, 'project_metadata', 'NOT FOUND')}")
        await generate_all_consolidated_markdown(result, crawler_options.storage_base_dir)
        
        print(f"\n🎉 Example completed successfully!")
        print(f"ℹ️  Check the output directories for detailed results including:")
        print(f"   • Individual page markdown files")
        print(f"   • JSON data with metadata")
        print(f"   • Consolidated markdown (if multiple pages)")
        print(f"   • all_consolidated.md (combined from all crawled URLs)")
        
    except Exception as e:
        print(f"❌ Error during batch crawl: {e}")
        import traceback
        traceback.print_exc()
    
    finally:
        # Always close the crawler to clean up resources
        await crawler.close()
        print(f"\n🔧 Crawler resources cleaned up")

if __name__ == "__main__":
    print(__doc__)
    asyncio.run(main())

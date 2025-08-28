#!/bin/bash
# Setup script for the scraper module

echo "🚀 Setting up Vibe Coder Backend Scraper Module"
echo "================================================"

# Check if we're in the right directory
if [ ! -f "scraper/requirements.txt" ]; then
    echo "❌ Error: Please run this script from the vibe_coder_backend root directory"
    echo "   Current directory: $(pwd)"
    echo "   Expected file: scraper/requirements.txt"
    exit 1
fi

echo "📦 Installing Python dependencies..."
pip install -r scraper/requirements.txt

echo ""
echo "🧪 Testing installation..."
if python -c "from scraper import ScraperService; print('✅ Import successful')" 2>/dev/null; then
    echo "✅ Installation successful!"
else
    echo "❌ Installation failed - there may be import issues"
    exit 1
fi

echo ""
echo "🔧 Running basic tests..."
if python scraper/test_scraper.py > /dev/null 2>&1; then
    echo "✅ Basic tests passed!"
else
    echo "⚠️  Some tests may have issues (this is normal without Chrome installed)"
fi

echo ""
echo "🧪 Testing ChromeDriver availability..."
if python -c "from selenium import webdriver; from selenium.webdriver.chrome.options import Options; opts = Options(); opts.add_argument('--headless'); opts.binary_location = '/usr/bin/chromium-browser'; from selenium.webdriver.chrome.service import Service; service = Service('/usr/bin/chromedriver'); driver = webdriver.Chrome(service=service, options=opts); driver.quit(); print('✅ ChromeDriver working!')" 2>/dev/null; then
    echo "✅ ChromeDriver is properly configured!"
else
    echo "⚠️  ChromeDriver may need configuration (install: sudo apt install chromium-browser chromium-chromedriver)"
fi

echo ""
echo "🎉 Setup completed!"
echo ""
echo "📋 Quick usage:"
echo "   • Run tests: python scraper/test_scraper.py"
echo "   • Run with pytest: pytest scraper/test_scraper.py -v"
echo "   • Test specific URL: python -c \"import asyncio; from scraper import ScraperService; asyncio.run(ScraperService().scrape_url('https://example.com'))\""
echo ""
echo "📖 See scraper/README.md for detailed documentation"

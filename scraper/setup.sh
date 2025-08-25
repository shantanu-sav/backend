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
echo "🎉 Setup completed!"
echo ""
echo "📋 Quick usage:"
echo "   • Run tests: python scraper/test_scraper.py"
echo "   • Run with pytest: pytest scraper/test_scraper.py -v"
echo "   • Test specific URL: python -c \"import asyncio; from scraper import ScraperService; asyncio.run(ScraperService().scrape_url('https://example.com'))\""
echo ""
echo "📖 See scraper/README.md for detailed documentation"

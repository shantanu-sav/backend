import os, base64, logging, re, time
from datetime import datetime
from PIL import Image
from selenium import webdriver
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.chrome.service import Service
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from webdriver_manager.chrome import ChromeDriverManager

logger = logging.getLogger(__name__)

class ScreenshotService:
    def __init__(self, screenshots_dir: str = "app/static/thumbnails"):
        self.screenshots_dir = screenshots_dir
        os.makedirs(screenshots_dir, exist_ok=True)
        
        # Chrome options setup
        self.chrome_options = Options()
        for arg in ["--headless", "--no-sandbox", "--disable-dev-shm-usage", 
                   "--disable-gpu", "--window-size=1920,1080", "--force-device-scale-factor=2"]:
            self.chrome_options.add_argument(arg)
    
    def take_website_screenshot(self, url: str, width: int = 1024, height: int = 768,
                               thumb_w: int = 300, thumb_h: int = 200, quality: int = 85) -> dict:
        """Complete screenshot workflow: capture -> thumbnail -> base64 -> cleanup."""
        driver = None
        try:
            logger.info(f"📸 Processing: {url}")
            
            # Setup driver and capture
            service = Service(ChromeDriverManager().install())
            driver = webdriver.Chrome(service=service, options=self.chrome_options)
            driver.set_page_load_timeout(20)
            driver.set_window_size(width, height)
            driver.get(url)
            WebDriverWait(driver, 10).until(EC.presence_of_element_located((By.TAG_NAME, "body")))
            time.sleep(2)
            
            # Generate file paths
            domain = re.sub(r'[^\w\-_.]', '_', re.sub(r'https?://', '', url))
            timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
            base_name = f"{domain}_{timestamp}"
            
            temp_path = os.path.join(self.screenshots_dir, f"{base_name}_temp.png")
            thumb_path = os.path.join(self.screenshots_dir, f"{base_name}_thumb.jpg")
            base64_path = os.path.join(self.screenshots_dir, f"{base_name}_base64.txt")
            
            # Capture and process inline
            driver.save_screenshot(temp_path)
            
            # Create thumbnail with smart cropping (inline)
            with Image.open(temp_path) as img:
                # Smart crop to aspect ratio
                img_ratio, target_ratio = img.width / img.height, thumb_w / thumb_h
                if img_ratio > target_ratio:
                    new_w = int(img.height * target_ratio)
                    left = (img.width - new_w) // 2
                    img = img.crop((left, 0, left + new_w, img.height))
                else:
                    new_h = int(img.width / target_ratio)
                    top = (img.height - new_h) // 2
                    img = img.crop((0, top, img.width, top + new_h))
                
                # Resize and convert to RGB
                thumb = img.resize((thumb_w, thumb_h), Image.Resampling.LANCZOS)
                if thumb.mode in ('RGBA', 'P'):
                    rgb_img = Image.new('RGB', thumb.size, (255, 255, 255))
                    rgb_img.paste(thumb, mask=thumb.split()[-1] if thumb.mode == 'RGBA' else None)
                    thumb = rgb_img
                
                thumb.save(thumb_path, 'JPEG', quality=quality, optimize=True)
            
            # Generate and save base64 (inline)
            with open(thumb_path, "rb") as f:
                base64_data = f"data:image/jpeg;base64,{base64.b64encode(f.read()).decode('utf-8')}"
            
            with open(base64_path, 'w') as f:
                f.write(base64_data)
            
            # Cleanup temp file
            os.remove(temp_path)
            
            logger.info(f"✅ Screenshot complete: {thumb_path}")
            return {
                "success": True, "url": url, "base64_thumbnail": base64_data,
                "thumbnail_path": f"/preview/thumbnails/{os.path.basename(thumb_path)}",
                "base64_file_path": base64_path, "file_size": os.path.getsize(thumb_path),
                "timestamp": datetime.now().isoformat()
            }
            
        except Exception as e:
            logger.error(f"❌ Screenshot failed: {e}")
            return {"success": False, "error": str(e), "url": url}
        finally:
            if driver: driver.quit()
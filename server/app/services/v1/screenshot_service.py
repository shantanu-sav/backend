import os
import base64
import logging  
import re
import time
import subprocess
from datetime import datetime
from PIL import Image
from selenium import webdriver
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.chrome.service import Service
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from selenium.common.exceptions import SessionNotCreatedException, WebDriverException

try:
    from webdriver_manager.chrome import ChromeDriverManager
    WEBDRIVER_MANAGER_AVAILABLE = True
except ImportError:
    WEBDRIVER_MANAGER_AVAILABLE = False

logger = logging.getLogger(__name__)

class ScreenshotService:
    def __init__(self, screenshots_dir: str = "app/static/thumbnails", base_url_path: str = None):
        self.screenshots_dir = screenshots_dir
        os.makedirs(screenshots_dir, exist_ok=True)
        
        # Configure URL path - derive from screenshots_dir if not provided
        if base_url_path is None:
            normalized_dir = screenshots_dir.replace('app/', '').replace('\\', '/')
            self.base_url_path = f"/{normalized_dir.strip('/')}/"
        else:
            self.base_url_path = f"/{base_url_path.strip('/')}/"
        
        logger.info(f"📁 Screenshots: {self.screenshots_dir} → 🔗 URL: {self.base_url_path}")
        
        # Chrome options
        self.chrome_options = Options()
        chrome_args = ["--headless", "--no-sandbox", "--disable-dev-shm-usage", "--disable-gpu", 
                      "--window-size=1920,1080", "--force-device-scale-factor=2", "--disable-web-security",
                      "--disable-features=VizDisplayCompositor", "--disable-extensions", "--disable-plugins",
                      "--disable-images", "--disable-javascript", "--no-first-run", "--disable-default-apps",
                      "--disable-background-timer-throttling", "--disable-backgrounding-occluded-windows",
                      "--disable-renderer-backgrounding"]
        for arg in chrome_args:
            self.chrome_options.add_argument(arg)
    
    def get_url_path_config(self) -> dict:
        """Get current URL path configuration for external reference."""
        return {
            "screenshots_dir": self.screenshots_dir,
            "base_url_path": self.base_url_path,
            "example_url": f"{self.base_url_path}example_thumbnail.jpg"
        }
    
    def _create_chrome_driver(self):
        """Create Chrome driver with fallback options for version compatibility."""
        errors = []
        
        # Method 1: webdriver-manager
        if WEBDRIVER_MANAGER_AVAILABLE:
            for attempt in ["with cache clear", "standard"]:
                try:
                    manager = ChromeDriverManager()
                    if attempt == "with cache clear" and hasattr(manager, 'clear_cache'):
                        manager.clear_cache()
                    service = Service(manager.install())
                    driver = webdriver.Chrome(service=service, options=self.chrome_options)
                    logger.info(f"✅ Chrome driver created using webdriver-manager ({attempt})")
                    return driver
                except (SessionNotCreatedException, WebDriverException) as e:
                    errors.append(f"webdriver-manager {attempt}: {e}")
                    logger.warning(f"webdriver-manager {attempt} failed: {e}")
        
        # Method 2: System ChromeDriver
        try:
            driver = webdriver.Chrome(options=self.chrome_options)
            logger.info("✅ Chrome driver created using system ChromeDriver")
            return driver
        except (SessionNotCreatedException, WebDriverException) as e:
            errors.append(f"System ChromeDriver: {e}")
            logger.warning(f"System ChromeDriver failed: {e}")
        
        # Method 3: Chrome version detection + compatibility
        if WEBDRIVER_MANAGER_AVAILABLE:
            try:
                chrome_paths = ["/usr/bin/chromium", "/usr/bin/google-chrome", "/usr/bin/chromium-browser"]
                for chrome_path in chrome_paths:
                    try:
                        result = subprocess.run([chrome_path, "--version"], capture_output=True, text=True, timeout=5)
                        if result.returncode == 0:
                            version_match = re.search(r'(\d+)\.', result.stdout.strip())
                            if version_match:
                                chrome_version = version_match.group(1)
                                logger.info(f"Detected Chrome version: {chrome_version}")
                                manager = ChromeDriverManager(chrome_type="chromium")
                                service = Service(manager.install())
                                driver = webdriver.Chrome(service=service, options=self.chrome_options)
                                logger.info(f"✅ Chrome driver created for Chrome version {chrome_version}")
                                return driver
                    except:
                        continue
            except (SessionNotCreatedException, WebDriverException) as e:
                errors.append(f"Version-specific ChromeDriver: {e}")
                logger.warning(f"Version-specific ChromeDriver failed: {e}")
        
        # Method 4: Alternative binary paths
        for binary_path in ["/usr/bin/chromium", "/usr/bin/chromium-browser", "/usr/bin/google-chrome", "/usr/bin/google-chrome-stable"]:
            try:
                chrome_options_copy = Options()
                for arg in self.chrome_options.arguments:
                    chrome_options_copy.add_argument(arg)
                chrome_options_copy.binary_location = binary_path
                driver = webdriver.Chrome(options=chrome_options_copy)
                logger.info(f"✅ Chrome driver created using {binary_path}")
                return driver
            except (SessionNotCreatedException, WebDriverException) as e:
                errors.append(f"{binary_path}: {e}")
                logger.warning(f"{binary_path} failed: {e}")
        
        # All methods failed
        error_msg = f"Failed to create Chrome driver. Errors: {'; '.join(errors)}"
        logger.error(error_msg)
        raise WebDriverException(error_msg)
    
    def take_website_screenshot(self, url: str, width: int = 1024, height: int = 768,
                               thumb_w: int = 300, thumb_h: int = 200, quality: int = 85) -> dict:
        """Complete screenshot workflow: capture -> thumbnail -> base64 -> cleanup."""
        driver = None
        try:
            logger.info(f"📸 Processing: {url}")
            
            # Setup driver and capture
            driver = self._create_chrome_driver()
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
            
            # Capture and process
            driver.save_screenshot(temp_path)
            
            # Create thumbnail with smart cropping
            with Image.open(temp_path) as img:
                img_ratio, target_ratio = img.width / img.height, thumb_w / thumb_h
                if img_ratio > target_ratio:
                    new_w = int(img.height * target_ratio)
                    left = (img.width - new_w) // 2
                    img = img.crop((left, 0, left + new_w, img.height))
                else:
                    new_h = int(img.width / target_ratio)
                    top = (img.height - new_h) // 2
                    img = img.crop((0, top, img.width, top + new_h))
                
                thumb = img.resize((thumb_w, thumb_h), Image.Resampling.LANCZOS)
                if thumb.mode in ('RGBA', 'P'):
                    rgb_img = Image.new('RGB', thumb.size, (255, 255, 255))
                    rgb_img.paste(thumb, mask=thumb.split()[-1] if thumb.mode == 'RGBA' else None)
                    thumb = rgb_img
                
                thumb.save(thumb_path, 'JPEG', quality=quality, optimize=True)
            
            # Generate base64 and save
            with open(thumb_path, "rb") as f:
                base64_data = f"data:image/jpeg;base64,{base64.b64encode(f.read()).decode('utf-8')}"
            with open(base64_path, 'w') as f:
                f.write(base64_data)
            
            os.remove(temp_path)  # Cleanup
            
            logger.info(f"✅ Screenshot complete: {thumb_path}")
            return {
                "success": True, "url": url, "base64_thumbnail": base64_data,
                "thumbnail_path": f"{self.base_url_path}{os.path.basename(thumb_path)}",
                "base64_file_path": base64_path, "file_size": os.path.getsize(thumb_path),
                "timestamp": datetime.now().isoformat()
            }
            
        except Exception as e:
            logger.error(f"❌ Screenshot failed: {e}")
            return {"success": False, "error": str(e), "url": url}
        finally:
            if driver: driver.quit()
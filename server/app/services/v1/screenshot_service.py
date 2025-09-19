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
from io import BytesIO
from app.models.database import DatabaseSession
from app.models.project import Project
from app.services.v1.project_service import ProjectService
from app.schemas.v1.project import ProjectUpdate

try:
    from webdriver_manager.chrome import ChromeDriverManager
    WEBDRIVER_MANAGER_AVAILABLE = True
except ImportError:
    WEBDRIVER_MANAGER_AVAILABLE = False

logger = logging.getLogger(__name__)

class ScreenshotService:
    def __init__(self):
        # No temp directory needed - everything processed in memory
        logger.info(f"📁 Screenshot service initialized (memory-only processing)")
        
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
    
    def take_website_screenshot_and_save_to_db(self, url: str, project_uid: str, width: int = 1024, height: int = 768,
                                             thumb_w: int = 300, thumb_h: int = 200, quality: int = 85) -> dict:
        """Complete screenshot workflow with database save: capture -> thumbnail -> base64 -> save to DB (fully in-memory)."""
        driver = None
        try:
            logger.info(f"📸 Taking screenshot and saving to database for project {project_uid}: {url}")
            
            # Setup driver and capture
            driver = self._create_chrome_driver()
            driver.set_page_load_timeout(20)
            driver.set_window_size(width, height)
            driver.get(url)
            WebDriverWait(driver, 10).until(EC.presence_of_element_located((By.TAG_NAME, "body")))
            time.sleep(2)
            
            # Capture screenshot directly to bytes (no temp file)
            screenshot_bytes = driver.get_screenshot_as_png()
            
            # Process image directly from bytes in memory
            with Image.open(BytesIO(screenshot_bytes)) as img:
                # Smart cropping
                img_ratio, target_ratio = img.width / img.height, thumb_w / thumb_h
                if img_ratio > target_ratio:
                    new_w = int(img.height * target_ratio)
                    left = (img.width - new_w) // 2
                    img = img.crop((left, 0, left + new_w, img.height))
                else:
                    new_h = int(img.width / target_ratio)
                    top = (img.height - new_h) // 2
                    img = img.crop((0, top, img.width, top + new_h))
                
                # Resize and convert
                thumb = img.resize((thumb_w, thumb_h), Image.Resampling.LANCZOS)
                if thumb.mode in ('RGBA', 'P'):
                    rgb_img = Image.new('RGB', thumb.size, (255, 255, 255))
                    rgb_img.paste(thumb, mask=thumb.split()[-1] if thumb.mode == 'RGBA' else None)
                    thumb = rgb_img
                
                # Generate base64 directly from memory
                img_buffer = BytesIO()
                thumb.save(img_buffer, format='JPEG', quality=quality, optimize=True)
                img_buffer.seek(0)
                base64_data = f"data:image/jpeg;base64,{base64.b64encode(img_buffer.read()).decode('utf-8')}"
            
            # Save to database
            try:
                with DatabaseSession() as db:
                    project_service = ProjectService(db)
                    
                    # Create ProjectUpdate with thumbnail data
                    project_update = ProjectUpdate(thumbnail_base64=base64_data)
                    
                    # Use update_project directly with project UID and internal_update=True
                    updated_project = project_service.update_project(
                        project_id=project_uid,  
                        project_data=project_update,
                        user_info=None,
                        internal_update=True
                    )
                    
                    if updated_project:
                        logger.info(f"✅ Screenshot and database save completed for project {project_uid}")
                        return {"success": True, "database_saved": True, "url": url, "project_uid": project_uid}
                    else:
                        logger.error(f"❌ Project {project_uid} not found or update failed")
                        return {"success": True, "database_saved": False, "database_error": f"Project {project_uid} not found or update failed"}
                        
            except Exception as db_error:
                logger.error(f"❌ Database save failed: {db_error}")
                return {"success": True, "database_saved": False, "database_error": str(db_error)}
            
        except Exception as e:
            logger.error(f"❌ Screenshot failed: {e}")
            return {"success": False, "error": str(e), "url": url, "project_uid": project_uid}
        finally:
            if driver: driver.quit()
import os
import json
from datetime import datetime
from typing import Dict, List, Optional
import uuid

# Constants
STATIC_DIR = "static"
METADATA_FILE = "metadata.json"
DEFAULT_BASE_PATH = "generated_sites"

class FileManager:
    """Manages local storage of generated website files"""
    
    def __init__(self, base_path: str = DEFAULT_BASE_PATH):
        self.base_path = base_path
        os.makedirs(self.base_path, exist_ok=True)
    
    def create_project(self, project_name: Optional[str] = None) -> str:
        """Create a new project directory with unique ID"""
        # Generate unique project ID
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        project_id = str(uuid.uuid4())[:8]
        
        project_dir = os.path.join(self.base_path, f"{timestamp}_{project_id}")
        os.makedirs(project_dir, exist_ok=True)
        
        # Create standard directories
        static_dir = os.path.join(project_dir, STATIC_DIR)
        os.makedirs(static_dir, exist_ok=True)
        
        # Create metadata file
        metadata = {
            "project_id": project_id,
            "created_at": timestamp,
            "name": project_name or f"Project_{project_id}",
            "files": []
        }
        
        metadata_path = os.path.join(project_dir, METADATA_FILE)
        with open(metadata_path, "w") as f:
            json.dump(metadata, f, indent=2)
        
        return project_dir
    
    def save_file(self, project_path: str, file_path: str, content: str) -> Dict:
        """Save a file to the project directory"""
        
        # Clean file path and ensure it starts with /static/
        static_prefix = f"/{STATIC_DIR}/"
        if file_path.startswith(static_prefix):
            relative_path = file_path[len(static_prefix):]  # Remove /static/
        else:
            relative_path = file_path.lstrip("/")
        
        # Create full file path
        full_path = os.path.join(project_path, STATIC_DIR, relative_path)
        dir_path = os.path.dirname(full_path)
        os.makedirs(dir_path, exist_ok=True)
        
        # Save file
        with open(full_path, "w", encoding="utf-8") as f:
            f.write(content)
        
        # Update metadata
        metadata_path = os.path.join(project_path, METADATA_FILE)
        if os.path.exists(metadata_path):
            with open(metadata_path, "r") as f:
                metadata = json.load(f)
            
            file_info = {
                "path": file_path,
                "size": len(content),
                "created_at": datetime.now().isoformat()
            }
            
            # Update or add file info
            existing = next((f for f in metadata["files"] if f["path"] == file_path), None)
            if existing:
                existing.update(file_info)
            else:
                metadata["files"].append(file_info)
            
            with open(metadata_path, "w") as f:
                json.dump(metadata, f, indent=2)
        
        return {
            "path": full_path,
            "relative_path": file_path,
            "size": len(content),
            "saved": True
        }
    
    def save_artifacts(self, artifacts: List[Dict], project_name: Optional[str] = None) -> Dict:
        """Save all artifacts from parsed content"""
        project_path = self.create_project(project_name)
        saved_files = []
        for artifact in artifacts:
            for action in artifact.get("actions", []):
                if action.get("type") == "file" and action.get("filePath") and action.get("content") is not None:
                    result = self.save_file(
                        project_path,
                        action["filePath"],
                        action["content"]
                    )
                    saved_files.append(result)
        return {
            "project_path": project_path,
            "project_url": f"/preview/{os.path.basename(project_path)}",
            "files_saved": len(saved_files),
            "files": saved_files
        }
    
    def get_project_files(self, project_id: str) -> List[Dict]:
        """Get all files in a project"""
        project_dir = None
        for item in os.listdir(self.base_path):
            item_path = os.path.join(self.base_path, item)
            if os.path.isdir(item_path) and project_id in item:
                project_dir = item_path
                break
        
        if not project_dir or not os.path.exists(project_dir):
            return []
        
        metadata_path = os.path.join(project_dir, METADATA_FILE)
        if os.path.exists(metadata_path):
            with open(metadata_path, "r") as f:
                metadata = json.load(f)
                return metadata.get("files", [])
        
        return []

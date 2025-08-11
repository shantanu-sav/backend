import os
import json
import shutil
from pathlib import Path
from datetime import datetime
from typing import Dict, List, Optional
import hashlib

class FileManager:
    """Manages local storage of generated website files"""
    
    def __init__(self, base_path: str = "generated_sites"):
        self.base_path = Path(base_path)
        self.base_path.mkdir(exist_ok=True)
    
    def create_project(self, project_name: Optional[str] = None) -> str:
        """Create a new project directory with unique ID"""
        # Generate unique project ID
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        project_id = hashlib.md5(f"{timestamp}_{project_name or 'project'}".encode()).hexdigest()[:8]
        
        project_dir = self.base_path / f"{timestamp}_{project_id}"
        project_dir.mkdir(exist_ok=True)
        
        # Create standard directories
        (project_dir / "static").mkdir(exist_ok=True)
        
        # Create metadata file
        metadata = {
            "project_id": project_id,
            "created_at": timestamp,
            "name": project_name or f"Project_{project_id}",
            "files": []
        }
        
        with open(project_dir / "metadata.json", "w") as f:
            json.dump(metadata, f, indent=2)
        
        return str(project_dir)
    
    def save_file(self, project_path: str, file_path: str, content: str) -> Dict:
        """Save a file to the project directory"""
        project_dir = Path(project_path)
        
        # Clean file path and ensure it starts with /static/
        if file_path.startswith("/static/"):
            relative_path = file_path[8:]  # Remove /static/
        else:
            relative_path = file_path.lstrip("/")
        
        # Create full file path
        full_path = project_dir / "static" / relative_path
        full_path.parent.mkdir(parents=True, exist_ok=True)
        
        # Save file
        with open(full_path, "w", encoding="utf-8") as f:
            f.write(content)
        
        # Update metadata
        metadata_path = project_dir / "metadata.json"
        if metadata_path.exists():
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
            "path": str(full_path),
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
            "project_url": f"/preview/{Path(project_path).name}",
            "files_saved": len(saved_files),
            "files": saved_files
        }
    
    def get_project_files(self, project_id: str) -> List[Dict]:
        """Get all files in a project"""
        project_dir = None
        for path in self.base_path.iterdir():
            if project_id in path.name:
                project_dir = path
                break
        
        if not project_dir or not project_dir.exists():
            return []
        
        metadata_path = project_dir / "metadata.json"
        if metadata_path.exists():
            with open(metadata_path, "r") as f:
                metadata = json.load(f)
                return metadata.get("files", [])
        
        return []

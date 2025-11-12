from pathlib import Path
import shutil
import os

def copy_template_files(project_path):
    """Copy inspector.js, savBadge.js, and sav_favicon.svg to the client's public directory."""
    try:
        templates_dir = Path(__file__).parent / 'templates'
        
        # Create public directory
        public_dir = project_path / 'client' / 'public'
        public_dir.mkdir(parents=True, exist_ok=True)
        
        # Files to copy to public directory
        public_files = [
            ('inspector.js', 'inspector.js'),
            ('savBadge.js', 'savBadge.js'),
            ('sav_favicon.svg', 'sav_favicon.svg')
        ]
        
        # Copy files to public directory
        for src_name, dest_name in public_files:
            src_file = templates_dir / src_name
            dest_file = public_dir / dest_name
            
            if not src_file.exists():
                print(f"⚠️ Warning: {src_name} template not found at {src_file}")
                continue
            
            shutil.copy(src_file, dest_file)
            print(f"✅ Copied {src_name} to {dest_file}")
            
    except Exception as e:
        print(f"❌ Failed to copy template files: {e}")
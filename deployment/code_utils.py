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


def get_template_files_for_sandbox(templates_dir=None):
    """
    Get template files to copy to E2B sandbox's public directory.
    
    Returns list of (dest_path, content) tuples for async writing to sandbox.
    This prepares files before build for runtime availability.
    """
    if templates_dir is None:
        templates_dir = Path(__file__).parent / 'templates'
    
    files_to_copy = [
        ('inspector.js', 'client/public/inspector.js'),
        ('savBadge.js', 'client/public/savBadge.js'),
        ('sav_favicon.svg', 'client/public/sav_favicon.svg'),
    ]
    
    copied = []
    for src_name, dest_path in files_to_copy:
        src_file = templates_dir / src_name
        if src_file.exists():
            try:
                content = src_file.read_text(encoding='utf-8')
                copied.append((dest_path, content))
            except Exception as e:
                print(f"⚠️ Failed to read {src_name}: {e}")
        else:
            print(f"⚠️ Template {src_name} not found at {src_file}")
    
    return copied
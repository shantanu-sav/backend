from pathlib import Path
import shutil
import os

def copy_inspector_js(project_path):
    """Copy inspector.js to the client's public directory."""
    try:
        inspector_src = Path(__file__).parent / 'templates' / 'inspector.js'
        inspector_dest = project_path / 'client' / 'public' / 'inspector.js'

        if not inspector_src.exists():
            print(f"⚠️ Warning: inspector.js template not found at {inspector_src}")
            return

        inspector_dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(inspector_src, inspector_dest)
        print(f"✅ Copied inspector.js to {inspector_dest}")
    except Exception as e:
        print(f"❌ Failed to copy inspector.js: {e}")
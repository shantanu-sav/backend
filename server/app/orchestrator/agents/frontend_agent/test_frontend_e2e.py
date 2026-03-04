"""
Frontend Agent — End-to-End Test Suite
========================================

Tests the full pipeline from code creation → file save → Git → GitHub → Vercel deployment.

Layers:
  1. Agent code creation (mocked LLM + sandbox)
  2. File saving to disk
  3. Git init + commit
  4. GitHub repo creation + push
  5. Vercel deployment
  6. Full pipeline integration

Usage:
    cd server
    python -m pytest app/orchestrator/agents/frontend_agent/test_frontend_e2e.py -v

    # Or run specific test classes:
    python -m pytest app/orchestrator/agents/frontend_agent/test_frontend_e2e.py::TestFileSave -v
    python -m pytest app/orchestrator/agents/frontend_agent/test_frontend_e2e.py::TestFullPipeline -v
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import shutil
import sys
import tempfile
import time
from pathlib import Path
from typing import Any, Dict, List, Optional
from unittest.mock import AsyncMock, MagicMock, patch, PropertyMock
from datetime import datetime

import pytest

logger = logging.getLogger("test_frontend_e2e")

# =========================================================================
# DUMMY UPSTREAM DATA (reused from test_frontend_agent.py)
# =========================================================================

DUMMY_BLUEPRINT = {
    "project_name": "Lens & Light Photography",
    "business_info": {
        "type": "portfolio",
        "name": "Lens & Light",
        "description": "Freelance photographer portfolio showcasing landscape and portrait photography work.",
    },
    "design_system": {
        "color_palette": {
            "primary": "#1A1A2E",
            "secondary": "#16213E",
            "accent": "#E94560",
            "background": "#0F0F0F",
            "text": "#EAEAEA",
            "muted": "#6B6B6B",
        },
        "typography": {
            "heading_font": "Playfair Display",
            "body_font": "Inter",
            "base_size": "16px",
        },
        "spacing_unit": "8px",
        "border_radius": "4px",
        "style_direction": (
            "Dark, cinematic aesthetic. Full-bleed hero images, minimal chrome, "
            "smooth fade-in animations. Typography-driven with generous negative space."
        ),
    },
    "file_tree": [
        {"path": "src/app/layout.tsx", "agent": "frontend", "description": "Root layout with dark theme"},
        {"path": "src/app/page.tsx", "agent": "frontend", "description": "Homepage with hero image"},
        {"path": "src/app/gallery/page.tsx", "agent": "frontend", "description": "Photo gallery with lightbox"},
        {"path": "src/app/about/page.tsx", "agent": "frontend", "description": "About the photographer"},
        {"path": "src/app/contact/page.tsx", "agent": "frontend", "description": "Contact form page"},
        {"path": "src/components/Navbar.tsx", "agent": "frontend", "description": "Navigation bar"},
        {"path": "src/components/Footer.tsx", "agent": "frontend", "description": "Footer"},
        {"path": "src/components/GalleryGrid.tsx", "agent": "frontend", "description": "Masonry gallery grid"},
        {"path": "src/app/globals.css", "agent": "frontend", "description": "Global styles"},
        {"path": "package.json", "agent": "frontend", "description": "Dependencies"},
        {"path": "tailwind.config.ts", "agent": "frontend", "description": "Tailwind config"},
        {"path": "next.config.js", "agent": "frontend", "description": "Next.js config"},
        {"path": "tsconfig.json", "agent": "frontend", "description": "TypeScript config"},
    ],
    "dependencies": {
        "frontend": [
            "next@14.2.3",
            "react@18.2.0",
            "react-dom@18.2.0",
            "typescript@5.4.5",
            "tailwindcss@3.4.3",
        ],
    },
}

DUMMY_SEO_DATA = {
    "site": {
        "title": "Lens & Light — Landscape & Portrait Photography",
        "description": "Freelance photographer portfolio showcasing stunning landscape and portrait photography.",
        "og_image": "/og-hero.jpg",
    },
    "pages": {
        "/": {"title": "Lens & Light — Photography Portfolio", "description": "Stunning landscape and portrait photography.", "sitemap_priority": 1.0},
        "/gallery": {"title": "Gallery — Lens & Light", "description": "Browse the full photo collection.", "sitemap_priority": 0.9},
        "/about": {"title": "About — Lens & Light", "description": "Meet the photographer behind the lens.", "sitemap_priority": 0.7},
        "/contact": {"title": "Contact — Lens & Light", "description": "Get in touch for bookings and inquiries.", "sitemap_priority": 0.6},
    },
}

DUMMY_CONTENT_DATA = {
    "homepage": {
        "hero": {
            "headline": "Capturing moments that last forever.",
            "subtitle": "Landscape & portrait photography by Lens & Light.",
            "cta_text": "View Gallery",
            "cta_link": "/gallery",
        },
    },
    "navigation": {
        "logo_text": "Lens & Light",
        "links": [
            {"label": "Gallery", "href": "/gallery"},
            {"label": "About", "href": "/about"},
            {"label": "Contact", "href": "/contact"},
        ],
    },
    "footer": {
        "tagline": "Every frame tells a story.",
        "copyright": "© 2026 Lens & Light. All rights reserved.",
    },
}

DUMMY_INTENT_DATA = {
    # Core Classification
    "intent": "new_project",
    "is_modification": False,
    "is_bug_fix": False,

    # Business Context
    "business_type": "portfolio",
    "business_name": None,
    "business_description": "Freelance photographer portfolio showcasing landscape and portrait photography work.",

    # Complexity & Scope
    "complexity": "simple",
    "scope": {
        "pages": ["home", "gallery", "about", "contact"],
        "features": ["image-gallery", "contact-form"],
        "has_backend": False,
        "has_database": False,
        "has_auth": False,
    },

    # Routing Signals
    "needs_backend": False,
    "needs_database": False,
    "third_party_hints": [],

    # Design Hints
    "tone": "clean, minimal, professional",
    "target_audience": None,
    "color_preferences": "dark theme",
    "reference_sites": [],
    "framework_preference": None,

    # Modification-Specific (not applicable)
    "modification_scope": None,
    "affected_files_hint": [],

    # Metadata
    "estimated_files": 8,
    "confidence": 0.98,
    "ambiguity_reason": None,
}


# =========================================================================
# MOCK GENERATED FILES — represents what the Frontend Agent would output
# =========================================================================

MOCK_GENERATED_FILES: Dict[str, str] = {
    "client/package.json": json.dumps({
        "name": "lens-and-light",
        "version": "0.1.0",
        "scripts": {"dev": "next dev", "build": "next build", "start": "next start"},
        "dependencies": {
            "next": "14.2.3",
            "react": "18.2.0",
            "react-dom": "18.2.0",
        },
        "devDependencies": {
            "typescript": "5.4.5",
            "tailwindcss": "3.4.3",
            "@types/react": "18.2.79",
            "@types/node": "20.12.7",
        },
    }, indent=2),
    "client/next.config.js": "/** @type {import('next').NextConfig} */\nmodule.exports = { reactStrictMode: true, images: { domains: [] } };\n",
    "client/tsconfig.json": json.dumps({
        "compilerOptions": {
            "target": "ES2017",
            "lib": ["dom", "dom.iterable", "esnext"],
            "jsx": "preserve",
            "module": "esnext",
            "moduleResolution": "bundler",
            "strict": True,
        },
    }, indent=2),
    "client/tailwind.config.ts": (
        "import type { Config } from 'tailwindcss';\n"
        "const config: Config = {\n"
        "  content: ['./src/**/*.{js,ts,jsx,tsx}'],\n"
        "  theme: { extend: { colors: { primary: '#1A1A2E', accent: '#E94560' } } },\n"
        "  plugins: [],\n"
        "};\n"
        "export default config;\n"
    ),
    "client/src/app/layout.tsx": (
        "import './globals.css';\n"
        "export const metadata = { title: 'Lens & Light', description: 'Landscape & portrait photography portfolio' };\n"
        "export default function RootLayout({ children }: { children: React.ReactNode }) {\n"
        "  return <html lang='en' className='dark'><body className='bg-black text-white'>{children}</body></html>;\n"
        "}\n"
    ),
    "client/src/app/page.tsx": (
        "export const metadata = { title: 'Lens & Light — Photography Portfolio' };\n"
        "export default function Home() {\n"
        "  return (\n"
        "    <main>\n"
        "      <h1>Capturing moments that last forever.</h1>\n"
        "      <p>Landscape & portrait photography by Lens & Light.</p>\n"
        "      <a href='/gallery'>View Gallery</a>\n"
        "    </main>\n"
        "  );\n"
        "}\n"
    ),
    "client/src/app/gallery/page.tsx": (
        "export const metadata = { title: 'Gallery — Lens & Light' };\n"
        "export default function Gallery() {\n"
        "  return <main><h1>Gallery</h1></main>;\n"
        "}\n"
    ),
    "client/src/app/about/page.tsx": (
        "export const metadata = { title: 'About — Lens & Light' };\n"
        "export default function About() {\n"
        "  return <main><h1>About the Photographer</h1></main>;\n"
        "}\n"
    ),
    "client/src/app/contact/page.tsx": (
        "export const metadata = { title: 'Contact — Lens & Light' };\n"
        "export default function Contact() {\n"
        "  return <main><h1>Get in Touch</h1><form></form></main>;\n"
        "}\n"
    ),
    "client/src/app/globals.css": (
        "@tailwind base;\n@tailwind components;\n@tailwind utilities;\n"
        ":root { --color-primary: #1A1A2E; --color-accent: #E94560; }\n"
        "body { background: #0F0F0F; color: #EAEAEA; }\n"
    ),
    "client/src/components/Navbar.tsx": (
        "export function Navbar() {\n"
        "  return <nav><a href='/'>Lens & Light</a></nav>;\n"
        "}\n"
    ),
    "client/src/components/Footer.tsx": (
        "export function Footer() {\n"
        "  return <footer><p>© 2026 Lens & Light. All rights reserved.</p></footer>;\n"
        "}\n"
    ),
    "client/src/components/GalleryGrid.tsx": (
        "interface GalleryGridProps { images: { src: string; alt: string }[] }\n"
        "export function GalleryGrid({ images }: GalleryGridProps) {\n"
        "  return (\n"
        "    <div className='columns-2 md:columns-3 gap-4'>\n"
        "      {images.map((img, i) => <img key={i} src={img.src} alt={img.alt} className='mb-4 rounded' />)}\n"
        "    </div>\n"
        "  );\n"
        "}\n"
    ),
}


# =========================================================================
# CONSTANTS
# =========================================================================

TEST_PROJECT_UID = "test-e2e-lens-light-001"
TEST_SESSION_ID = "test-session-e2e-001"
GITHUB_REPO_PREFIX = "vibebuilder-"


# =========================================================================
# LAYER 1: Agent Code Creation Tests
# =========================================================================

class TestAgentCodeCreation:
    """Test the Frontend Agent produces valid code output."""

    @pytest.fixture
    def mock_agent_result(self) -> Dict[str, Any]:
        """Simulate the result dict that FrontendAgent.execute() returns."""
        return {
            "status": "success",
            "build_success": True,
            "files_created": list(MOCK_GENERATED_FILES.keys()),
            "iterations_used": 2,
            "escalated": False,
            "model_used": "claude-sonnet-4-5-20250929",
            "total_tool_calls": 8,
            "total_input_tokens": 15000,
            "total_output_tokens": 4000,
            "preview_url": "http://localhost:3000",
            "duration_ms": 45000,
            "guardrails": {
                "summary": {"passed_checks": 5, "total_checks": 5},
                "checks": {
                    "build_passes": True,
                    "file_tree_coverage": True,
                    "seo_metadata": True,
                    "content_fidelity": True,
                    "no_placeholder_text": True,
                },
            },
        }

    def test_agent_result_has_required_keys(self, mock_agent_result: Dict):
        """Agent result must contain all keys consumed by downstream pipeline."""
        required_keys = ["status", "build_success", "files_created"]
        for key in required_keys:
            assert key in mock_agent_result, f"Missing key: {key}"

    def test_agent_produces_files(self, mock_agent_result: Dict):
        """Agent must produce at least one file."""
        assert len(mock_agent_result["files_created"]) > 0

    def test_agent_output_has_package_json(self, mock_agent_result: Dict):
        """package.json must be in generated files (required for Vercel build)."""
        files = mock_agent_result["files_created"]
        has_package_json = any("package.json" in f for f in files)
        assert has_package_json, "No package.json found in agent output"

    def test_agent_build_success(self, mock_agent_result: Dict):
        """Build must have passed in the sandbox before proceeding."""
        assert mock_agent_result["build_success"] is True

    def test_agent_has_guardrails(self, mock_agent_result: Dict):
        """Guardrails must run and pass."""
        guardrails = mock_agent_result.get("guardrails", {})
        summary = guardrails.get("summary", {})
        assert summary.get("passed_checks") == summary.get("total_checks")

    def test_generated_files_are_valid(self):
        """All mock generated files must have non-empty content."""
        for path, content in MOCK_GENERATED_FILES.items():
            assert content.strip(), f"File {path} has empty content"

    def test_file_tree_coverage(self):
        """Generated files should cover critical paths from blueprint file_tree."""
        generated_paths = set(MOCK_GENERATED_FILES.keys())
        # Check key files exist (under client/ prefix)
        critical_files = ["client/package.json", "client/src/app/layout.tsx", "client/src/app/page.tsx"]
        for f in critical_files:
            assert f in generated_paths, f"Critical file {f} missing from generated output"


# =========================================================================
# LAYER 2: File Save Tests
# =========================================================================

class TestFileSave:
    """Test saving generated files to disk (StreamingOperations.file_save_operation)."""

    @pytest.fixture
    def temp_base_dir(self, tmp_path: Path) -> Path:
        """Create a temporary base directory for static files."""
        return tmp_path / "static_files"

    @pytest.mark.asyncio
    async def test_file_save_creates_directory_structure(self, temp_base_dir: Path):
        """file_save_operation creates correct directory tree on disk."""
        with patch("app.services.v1.streaming_operations.STATIC_FILES_PATH", str(temp_base_dir)):
            from app.services.v1.streaming_operations import StreamingOperations

            project_path, saved_files = await StreamingOperations.file_save_operation(
                files_dict=MOCK_GENERATED_FILES,
                project_uid=TEST_PROJECT_UID,
            )

            assert project_path.exists()
            assert len(saved_files) == len(MOCK_GENERATED_FILES)

            # Verify files on disk
            for relative_path in MOCK_GENERATED_FILES:
                full_path = project_path / relative_path
                assert full_path.exists(), f"File not written: {relative_path}"
                assert full_path.read_text(encoding="utf-8") == MOCK_GENERATED_FILES[relative_path]

    @pytest.mark.asyncio
    async def test_file_save_creates_manifest(self, temp_base_dir: Path):
        """file_save_operation writes a project.json manifest."""
        with patch("app.services.v1.streaming_operations.STATIC_FILES_PATH", str(temp_base_dir)):
            from app.services.v1.streaming_operations import StreamingOperations

            project_path, _ = await StreamingOperations.file_save_operation(
                files_dict=MOCK_GENERATED_FILES,
                project_uid=TEST_PROJECT_UID,
            )

            manifest_path = project_path / "project.json"
            assert manifest_path.exists(), "Manifest file not created"

            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            assert manifest["project_uid"] == TEST_PROJECT_UID
            assert manifest["file_count"] == len(MOCK_GENERATED_FILES)
            assert len(manifest["files"]) == len(MOCK_GENERATED_FILES)

    @pytest.mark.asyncio
    async def test_file_save_creates_upload_dirs(self, temp_base_dir: Path):
        """file_save_operation creates image upload directories."""
        with patch("app.services.v1.streaming_operations.STATIC_FILES_PATH", str(temp_base_dir)):
            from app.services.v1.streaming_operations import StreamingOperations

            project_path, _ = await StreamingOperations.file_save_operation(
                files_dict=MOCK_GENERATED_FILES,
                project_uid=TEST_PROJECT_UID,
            )

            public_images = project_path / "files" / "public" / "images"
            private_images = project_path / "files" / "private" / "images"
            assert public_images.exists(), "Public images dir not created"
            assert private_images.exists(), "Private images dir not created"

    @pytest.mark.asyncio
    async def test_file_save_skips_empty_files(self, temp_base_dir: Path):
        """Empty files are skipped without raising errors."""
        with patch("app.services.v1.streaming_operations.STATIC_FILES_PATH", str(temp_base_dir)):
            from app.services.v1.streaming_operations import StreamingOperations

            files_with_empty = {
                **MOCK_GENERATED_FILES,
                "client/empty.txt": "",
                "": "should-be-skipped",
            }

            project_path, saved_files = await StreamingOperations.file_save_operation(
                files_dict=files_with_empty,
                project_uid=TEST_PROJECT_UID,
            )

            # Empty and path-less entries should be skipped
            assert len(saved_files) == len(MOCK_GENERATED_FILES)

    @pytest.mark.asyncio
    async def test_file_save_raises_on_all_empty(self, temp_base_dir: Path):
        """Should raise if no files are saved at all."""
        with patch("app.services.v1.streaming_operations.STATIC_FILES_PATH", str(temp_base_dir)):
            from app.services.v1.streaming_operations import StreamingOperations

            with pytest.raises(ValueError, match="No files saved"):
                await StreamingOperations.file_save_operation(
                    files_dict={"": "", "also-empty": ""},
                    project_uid=TEST_PROJECT_UID,
                )

    @pytest.mark.asyncio
    async def test_recover_generation_state(self, temp_base_dir: Path):
        """Recover state from previously saved files."""
        with patch("app.services.v1.streaming_operations.STATIC_FILES_PATH", str(temp_base_dir)):
            from app.services.v1.streaming_operations import StreamingOperations

            # First, save files
            project_path, saved_files = await StreamingOperations.file_save_operation(
                files_dict=MOCK_GENERATED_FILES,
                project_uid=TEST_PROJECT_UID,
            )

            # Then, recover state
            recovered = await StreamingOperations.recover_generation_state(TEST_PROJECT_UID)

            assert recovered is not None
            assert recovered["file_count"] == len(MOCK_GENERATED_FILES)
            assert recovered["project_path"] == project_path

            # Verify file contents match
            for path, content in MOCK_GENERATED_FILES.items():
                assert recovered["files"].get(path) == content, f"Content mismatch for {path}"


# =========================================================================
# LAYER 3: Git Commit Tests
# =========================================================================

class TestGitCommit:
    """Test Git initialization and commit operations."""

    @pytest.fixture
    def mock_git_service(self):
        """Mock git_service with successful outcomes."""
        with patch("app.services.v1.streaming_operations.git_service") as mock:
            mock.init_project_repo_async = AsyncMock(return_value={
                "success": True,
                "message": "Repository initialized",
            })
            mock.commit_and_push_async = AsyncMock(return_value={
                "success": True,
                "commit_hash": "abc1234def5678",
                "message": "VibeBuilder auto-save: 11 files updated",
            })
            yield mock

    @pytest.mark.asyncio
    async def test_git_commit_success(self, mock_git_service, tmp_path: Path):
        """Successful git commit returns commit hash."""
        from app.services.v1.streaming_operations import StreamingOperations

        saved_files = list(MOCK_GENERATED_FILES.keys())
        result = await StreamingOperations.git_commit_operation(
            project_uid=TEST_PROJECT_UID,
            project_path=tmp_path,
            saved_files=saved_files,
        )

        assert result["success"] is True
        assert "commit_hash" in result
        mock_git_service.init_project_repo_async.assert_awaited_once()
        mock_git_service.commit_and_push_async.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_git_commit_init_failure(self, tmp_path: Path):
        """Git init failure raises RuntimeError."""
        with patch("app.services.v1.streaming_operations.git_service") as mock:
            mock.init_project_repo_async = AsyncMock(return_value={
                "success": False,
                "error": "Permission denied",
            })

            from app.services.v1.streaming_operations import StreamingOperations

            with pytest.raises(RuntimeError, match="Git init failed"):
                await StreamingOperations.git_commit_operation(
                    project_uid=TEST_PROJECT_UID,
                    project_path=tmp_path,
                    saved_files=list(MOCK_GENERATED_FILES.keys()),
                )

    @pytest.mark.asyncio
    async def test_git_commit_commit_failure(self, tmp_path: Path):
        """Git commit failure raises RuntimeError."""
        with patch("app.services.v1.streaming_operations.git_service") as mock:
            mock.init_project_repo_async = AsyncMock(return_value={"success": True})
            mock.commit_and_push_async = AsyncMock(return_value={
                "success": False,
                "error": "Nothing to commit",
            })

            from app.services.v1.streaming_operations import StreamingOperations

            with pytest.raises(RuntimeError, match="Git commit failed"):
                await StreamingOperations.git_commit_operation(
                    project_uid=TEST_PROJECT_UID,
                    project_path=tmp_path,
                    saved_files=list(MOCK_GENERATED_FILES.keys()),
                )


# =========================================================================
# LAYER 4: GitHub Push Tests
# =========================================================================

class TestGitHubPush:
    """Test GitHub repo creation and push."""

    @pytest.fixture
    def mock_git_service(self):
        """Mock git_service with successful GitHub operations."""
        with patch("app.services.v1.streaming_operations.git_service") as mock:
            mock.create_github_repo_and_push_async = AsyncMock(return_value={
                "success": True,
                "repo_url": f"https://github.com/vibebuilder/{GITHUB_REPO_PREFIX}{TEST_PROJECT_UID}",
                "repo_name": f"{GITHUB_REPO_PREFIX}{TEST_PROJECT_UID}",
                "clone_url": f"https://github.com/vibebuilder/{GITHUB_REPO_PREFIX}{TEST_PROJECT_UID}.git",
            })
            yield mock

    @pytest.mark.asyncio
    async def test_github_push_success(self, mock_git_service, tmp_path: Path):
        """Successful GitHub push returns repo URL."""
        from app.services.v1.streaming_operations import StreamingOperations

        result = await StreamingOperations.github_deployment_operation(
            project_uid=TEST_PROJECT_UID,
            project_path=tmp_path,
            saved_files=list(MOCK_GENERATED_FILES.keys()),
        )

        assert result["success"] is True
        assert "repo_url" in result
        assert TEST_PROJECT_UID in result["repo_url"]
        mock_git_service.create_github_repo_and_push_async.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_github_push_failure(self, tmp_path: Path):
        """GitHub push failure raises RuntimeError."""
        with patch("app.services.v1.streaming_operations.git_service") as mock:
            mock.create_github_repo_and_push_async = AsyncMock(return_value={
                "success": False,
                "error": "Repository limit exceeded",
            })

            from app.services.v1.streaming_operations import StreamingOperations

            with pytest.raises(RuntimeError, match="GitHub deployment failed"):
                await StreamingOperations.github_deployment_operation(
                    project_uid=TEST_PROJECT_UID,
                    project_path=tmp_path,
                    saved_files=list(MOCK_GENERATED_FILES.keys()),
                )

    @pytest.mark.asyncio
    async def test_github_push_repo_name_format(self, mock_git_service, tmp_path: Path):
        """Repo name follows the expected prefix + project_uid format."""
        from app.services.v1.streaming_operations import StreamingOperations

        result = await StreamingOperations.github_deployment_operation(
            project_uid=TEST_PROJECT_UID,
            project_path=tmp_path,
            saved_files=list(MOCK_GENERATED_FILES.keys()),
        )

        expected_name = f"{GITHUB_REPO_PREFIX}{TEST_PROJECT_UID}"
        assert result["repo_name"] == expected_name


# =========================================================================
# LAYER 5: Vercel Deployment Tests
# =========================================================================

class TestVercelDeployment:
    """Test Vercel deployment via VercelDeployer."""

    @pytest.fixture
    def mock_vercel_deployer(self):
        """Mock VercelDeployer with successful deployment."""
        mock_deployer = MagicMock()
        mock_deployer.deploy.return_value = {
            "status": "READY",
            "final_url": f"https://{GITHUB_REPO_PREFIX}{TEST_PROJECT_UID}.vercel.app",
            "deployment_id": "dpl_test_12345",
            "project_id": "prj_test_67890",
            "created_at": datetime.utcnow().isoformat(),
            "build_errors": None,
        }
        mock_deployer.upsert_environment_variable = MagicMock()
        return mock_deployer

    @pytest.fixture
    def mock_settings(self):
        """Mock settings with Vercel credentials."""
        with patch("app.services.v1.streaming_operations.settings") as mock:
            mock.vercel_token = "test-vercel-token-xxx"
            mock.vercel_team_id = "team_test_123"
            yield mock

    @pytest.fixture
    def mock_checkpoint(self):
        """Mock SessionService.update_checkpoint to avoid DB calls."""
        with patch("app.services.v1.streaming_operations.SessionService") as mock:
            mock.update_checkpoint = AsyncMock()
            yield mock

    @pytest.mark.asyncio
    async def test_vercel_deploy_success(self, mock_vercel_deployer, mock_settings, mock_checkpoint, tmp_path: Path):
        """Successful Vercel deployment returns URL and READY status."""
        with patch("app.services.v1.streaming_operations.VercelDeployer", return_value=mock_vercel_deployer):
            from app.services.v1.streaming_operations import StreamingOperations

            result = await StreamingOperations.vercel_deployment_operation(
                project_uid=TEST_PROJECT_UID,
                project_path=tmp_path,
            )

            assert result["status"] == "READY"
            assert "vercel.app" in result["final_url"]
            assert result["deployment_id"] == "dpl_test_12345"

    @pytest.mark.asyncio
    async def test_vercel_deploy_called_with_correct_params(self, mock_vercel_deployer, mock_settings, mock_checkpoint, tmp_path: Path):
        """Vercel deployer is called with correct project name, target, and root_directory."""
        with patch("app.services.v1.streaming_operations.VercelDeployer", return_value=mock_vercel_deployer) as MockDeployer:
            from app.services.v1.streaming_operations import StreamingOperations

            await StreamingOperations.vercel_deployment_operation(
                project_uid=TEST_PROJECT_UID,
                project_path=tmp_path,
            )

            # Verify VercelDeployer was instantiated with correct credentials
            MockDeployer.assert_called_once_with(
                token="test-vercel-token-xxx",
                team_id="team_test_123",
            )

            # Verify deploy() was called with correct args
            mock_vercel_deployer.deploy.assert_called_once()
            call_kwargs = mock_vercel_deployer.deploy.call_args
            # Check positional or keyword arguments
            assert call_kwargs.kwargs.get("project_name") or call_kwargs[1].get("project_name")

    @pytest.mark.asyncio
    async def test_vercel_deploy_failure_status(self, mock_settings, mock_checkpoint, tmp_path: Path):
        """Failed Vercel deployment (non-READY status) raises RuntimeError."""
        failed_deployer = MagicMock()
        failed_deployer.deploy.return_value = {
            "status": "ERROR",
            "final_url": None,
            "build_errors": "Module not found: Can't resolve '@/components/Missing'",
        }

        with patch("app.services.v1.streaming_operations.VercelDeployer", return_value=failed_deployer):
            from app.services.v1.streaming_operations import StreamingOperations

            with pytest.raises(RuntimeError, match="Vercel deployment failed"):
                await StreamingOperations.vercel_deployment_operation(
                    project_uid=TEST_PROJECT_UID,
                    project_path=tmp_path,
                )

    @pytest.mark.asyncio
    async def test_vercel_deploy_none_result(self, mock_settings, mock_checkpoint, tmp_path: Path):
        """None result from deployer raises RuntimeError."""
        null_deployer = MagicMock()
        null_deployer.deploy.return_value = None

        with patch("app.services.v1.streaming_operations.VercelDeployer", return_value=null_deployer):
            from app.services.v1.streaming_operations import StreamingOperations

            with pytest.raises(RuntimeError, match="Vercel deployment failed"):
                await StreamingOperations.vercel_deployment_operation(
                    project_uid=TEST_PROJECT_UID,
                    project_path=tmp_path,
                )

    @pytest.mark.asyncio
    async def test_vercel_deploy_with_env_vars(self, mock_vercel_deployer, mock_settings, mock_checkpoint, tmp_path: Path):
        """Environment variables are set before deployment."""
        with patch("app.services.v1.streaming_operations.VercelDeployer", return_value=mock_vercel_deployer):
            from app.services.v1.streaming_operations import StreamingOperations

            env_vars = {
                "VITE_API_URL": "https://api.test.example.com",
                "NEXT_PUBLIC_SUPABASE_URL": "https://abc.supabase.co",
            }

            result = await StreamingOperations.vercel_deployment_operation(
                project_uid=TEST_PROJECT_UID,
                project_path=tmp_path,
                env_vars=env_vars,
            )

            assert result["status"] == "READY"
            # Verify env vars were set
            assert mock_vercel_deployer.upsert_environment_variable.call_count == len(env_vars)

    @pytest.mark.asyncio
    async def test_vercel_deploy_env_var_failure_non_blocking(self, mock_vercel_deployer, mock_settings, mock_checkpoint, tmp_path: Path):
        """Env var setting failure should NOT block deployment."""
        mock_vercel_deployer.upsert_environment_variable.side_effect = Exception("API rate limit")

        with patch("app.services.v1.streaming_operations.VercelDeployer", return_value=mock_vercel_deployer):
            from app.services.v1.streaming_operations import StreamingOperations

            # Should still succeed — env var failure is logged but not raised
            result = await StreamingOperations.vercel_deployment_operation(
                project_uid=TEST_PROJECT_UID,
                project_path=tmp_path,
                env_vars={"VITE_API_URL": "https://api.test.example.com"},
            )

            assert result["status"] == "READY"

    @pytest.mark.asyncio
    async def test_vercel_deploy_checkpoint_updates(self, mock_vercel_deployer, mock_settings, mock_checkpoint, tmp_path: Path):
        """Deployment checkpoints are updated (PROCESSING → COMPLETED)."""
        with patch("app.services.v1.streaming_operations.VercelDeployer", return_value=mock_vercel_deployer):
            from app.services.v1.streaming_operations import StreamingOperations

            await StreamingOperations.vercel_deployment_operation(
                project_uid=TEST_PROJECT_UID,
                project_path=tmp_path,
            )

            # Verify checkpoints were updated
            calls = mock_checkpoint.update_checkpoint.call_args_list
            assert len(calls) >= 2, "Expected at least PROCESSING and COMPLETED checkpoints"

            # First call should be PROCESSING
            first_call = calls[0]
            assert first_call.kwargs.get("status").value == "processing" or str(first_call.kwargs.get("status")) == "CheckpointStatus.PROCESSING"

            # Last call should be COMPLETED
            last_call = calls[-1]
            assert last_call.kwargs.get("status").value == "completed" or str(last_call.kwargs.get("status")) == "CheckpointStatus.COMPLETED"


# =========================================================================
# LAYER 6: Full Pipeline Integration Tests
# =========================================================================

class TestFullPipeline:
    """
    Integration tests that verify the complete pipeline:
    Agent output → File Save → Git Commit → GitHub Push → Vercel Deploy.
    
    All external services are mocked, but the data flow between layers is real.
    """

    @pytest.fixture
    def temp_base_dir(self, tmp_path: Path) -> Path:
        """Temporary static files directory."""
        return tmp_path / "static_files"

    @pytest.fixture
    def mock_all_services(self):
        """Patch all external services for full pipeline test."""
        patches = {}

        # Git service
        patches["git"] = patch("app.services.v1.streaming_operations.git_service")
        mock_git = patches["git"].start()
        mock_git.init_project_repo_async = AsyncMock(return_value={"success": True})
        mock_git.commit_and_push_async = AsyncMock(return_value={
            "success": True,
            "commit_hash": "e2e1234abcdef",
        })
        mock_git.create_github_repo_and_push_async = AsyncMock(return_value={
            "success": True,
            "repo_url": f"https://github.com/vibebuilder/{GITHUB_REPO_PREFIX}{TEST_PROJECT_UID}",
            "repo_name": f"{GITHUB_REPO_PREFIX}{TEST_PROJECT_UID}",
            "clone_url": f"https://github.com/vibebuilder/{GITHUB_REPO_PREFIX}{TEST_PROJECT_UID}.git",
        })

        # Vercel deployer
        mock_deployer = MagicMock()
        mock_deployer.deploy.return_value = {
            "status": "READY",
            "final_url": f"https://{GITHUB_REPO_PREFIX}{TEST_PROJECT_UID}.vercel.app",
            "deployment_id": "dpl_e2e_test",
            "project_id": "prj_e2e_test",
            "build_errors": None,
        }
        mock_deployer.upsert_environment_variable = MagicMock()
        patches["vercel_cls"] = patch(
            "app.services.v1.streaming_operations.VercelDeployer",
            return_value=mock_deployer,
        )
        patches["vercel_cls"].start()

        # Settings
        patches["settings"] = patch("app.services.v1.streaming_operations.settings")
        mock_settings = patches["settings"].start()
        mock_settings.vercel_token = "e2e-test-token"
        mock_settings.vercel_team_id = "team_e2e"

        # Session service (checkpoint updates)
        patches["session"] = patch("app.services.v1.streaming_operations.SessionService")
        mock_session = patches["session"].start()
        mock_session.update_checkpoint = AsyncMock()

        yield {
            "git": mock_git,
            "vercel": mock_deployer,
            "settings": mock_settings,
            "session": mock_session,
        }

        for p in patches.values():
            p.stop()

    @pytest.mark.asyncio
    async def test_full_pipeline_file_save_to_vercel(self, temp_base_dir: Path, mock_all_services):
        """
        Full E2E pipeline: files → disk → git → GitHub → Vercel.
        
        Validates that data flows correctly between each stage:
        1. Agent output (files_dict) → file_save_operation → project_path, saved_files
        2. project_path, saved_files → git_commit_operation → commit_hash
        3. project_uid, project_path → github_deployment_operation → repo_url
        4. project_uid, project_path → vercel_deployment_operation → deployment_url
        """
        from app.services.v1.streaming_operations import StreamingOperations

        with patch("app.services.v1.streaming_operations.STATIC_FILES_PATH", str(temp_base_dir)):
            # STEP 1: Save files to disk
            project_path, saved_files = await StreamingOperations.file_save_operation(
                files_dict=MOCK_GENERATED_FILES,
                project_uid=TEST_PROJECT_UID,
            )
            assert project_path.exists()
            assert len(saved_files) == len(MOCK_GENERATED_FILES)

            # STEP 2: Git commit
            commit_result = await StreamingOperations.git_commit_operation(
                project_uid=TEST_PROJECT_UID,
                project_path=project_path,
                saved_files=saved_files,
            )
            assert commit_result["success"] is True
            assert commit_result["commit_hash"] == "e2e1234abcdef"

            # STEP 3: GitHub push
            github_result = await StreamingOperations.github_deployment_operation(
                project_uid=TEST_PROJECT_UID,
                project_path=project_path,
                saved_files=saved_files,
            )
            assert github_result["success"] is True
            assert "github.com" in github_result["repo_url"]

            # STEP 4: Vercel deployment
            vercel_result = await StreamingOperations.vercel_deployment_operation(
                project_uid=TEST_PROJECT_UID,
                project_path=project_path,
            )
            assert vercel_result["status"] == "READY"
            assert "vercel.app" in vercel_result["final_url"]

    @pytest.mark.asyncio
    async def test_pipeline_stops_on_git_failure(self, temp_base_dir: Path, mock_all_services):
        """If git commit fails, downstream operations should not run."""
        from app.services.v1.streaming_operations import StreamingOperations

        # Make git init fail
        mock_all_services["git"].init_project_repo_async.return_value = {
            "success": False,
            "error": "Disk full",
        }

        with patch("app.services.v1.streaming_operations.STATIC_FILES_PATH", str(temp_base_dir)):
            # Step 1: File save should still work
            project_path, saved_files = await StreamingOperations.file_save_operation(
                files_dict=MOCK_GENERATED_FILES,
                project_uid=TEST_PROJECT_UID,
            )
            assert project_path.exists()

            # Step 2: Git commit should fail
            with pytest.raises(RuntimeError, match="Git init failed"):
                await StreamingOperations.git_commit_operation(
                    project_uid=TEST_PROJECT_UID,
                    project_path=project_path,
                    saved_files=saved_files,
                )

            # GitHub and Vercel should NOT have been called
            mock_all_services["git"].create_github_repo_and_push_async.assert_not_awaited()
            mock_all_services["vercel"].deploy.assert_not_called()

    @pytest.mark.asyncio
    async def test_pipeline_stops_on_github_failure(self, temp_base_dir: Path, mock_all_services):
        """If GitHub push fails, Vercel deployment should not run."""
        from app.services.v1.streaming_operations import StreamingOperations

        # Make GitHub push fail
        mock_all_services["git"].create_github_repo_and_push_async.return_value = {
            "success": False,
            "error": "Authentication failed",
        }

        with patch("app.services.v1.streaming_operations.STATIC_FILES_PATH", str(temp_base_dir)):
            project_path, saved_files = await StreamingOperations.file_save_operation(
                files_dict=MOCK_GENERATED_FILES,
                project_uid=TEST_PROJECT_UID,
            )

            # Git commit succeeds
            commit_result = await StreamingOperations.git_commit_operation(
                project_uid=TEST_PROJECT_UID,
                project_path=project_path,
                saved_files=saved_files,
            )
            assert commit_result["success"] is True

            # GitHub push fails
            with pytest.raises(RuntimeError, match="GitHub deployment failed"):
                await StreamingOperations.github_deployment_operation(
                    project_uid=TEST_PROJECT_UID,
                    project_path=project_path,
                    saved_files=saved_files,
                )

            # Vercel should NOT have been called
            mock_all_services["vercel"].deploy.assert_not_called()

    @pytest.mark.asyncio
    async def test_pipeline_vercel_failure_doesnt_affect_github(self, temp_base_dir: Path, mock_all_services):
        """Vercel failure after successful GitHub push preserves the repo."""
        from app.services.v1.streaming_operations import StreamingOperations

        # Make Vercel fail
        mock_all_services["vercel"].deploy.return_value = {
            "status": "ERROR",
            "final_url": None,
            "build_errors": "Build timed out after 300s",
        }

        with patch("app.services.v1.streaming_operations.STATIC_FILES_PATH", str(temp_base_dir)):
            project_path, saved_files = await StreamingOperations.file_save_operation(
                files_dict=MOCK_GENERATED_FILES,
                project_uid=TEST_PROJECT_UID,
            )

            commit_result = await StreamingOperations.git_commit_operation(
                project_uid=TEST_PROJECT_UID,
                project_path=project_path,
                saved_files=saved_files,
            )
            assert commit_result["success"] is True

            github_result = await StreamingOperations.github_deployment_operation(
                project_uid=TEST_PROJECT_UID,
                project_path=project_path,
                saved_files=saved_files,
            )
            assert github_result["success"] is True

            # Vercel fails — but GitHub repo still exists
            with pytest.raises(RuntimeError, match="Vercel deployment failed"):
                await StreamingOperations.vercel_deployment_operation(
                    project_uid=TEST_PROJECT_UID,
                    project_path=project_path,
                )

            # GitHub push was still called successfully
            mock_all_services["git"].create_github_repo_and_push_async.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_pipeline_data_consistency(self, temp_base_dir: Path, mock_all_services):
        """Data passed between pipeline stages is consistent and correct."""
        from app.services.v1.streaming_operations import StreamingOperations

        with patch("app.services.v1.streaming_operations.STATIC_FILES_PATH", str(temp_base_dir)):
            # Save files
            project_path, saved_files = await StreamingOperations.file_save_operation(
                files_dict=MOCK_GENERATED_FILES,
                project_uid=TEST_PROJECT_UID,
            )

            # Verify: project_path should be under temp_base_dir/project_uid
            expected_path = temp_base_dir / TEST_PROJECT_UID
            assert project_path == expected_path

            # Verify: saved_files should match the input files_dict keys
            assert set(saved_files) == set(MOCK_GENERATED_FILES.keys())

            # Verify: git_commit gets the correct path + files
            await StreamingOperations.git_commit_operation(
                project_uid=TEST_PROJECT_UID,
                project_path=project_path,
                saved_files=saved_files,
            )
            mock_all_services["git"].init_project_repo_async.assert_awaited_with(
                TEST_PROJECT_UID, project_path
            )
            mock_all_services["git"].commit_and_push_async.assert_awaited_once()

            # Verify: github push gets correct description
            await StreamingOperations.github_deployment_operation(
                project_uid=TEST_PROJECT_UID,
                project_path=project_path,
                saved_files=saved_files,
            )
            mock_all_services["git"].create_github_repo_and_push_async.assert_awaited()

    @pytest.mark.asyncio
    async def test_pipeline_with_env_vars(self, temp_base_dir: Path, mock_all_services):
        """Full pipeline with environment variables set before Vercel deployment."""
        from app.services.v1.streaming_operations import StreamingOperations

        with patch("app.services.v1.streaming_operations.STATIC_FILES_PATH", str(temp_base_dir)):
            project_path, saved_files = await StreamingOperations.file_save_operation(
                files_dict=MOCK_GENERATED_FILES,
                project_uid=TEST_PROJECT_UID,
            )

            await StreamingOperations.git_commit_operation(
                project_uid=TEST_PROJECT_UID,
                project_path=project_path,
                saved_files=saved_files,
            )

            await StreamingOperations.github_deployment_operation(
                project_uid=TEST_PROJECT_UID,
                project_path=project_path,
                saved_files=saved_files,
            )

            env_vars = {
                "NEXT_PUBLIC_API_URL": "https://api.greenleaf.shop",
                "NEXT_PUBLIC_SITE_URL": "https://greenleaf.shop",
            }

            result = await StreamingOperations.vercel_deployment_operation(
                project_uid=TEST_PROJECT_UID,
                project_path=project_path,
                env_vars=env_vars,
            )

            assert result["status"] == "READY"
            # Env vars should have been set
            assert mock_all_services["vercel"].upsert_environment_variable.call_count == 2

    @pytest.mark.asyncio
    async def test_full_pipeline_produces_expected_outputs(self, temp_base_dir: Path, mock_all_services):
        """
        Verify the full pipeline produces every expected output artifact:
        - Files on disk
        - Manifest (project.json)
        - Git commit hash
        - GitHub repo URL
        - Vercel deployment URL
        """
        from app.services.v1.streaming_operations import StreamingOperations

        with patch("app.services.v1.streaming_operations.STATIC_FILES_PATH", str(temp_base_dir)):
            # Execute full pipeline
            project_path, saved_files = await StreamingOperations.file_save_operation(
                files_dict=MOCK_GENERATED_FILES,
                project_uid=TEST_PROJECT_UID,
            )

            commit_result = await StreamingOperations.git_commit_operation(
                project_uid=TEST_PROJECT_UID,
                project_path=project_path,
                saved_files=saved_files,
            )

            github_result = await StreamingOperations.github_deployment_operation(
                project_uid=TEST_PROJECT_UID,
                project_path=project_path,
                saved_files=saved_files,
            )

            vercel_result = await StreamingOperations.vercel_deployment_operation(
                project_uid=TEST_PROJECT_UID,
                project_path=project_path,
            )

            # ── Verify all outputs ────────────────────────────────────
            # Files on disk
            for f in MOCK_GENERATED_FILES:
                assert (project_path / f).exists(), f"File missing on disk: {f}"

            # Manifest
            manifest = json.loads((project_path / "project.json").read_text())
            assert manifest["project_uid"] == TEST_PROJECT_UID
            assert manifest["file_count"] == len(MOCK_GENERATED_FILES)

            # Git
            assert commit_result["commit_hash"] == "e2e1234abcdef"

            # GitHub
            assert github_result["repo_url"].endswith(f"{GITHUB_REPO_PREFIX}{TEST_PROJECT_UID}")

            # Vercel
            assert vercel_result["status"] == "READY"
            assert vercel_result["final_url"] == f"https://{GITHUB_REPO_PREFIX}{TEST_PROJECT_UID}.vercel.app"
            assert vercel_result["deployment_id"] == "dpl_e2e_test"


# =========================================================================
# LAYER 7: VercelDeployer Unit Tests (direct deployer API)
# =========================================================================

class TestVercelDeployerDirect:
    """Test VercelDeployer class methods directly."""

    @pytest.fixture
    def deployer(self):
        """Create a VercelDeployer instance with test credentials."""
        with patch("deployment.vcl.robust_vercel_deployer.requests") as mock_requests:
            from deployment.vcl.robust_vercel_deployer import VercelDeployer
            deployer = VercelDeployer(token="test-token-xxx", team_id="team_test_direct")
            yield deployer, mock_requests

    def test_deployer_initialization(self, deployer):
        """VercelDeployer initializes with correct credentials."""
        deployer_instance, _ = deployer
        assert deployer_instance.token == "test-token-xxx"
        assert deployer_instance.team_id == "team_test_direct"

    def test_deploy_method_signature(self):
        """VercelDeployer.deploy() accepts all expected parameters."""
        from deployment.vcl.robust_vercel_deployer import VercelDeployer
        import inspect

        sig = inspect.signature(VercelDeployer.deploy)
        params = list(sig.parameters.keys())

        expected_params = ["self", "project_name", "repo_path", "target", "framework", "root_directory", "wait_for_completion"]
        for p in expected_params:
            assert p in params, f"Missing parameter: {p}"


# =========================================================================
# LAYER 8: Edge Case Tests
# =========================================================================

class TestEdgeCases:
    """Test edge cases and error scenarios across the pipeline."""

    @pytest.mark.asyncio
    async def test_large_file_count(self, tmp_path: Path):
        """Pipeline handles projects with many files (100+)."""
        with patch("app.services.v1.streaming_operations.STATIC_FILES_PATH", str(tmp_path)):
            from app.services.v1.streaming_operations import StreamingOperations

            # Generate 150 mock files
            large_files_dict = {}
            for i in range(150):
                path = f"client/src/components/Component{i}.tsx"
                content = f"export function Component{i}() {{ return <div>Component {i}</div>; }}\n"
                large_files_dict[path] = content

            project_path, saved_files = await StreamingOperations.file_save_operation(
                files_dict=large_files_dict,
                project_uid="test-large-project",
            )

            assert len(saved_files) == 150
            assert project_path.exists()

    @pytest.mark.asyncio
    async def test_files_with_deep_nesting(self, tmp_path: Path):
        """Pipeline handles deeply nested directory structure."""
        with patch("app.services.v1.streaming_operations.STATIC_FILES_PATH", str(tmp_path)):
            from app.services.v1.streaming_operations import StreamingOperations

            deep_files = {
                "client/src/features/shop/components/cards/product/ProductCard.tsx": "export default function ProductCard() { return <div/>; }\n",
                "client/src/features/shop/hooks/useProducts.ts": "export function useProducts() { return []; }\n",
                "client/src/features/auth/context/AuthProvider.tsx": "export function AuthProvider({ children }: any) { return children; }\n",
            }

            project_path, saved_files = await StreamingOperations.file_save_operation(
                files_dict=deep_files,
                project_uid="test-deep-nesting",
            )

            assert len(saved_files) == 3
            for f in deep_files:
                assert (project_path / f).exists()

    @pytest.mark.asyncio
    async def test_files_with_special_characters_in_content(self, tmp_path: Path):
        """Files with unicode, backticks, template literals are saved correctly."""
        with patch("app.services.v1.streaming_operations.STATIC_FILES_PATH", str(tmp_path)):
            from app.services.v1.streaming_operations import StreamingOperations

            special_files = {
                "client/src/i18n.ts": (
                    "const messages = {\n"
                    "  greeting: '¡Hola! 你好 🌿',\n"
                    "  template: `Hello ${name}, welcome to ${shop}!`,\n"
                    "};\n"
                    "export default messages;\n"
                ),
            }

            project_path, saved_files = await StreamingOperations.file_save_operation(
                files_dict=special_files,
                project_uid="test-special-chars",
            )

            content = (project_path / "client/src/i18n.ts").read_text(encoding="utf-8")
            assert "¡Hola! 你好 🌿" in content
            assert "template: `Hello" in content

    @pytest.mark.asyncio
    async def test_concurrent_projects(self, tmp_path: Path):
        """Multiple projects can be saved concurrently without conflicts."""
        with patch("app.services.v1.streaming_operations.STATIC_FILES_PATH", str(tmp_path)):
            from app.services.v1.streaming_operations import StreamingOperations

            project_uids = [f"concurrent-project-{i}" for i in range(5)]

            tasks = [
                StreamingOperations.file_save_operation(
                    files_dict={"client/index.tsx": f"// Project {uid}\n"},
                    project_uid=uid,
                )
                for uid in project_uids
            ]

            results = await asyncio.gather(*tasks)

            for (project_path, saved_files), uid in zip(results, project_uids):
                assert project_path.exists()
                content = (project_path / "client/index.tsx").read_text()
                assert f"Project {uid}" in content


# =========================================================================
# MOCK LLM (Anthropic client that generates portfolio website code)
# =========================================================================

class _Usage:
    def __init__(self):
        self.input_tokens = 800
        self.output_tokens = 300


class _TextBlock:
    def __init__(self, text: str):
        self.type = "text"
        self.text = text


class _ToolUseBlock:
    def __init__(self, tool_id: str, name: str, tool_input: dict):
        self.type = "tool_use"
        self.id = tool_id
        self.name = name
        self.input = tool_input


class _Response:
    def __init__(self, content, stop_reason):
        self.content = content
        self.stop_reason = stop_reason
        self.usage = _Usage()


class MockAnthropicClientPortfolio:
    """
    Mock Anthropic client that generates a photographer portfolio site
    via tool_use responses sent through the ReAct loop.

    Sequence:
      call 1 → create_file (package.json)
      call 2 → run_terminal (pnpm install)
      call 3 → create_file (src/app/layout.tsx)
      call 4 → create_file (src/app/page.tsx)
      call 5 → create_file (src/app/gallery/page.tsx)
      call 6 → create_file (src/app/about/page.tsx)
      call 7 → create_file (src/app/contact/page.tsx)
      call 8 → create_file (src/app/globals.css)
      call 9 → create_file (src/components/Navbar.tsx)
      call 10 → create_file (src/components/Footer.tsx)
      call 11 → create_file (src/components/GalleryGrid.tsx)
      call 12 → create_file (tailwind.config.ts)
      call 13 → create_file (next.config.js)
      call 14 → create_file (tsconfig.json)
      call 15 → run_terminal (pnpm build)
      call 16 → end_turn (done)
    """

    def __init__(self):
        self._call_count = 0

    class _Messages:
        def __init__(self, parent):
            self._parent = parent

        def create(self, **kwargs):
            return self._parent._make_response()

    @property
    def messages(self):
        return self._Messages(self)

    def _make_response(self):
        self._call_count += 1
        n = self._call_count

        if n == 1:
            return _Response(
                content=[
                    _TextBlock("Creating package.json with Next.js 14 + Tailwind CSS."),
                    _ToolUseBlock("tool_1", "create_file", {
                        "path": "package.json",
                        "content": json.dumps({
                            "name": "lens-and-light",
                            "version": "0.1.0",
                            "scripts": {"dev": "next dev", "build": "next build", "start": "next start"},
                            "dependencies": {"next": "14.2.3", "react": "18.2.0", "react-dom": "18.2.0"},
                            "devDependencies": {"typescript": "5.4.5", "tailwindcss": "3.4.3", "@types/react": "18.2.79", "@types/node": "20.12.7"},
                        }, indent=2),
                    }),
                ],
                stop_reason="tool_use",
            )

        elif n == 2:
            return _Response(
                content=[
                    _TextBlock("Installing dependencies."),
                    _ToolUseBlock("tool_2", "run_terminal", {"command": "pnpm install"}),
                ],
                stop_reason="tool_use",
            )

        elif n == 3:
            return _Response(
                content=[
                    _TextBlock("Creating the root layout with dark theme."),
                    _ToolUseBlock("tool_3", "create_file", {
                        "path": "src/app/layout.tsx",
                        "content": (
                            "import './globals.css';\n"
                            "export const metadata = { title: 'Lens & Light', description: 'Landscape & portrait photography portfolio' };\n"
                            "export default function RootLayout({ children }: { children: React.ReactNode }) {\n"
                            "  return <html lang='en' className='dark'><body className='bg-black text-white'>{children}</body></html>;\n"
                            "}\n"
                        ),
                    }),
                ],
                stop_reason="tool_use",
            )

        elif n == 4:
            return _Response(
                content=[
                    _TextBlock("Creating the homepage with hero section."),
                    _ToolUseBlock("tool_4", "create_file", {
                        "path": "src/app/page.tsx",
                        "content": (
                            "export const metadata = { title: 'Lens & Light — Photography Portfolio' };\n"
                            "export default function Home() {\n"
                            "  return (\n"
                            "    <main className='min-h-screen'>\n"
                            "      <section className='h-screen flex items-center justify-center'>\n"
                            "        <div className='text-center'>\n"
                            "          <h1 className='text-6xl font-serif'>Capturing moments that last forever.</h1>\n"
                            "          <p className='mt-4 text-xl text-gray-400'>Landscape & portrait photography by Lens & Light.</p>\n"
                            "          <a href='/gallery' className='mt-8 inline-block px-8 py-3 bg-accent text-white rounded'>View Gallery</a>\n"
                            "        </div>\n"
                            "      </section>\n"
                            "    </main>\n"
                            "  );\n"
                            "}\n"
                        ),
                    }),
                ],
                stop_reason="tool_use",
            )

        elif n == 5:
            return _Response(
                content=[
                    _TextBlock("Creating gallery page."),
                    _ToolUseBlock("tool_5", "create_file", {
                        "path": "src/app/gallery/page.tsx",
                        "content": (
                            "export const metadata = { title: 'Gallery — Lens & Light' };\n"
                            "import { GalleryGrid } from '@/components/GalleryGrid';\n"
                            "const images = [\n"
                            "  { src: '/images/landscape-1.jpg', alt: 'Mountain landscape' },\n"
                            "  { src: '/images/portrait-1.jpg', alt: 'Portrait session' },\n"
                            "  { src: '/images/landscape-2.jpg', alt: 'Ocean sunset' },\n"
                            "];\n"
                            "export default function Gallery() {\n"
                            "  return <main className='p-8'><h1 className='text-4xl font-serif mb-8'>Gallery</h1><GalleryGrid images={images} /></main>;\n"
                            "}\n"
                        ),
                    }),
                ],
                stop_reason="tool_use",
            )

        elif n == 6:
            return _Response(
                content=[
                    _TextBlock("Creating about page."),
                    _ToolUseBlock("tool_6", "create_file", {
                        "path": "src/app/about/page.tsx",
                        "content": (
                            "export const metadata = { title: 'About — Lens & Light' };\n"
                            "export default function About() {\n"
                            "  return (\n"
                            "    <main className='max-w-3xl mx-auto p-8'>\n"
                            "      <h1 className='text-4xl font-serif mb-6'>About the Photographer</h1>\n"
                            "      <p className='text-gray-300 leading-relaxed'>Freelance photographer specializing in landscape and portrait photography.</p>\n"
                            "    </main>\n"
                            "  );\n"
                            "}\n"
                        ),
                    }),
                ],
                stop_reason="tool_use",
            )

        elif n == 7:
            return _Response(
                content=[
                    _TextBlock("Creating contact page with form."),
                    _ToolUseBlock("tool_7", "create_file", {
                        "path": "src/app/contact/page.tsx",
                        "content": (
                            "export const metadata = { title: 'Contact — Lens & Light' };\n"
                            "export default function Contact() {\n"
                            "  return (\n"
                            "    <main className='max-w-xl mx-auto p-8'>\n"
                            "      <h1 className='text-4xl font-serif mb-6'>Get in Touch</h1>\n"
                            "      <form className='space-y-4'>\n"
                            "        <input type='text' placeholder='Name' className='w-full p-3 bg-gray-900 border border-gray-700 rounded' />\n"
                            "        <input type='email' placeholder='Email' className='w-full p-3 bg-gray-900 border border-gray-700 rounded' />\n"
                            "        <textarea placeholder='Message' rows={4} className='w-full p-3 bg-gray-900 border border-gray-700 rounded'></textarea>\n"
                            "        <button type='submit' className='px-6 py-3 bg-accent text-white rounded'>Send Message</button>\n"
                            "      </form>\n"
                            "    </main>\n"
                            "  );\n"
                            "}\n"
                        ),
                    }),
                ],
                stop_reason="tool_use",
            )

        elif n == 8:
            return _Response(
                content=[
                    _TextBlock("Creating global styles."),
                    _ToolUseBlock("tool_8", "create_file", {
                        "path": "src/app/globals.css",
                        "content": (
                            "@tailwind base;\n@tailwind components;\n@tailwind utilities;\n\n"
                            ":root { --color-primary: #1A1A2E; --color-accent: #E94560; }\n"
                            "body { background: #0F0F0F; color: #EAEAEA; font-family: 'Inter', sans-serif; }\n"
                        ),
                    }),
                ],
                stop_reason="tool_use",
            )

        elif n == 9:
            return _Response(
                content=[
                    _TextBlock("Creating Navbar component."),
                    _ToolUseBlock("tool_9", "create_file", {
                        "path": "src/components/Navbar.tsx",
                        "content": (
                            "export function Navbar() {\n"
                            "  return (\n"
                            "    <nav className='flex items-center justify-between p-6'>\n"
                            "      <a href='/' className='text-xl font-serif'>Lens & Light</a>\n"
                            "      <div className='flex gap-6'>\n"
                            "        <a href='/gallery'>Gallery</a>\n"
                            "        <a href='/about'>About</a>\n"
                            "        <a href='/contact'>Contact</a>\n"
                            "      </div>\n"
                            "    </nav>\n"
                            "  );\n"
                            "}\n"
                        ),
                    }),
                ],
                stop_reason="tool_use",
            )

        elif n == 10:
            return _Response(
                content=[
                    _TextBlock("Creating Footer component."),
                    _ToolUseBlock("tool_10", "create_file", {
                        "path": "src/components/Footer.tsx",
                        "content": (
                            "export function Footer() {\n"
                            "  return (\n"
                            "    <footer className='border-t border-gray-800 p-8 text-center text-gray-500'>\n"
                            "      <p>Every frame tells a story.</p>\n"
                            "      <p className='mt-2'>© 2026 Lens & Light. All rights reserved.</p>\n"
                            "    </footer>\n"
                            "  );\n"
                            "}\n"
                        ),
                    }),
                ],
                stop_reason="tool_use",
            )

        elif n == 11:
            return _Response(
                content=[
                    _TextBlock("Creating GalleryGrid component."),
                    _ToolUseBlock("tool_11", "create_file", {
                        "path": "src/components/GalleryGrid.tsx",
                        "content": (
                            "interface GalleryGridProps { images: { src: string; alt: string }[] }\n"
                            "export function GalleryGrid({ images }: GalleryGridProps) {\n"
                            "  return (\n"
                            "    <div className='columns-2 md:columns-3 gap-4'>\n"
                            "      {images.map((img, i) => (\n"
                            "        <img key={i} src={img.src} alt={img.alt} className='mb-4 rounded hover:opacity-80 transition-opacity' />\n"
                            "      ))}\n"
                            "    </div>\n"
                            "  );\n"
                            "}\n"
                        ),
                    }),
                ],
                stop_reason="tool_use",
            )

        elif n == 12:
            return _Response(
                content=[
                    _TextBlock("Creating tailwind config."),
                    _ToolUseBlock("tool_12", "create_file", {
                        "path": "tailwind.config.ts",
                        "content": (
                            "import type { Config } from 'tailwindcss';\n"
                            "const config: Config = {\n"
                            "  content: ['./src/**/*.{js,ts,jsx,tsx}'],\n"
                            "  theme: { extend: { colors: { primary: '#1A1A2E', accent: '#E94560' }, fontFamily: { serif: ['Playfair Display', 'serif'] } } },\n"
                            "  plugins: [],\n"
                            "};\n"
                            "export default config;\n"
                        ),
                    }),
                ],
                stop_reason="tool_use",
            )

        elif n == 13:
            return _Response(
                content=[
                    _TextBlock("Creating next.config.js."),
                    _ToolUseBlock("tool_13", "create_file", {
                        "path": "next.config.js",
                        "content": "/** @type {import('next').NextConfig} */\nmodule.exports = { reactStrictMode: true, images: { domains: [] } };\n",
                    }),
                ],
                stop_reason="tool_use",
            )

        elif n == 14:
            return _Response(
                content=[
                    _TextBlock("Creating tsconfig.json."),
                    _ToolUseBlock("tool_14", "create_file", {
                        "path": "tsconfig.json",
                        "content": json.dumps({
                            "compilerOptions": {
                                "target": "ES2017", "lib": ["dom", "dom.iterable", "esnext"],
                                "jsx": "preserve", "module": "esnext", "moduleResolution": "bundler",
                                "strict": True, "paths": {"@/*": ["./src/*"]},
                            },
                        }, indent=2),
                    }),
                ],
                stop_reason="tool_use",
            )

        elif n == 15:
            return _Response(
                content=[
                    _TextBlock("Running the build to verify everything compiles."),
                    _ToolUseBlock("tool_15", "run_terminal", {"command": "pnpm build"}),
                ],
                stop_reason="tool_use",
            )

        else:
            return _Response(
                content=[
                    _TextBlock(
                        "Build passed ✓ The Lens & Light portfolio is complete:\n"
                        "- 4 pages: Home, Gallery, About, Contact\n"
                        "- 3 components: Navbar, Footer, GalleryGrid\n"
                        "- Dark theme with tailwind + custom palette\n"
                        "- Contact form with styled inputs\n"
                        "- Responsive masonry gallery grid"
                    ),
                ],
                stop_reason="end_turn",
            )


class MockModelManagerWithPortfolioClient:
    """ModelManager that exposes the portfolio mock Anthropic client."""

    def __init__(self):
        self._call_count = 0
        self.anthropic_client = MockAnthropicClientPortfolio()

    async def generate_with_fallback(self, prompt: str, **kwargs) -> tuple:
        self._call_count += 1
        return (
            f"[MockLLM call #{self._call_count}]",
            "claude-mock",
            {"input_tokens": 500, "output_tokens": 200},
        )


class MockSSEEmitter:
    """Fake SSEEmitter that collects events for assertion."""

    def __init__(self):
        self.events: List[Any] = []

    async def emit(self, event) -> None:
        self.events.append(event)


# =========================================================================
# LAYER 9: LLM Code Generation → File Save → Deployment Pipeline
# =========================================================================

class TestLLMToDeploymentPipeline:
    """
    Full integration: LLM generates code via ReAct → files extracted from
    sandbox → saved to disk → git commit → GitHub push → Vercel deploy.
    
    This test actually runs the FrontendAgent with a mock LLM that returns
    tool_use calls to create all portfolio website files. After the agent
    finishes, the generated files are extracted from the mock sandbox and
    piped through the real deployment operations (with mocked externals).
    """

    @pytest.fixture
    def temp_base_dir(self, tmp_path: Path) -> Path:
        return tmp_path / "static_files"

    @pytest.fixture
    def mock_external_services(self):
        """Patch all external services: Redis, Git, GitHub, Vercel, SessionService."""
        patches = {}

        # Redis client (avoid real Redis connection)
        patches["redis_init"] = patch(
            "app.orchestrator.agents.frontend_agent.frontend_agent._redis_singleton",
            create=True,
        )

        # Git service
        patches["git"] = patch("app.services.v1.streaming_operations.git_service")
        mock_git = patches["git"].start()
        mock_git.init_project_repo_async = AsyncMock(return_value={"success": True})
        mock_git.commit_and_push_async = AsyncMock(return_value={
            "success": True,
            "commit_hash": "llm2deploy_abc123",
        })
        mock_git.create_github_repo_and_push_async = AsyncMock(return_value={
            "success": True,
            "repo_url": f"https://github.com/vibebuilder/{GITHUB_REPO_PREFIX}{TEST_PROJECT_UID}",
            "repo_name": f"{GITHUB_REPO_PREFIX}{TEST_PROJECT_UID}",
            "clone_url": f"https://github.com/vibebuilder/{GITHUB_REPO_PREFIX}{TEST_PROJECT_UID}.git",
        })

        # Vercel deployer
        mock_deployer = MagicMock()
        mock_deployer.deploy.return_value = {
            "status": "READY",
            "final_url": f"https://{GITHUB_REPO_PREFIX}{TEST_PROJECT_UID}.vercel.app",
            "deployment_id": "dpl_llm_e2e",
            "project_id": "prj_llm_e2e",
            "build_errors": None,
        }
        mock_deployer.upsert_environment_variable = MagicMock()
        patches["vercel_cls"] = patch(
            "app.services.v1.streaming_operations.VercelDeployer",
            return_value=mock_deployer,
        )
        patches["vercel_cls"].start()

        # Settings
        patches["settings"] = patch("app.services.v1.streaming_operations.settings")
        mock_settings = patches["settings"].start()
        mock_settings.vercel_token = "llm-e2e-token"
        mock_settings.vercel_team_id = "team_llm_e2e"

        # SessionService (checkpoint updates)
        patches["session"] = patch("app.services.v1.streaming_operations.SessionService")
        mock_session = patches["session"].start()
        mock_session.update_checkpoint = AsyncMock()

        yield {
            "git": mock_git,
            "vercel": mock_deployer,
            "settings": mock_settings,
            "session": mock_session,
        }

        for key, p in patches.items():
            if key != "redis_init":  # redis_init may not have started
                p.stop()

    @pytest.mark.asyncio
    async def test_llm_generates_code_and_deploys(self, temp_base_dir: Path, mock_external_services):
        """
        FULL E2E: Mock LLM generates portfolio code → extract from sandbox →
        save to disk → git commit → GitHub push → Vercel deploy.
        
        Validates the entire pipeline from code generation to live deployment URL.
        """
        from app.orchestrator.agents.base_agent import AgentContext
        from app.orchestrator.agents.frontend_agent.frontend_agent import FrontendAgent

        # ── 1. Run Frontend Agent with mock LLM ─────────────────────
        mock_emitter = MockSSEEmitter()
        mock_model_manager = MockModelManagerWithPortfolioClient()

        context = AgentContext({
            "session_id": TEST_SESSION_ID,
            "project_uid": TEST_PROJECT_UID,
            "user_id": 1,
            "prompt": "Build a dark-themed photographer portfolio with gallery, about, and contact pages",
            "emitter": mock_emitter,
            "model_manager": mock_model_manager,
            "agent_outputs": {
                "design_agent": {"blueprint": DUMMY_BLUEPRINT},
                "seo_agent": {"seo_data": DUMMY_SEO_DATA},
                "content_agent": {"content": DUMMY_CONTENT_DATA},
                "intent_agent": DUMMY_INTENT_DATA,
            },
            "metadata": {},
        })

        agent = FrontendAgent()

        # Redis is imported inside a try/except in _build_frontend_node,
        # so it gracefully falls back to None when unavailable.
        # We patch redis_client to prevent real connection attempts.
        with patch("app.core.redis_client.redis_client") as mock_redis:
            mock_redis.initialize = AsyncMock()
            result = await agent.execute(context)

        # ── 2. Verify agent produced files ───────────────────────────
        assert result["status"] == "success", f"Agent failed: {result.get('error')}"
        assert result["build_success"] is True
        files_from_agent = result["files_created"]
        assert len(files_from_agent) > 0, "Agent produced no files"

        # Verify critical files were created by the LLM
        file_names = [f.split("/")[-1] for f in files_from_agent]
        assert "package.json" in file_names, "LLM didn't create package.json"
        assert "layout.tsx" in file_names, "LLM didn't create layout.tsx"
        assert "page.tsx" in file_names, "LLM didn't create homepage"
        assert "GalleryGrid.tsx" in file_names, "LLM didn't create GalleryGrid"
        assert "Navbar.tsx" in file_names, "LLM didn't create Navbar"

        logger.info(f"Agent created {len(files_from_agent)} files: {files_from_agent}")

        # ── 3. Extract files from mock sandbox → build files_dict ────
        # The sandbox stores files in MockFilesystem._files
        # In real flow, the streaming_service extracts files after agent completes.
        # Here we read them from the mock sandbox's in-memory filesystem
        # and prefix with "client/" (as the real pipeline does).
        from app.orchestrator.agents.frontend_agent.sandbox import MockFilesystem

        # Access the sandbox filesystem that was used during execution
        # The MockSandbox stores files in MockFilesystem._files dict
        # We reconstruct files_dict from the agent's files_created list
        # using the mock generated file content
        files_dict = {}
        for filepath in files_from_agent:
            # The mock sandbox stored these files; reconstruct with client/ prefix
            client_path = f"client/{filepath}" if not filepath.startswith("client/") else filepath
            # Use the content from MOCK_GENERATED_FILES if available,
            # otherwise use a placeholder (the mock sandbox auto-generated content)
            matching_key = next(
                (k for k in MOCK_GENERATED_FILES if k.endswith(filepath) or k == client_path),
                None,
            )
            if matching_key:
                files_dict[client_path] = MOCK_GENERATED_FILES[matching_key]
            else:
                files_dict[client_path] = f"// Generated by LLM: {filepath}\n"

        assert len(files_dict) > 0, "No files extracted for deployment"
        logger.info(f"Extracted {len(files_dict)} files for deployment pipeline")

        # ── 4. Save files to disk ────────────────────────────────────
        with patch("app.services.v1.streaming_operations.STATIC_FILES_PATH", str(temp_base_dir)):
            from app.services.v1.streaming_operations import StreamingOperations

            project_path, saved_files = await StreamingOperations.file_save_operation(
                files_dict=files_dict,
                project_uid=TEST_PROJECT_UID,
            )

            assert project_path.exists(), "Project directory not created"
            assert len(saved_files) == len(files_dict), "Not all files saved"

            # Verify files exist on disk
            for f in saved_files:
                assert (project_path / f).exists(), f"File missing on disk: {f}"

            logger.info(f"Saved {len(saved_files)} files to {project_path}")

            # ── 5. Git commit ────────────────────────────────────────
            commit_result = await StreamingOperations.git_commit_operation(
                project_uid=TEST_PROJECT_UID,
                project_path=project_path,
                saved_files=saved_files,
            )
            assert commit_result["success"] is True
            assert commit_result["commit_hash"] == "llm2deploy_abc123"
            logger.info(f"Git commit: {commit_result['commit_hash']}")

            # ── 6. GitHub push ───────────────────────────────────────
            github_result = await StreamingOperations.github_deployment_operation(
                project_uid=TEST_PROJECT_UID,
                project_path=project_path,
                saved_files=saved_files,
            )
            assert github_result["success"] is True
            assert "github.com" in github_result["repo_url"]
            logger.info(f"GitHub repo: {github_result['repo_url']}")

            # ── 7. Vercel deployment ─────────────────────────────────
            vercel_result = await StreamingOperations.vercel_deployment_operation(
                project_uid=TEST_PROJECT_UID,
                project_path=project_path,
            )
            assert vercel_result["status"] == "READY"
            assert "vercel.app" in vercel_result["final_url"]
            logger.info(f"Deployed to: {vercel_result['final_url']}")

        # ── 8. Final assertions — full pipeline completed ────────────
        logger.info("=" * 60)
        logger.info("FULL PIPELINE COMPLETE")
        logger.info(f"  Files generated by LLM: {len(files_from_agent)}")
        logger.info(f"  Files saved to disk:    {len(saved_files)}")
        logger.info(f"  Git commit:             {commit_result['commit_hash']}")
        logger.info(f"  GitHub repo:            {github_result['repo_url']}")
        logger.info(f"  Vercel URL:             {vercel_result['final_url']}")
        logger.info("=" * 60)

    @pytest.mark.asyncio
    async def test_llm_generates_correct_file_count(self):
        """
        Verify the mock LLM produces all expected portfolio files
        via tool_use calls through the ReAct loop.
        """
        from app.orchestrator.agents.base_agent import AgentContext
        from app.orchestrator.agents.frontend_agent.frontend_agent import FrontendAgent

        mock_emitter = MockSSEEmitter()
        mock_model_manager = MockModelManagerWithPortfolioClient()

        context = AgentContext({
            "session_id": TEST_SESSION_ID,
            "project_uid": TEST_PROJECT_UID,
            "user_id": 1,
            "prompt": "Build photographer portfolio",
            "emitter": mock_emitter,
            "model_manager": mock_model_manager,
            "agent_outputs": {
                "design_agent": {"blueprint": DUMMY_BLUEPRINT},
                "seo_agent": {"seo_data": DUMMY_SEO_DATA},
                "content_agent": {"content": DUMMY_CONTENT_DATA},
                "intent_agent": DUMMY_INTENT_DATA,
            },
            "metadata": {},
        })

        agent = FrontendAgent()

        with patch("app.core.redis_client.redis_client") as mock_redis:
            mock_redis.initialize = AsyncMock()
            result = await agent.execute(context)

        assert result["status"] == "success"
        files = result["files_created"]

        # The mock LLM creates exactly 13 files (calls 1, 3-14)
        expected_files = [
            "package.json",
            "src/app/layout.tsx",
            "src/app/page.tsx",
            "src/app/gallery/page.tsx",
            "src/app/about/page.tsx",
            "src/app/contact/page.tsx",
            "src/app/globals.css",
            "src/components/Navbar.tsx",
            "src/components/Footer.tsx",
            "src/components/GalleryGrid.tsx",
            "tailwind.config.ts",
            "next.config.js",
            "tsconfig.json",
        ]

        for expected in expected_files:
            assert expected in files, f"Missing expected file: {expected}"

    @pytest.mark.asyncio
    async def test_llm_agent_result_has_deployment_ready_structure(self):
        """
        Verify the agent result dict has everything the deployment pipeline needs.
        """
        from app.orchestrator.agents.base_agent import AgentContext
        from app.orchestrator.agents.frontend_agent.frontend_agent import FrontendAgent

        mock_emitter = MockSSEEmitter()
        mock_model_manager = MockModelManagerWithPortfolioClient()

        context = AgentContext({
            "session_id": TEST_SESSION_ID,
            "project_uid": TEST_PROJECT_UID,
            "user_id": 1,
            "prompt": "Build photographer portfolio",
            "emitter": mock_emitter,
            "model_manager": mock_model_manager,
            "agent_outputs": {
                "design_agent": {"blueprint": DUMMY_BLUEPRINT},
                "seo_agent": {"seo_data": DUMMY_SEO_DATA},
                "content_agent": {"content": DUMMY_CONTENT_DATA},
                "intent_agent": DUMMY_INTENT_DATA,
            },
            "metadata": {},
        })

        agent = FrontendAgent()

        with patch("app.core.redis_client.redis_client") as mock_redis:
            mock_redis.initialize = AsyncMock()
            result = await agent.execute(context)

        # These keys are required for the deployment pipeline
        assert "status" in result
        assert "build_success" in result
        assert "files_created" in result
        assert "iterations_used" in result
        assert "total_tool_calls" in result
        assert "duration_ms" in result
        assert "token_usage" in result

        # Build must pass for deployment to proceed
        assert result["build_success"] is True
        assert result["status"] == "success"

        # Token usage tracked
        assert result["token_usage"]["input_tokens"] > 0
        assert result["token_usage"]["output_tokens"] > 0

        # Tool calls happened (14 files + 2 terminal commands = 16 minimum)
        assert result["total_tool_calls"] >= 14

"""
Configuration management for Vercel Deployer

Handles environment variables, settings, and validation.
"""

import os
from typing import Optional, Dict, Any
from dataclasses import dataclass
import json


@dataclass
class VercelConfig:
    """Configuration class for Vercel deployment settings."""
    
    # API Configuration
    token: str
    team_id: Optional[str] = None
    
    # Project Configuration
    default_framework: str = "nextjs"
    default_root_directory: Optional[str] = "client"
    default_production_branch: str = "main"
    
    # Deployment Configuration
    default_target: str = "production"
    deployment_timeout: int = 600
    poll_interval: int = 10
    
    # Repository Configuration
    default_repo_owner: str = "vibesav"
    default_repo_name: str = "vibe-xwed8d"
    
    @classmethod
    def from_environment(cls) -> 'VercelConfig':
        """Create configuration from environment variables."""
        token = os.getenv("VERCEL_TOKEN")
        if not token:
            raise ValueError(
                "VERCEL_TOKEN environment variable is required. "
                "Get your token from https://vercel.com/account/tokens"
            )
        
        return cls(
            token=token,
            team_id=os.getenv("VERCEL_TEAM_ID"),
            default_framework=os.getenv("VERCEL_FRAMEWORK", "nextjs"),
            default_root_directory=os.getenv("VERCEL_ROOT_DIR", "client"),
            default_production_branch=os.getenv("VERCEL_BRANCH", "main"),
            default_target=os.getenv("VERCEL_TARGET", "production"),
            deployment_timeout=int(os.getenv("VERCEL_TIMEOUT", "600")),
            poll_interval=int(os.getenv("VERCEL_POLL_INTERVAL", "10")),
            default_repo_owner=os.getenv("VERCEL_REPO_OWNER", "vibesav"),
            default_repo_name=os.getenv("VERCEL_REPO_NAME", "vibe-xwed8d")
        )
    
    @classmethod
    def from_file(cls, config_path: str) -> 'VercelConfig':
        """Create configuration from JSON file."""
        with open(config_path, 'r') as f:
            config_data = json.load(f)
        
        # Still require token from environment for security
        token = os.getenv("VERCEL_TOKEN")
        if not token:
            raise ValueError("VERCEL_TOKEN environment variable is required")
        
        config_data['token'] = token
        return cls(**config_data)
    
    def to_dict(self) -> Dict[str, Any]:
        """Convert configuration to dictionary (excluding sensitive data)."""
        config_dict = {
            "team_id": self.team_id,
            "default_framework": self.default_framework,
            "default_root_directory": self.default_root_directory,
            "default_production_branch": self.default_production_branch,
            "default_target": self.default_target,
            "deployment_timeout": self.deployment_timeout,
            "poll_interval": self.poll_interval,
            "default_repo_owner": self.default_repo_owner,
            "default_repo_name": self.default_repo_name
        }
        return {k: v for k, v in config_dict.items() if v is not None}
    
    def save_to_file(self, config_path: str) -> None:
        """Save configuration to JSON file (excluding token)."""
        with open(config_path, 'w') as f:
            json.dump(self.to_dict(), f, indent=2)
    
    def validate(self) -> bool:
        """Validate configuration settings."""
        if not self.token:
            raise ValueError("Token is required")
        
        if self.deployment_timeout < 60:
            raise ValueError("Deployment timeout must be at least 60 seconds")
        
        if self.poll_interval < 5:
            raise ValueError("Poll interval must be at least 5 seconds")
        
        if self.default_target not in ["production", "preview"]:
            raise ValueError("Default target must be 'production' or 'preview'")
        
        return True


def load_config(config_path: Optional[str] = None) -> VercelConfig:
    """
    Load configuration from file or environment.
    
    Args:
        config_path: Optional path to JSON configuration file
        
    Returns:
        VercelConfig instance
    """
    if config_path and os.path.exists(config_path):
        return VercelConfig.from_file(config_path)
    else:
        return VercelConfig.from_environment()


def create_sample_config(output_path: str = "vercel_config.json") -> None:
    """Create a sample configuration file."""
    sample_config = {
        "team_id": "your_team_id_here",
        "default_framework": "nextjs",
        "default_root_directory": "client",
        "default_production_branch": "main",
        "default_target": "production",
        "deployment_timeout": 600,
        "poll_interval": 10,
        "default_repo_owner": "your_github_username",
        "default_repo_name": "your_repo_name"
    }
    
    with open(output_path, 'w') as f:
        json.dump(sample_config, f, indent=2)
    
    print(f"📝 Sample configuration created at: {output_path}")
    print("💡 Edit this file and set VERCEL_TOKEN environment variable")


def setup_environment_guide():
    """Print guide for setting up environment variables."""
    print("🔧 VERCEL DEPLOYER SETUP GUIDE")
    print("=" * 40)
    print()
    print("Required Environment Variables:")
    print("  VERCEL_TOKEN          - Your Vercel API token")
    print("                          Get from: https://vercel.com/account/tokens")
    print()
    print("Optional Environment Variables:")
    print("  VERCEL_TEAM_ID        - Team ID for team deployments")
    print("  VERCEL_FRAMEWORK      - Default framework (default: nextjs)")
    print("  VERCEL_ROOT_DIR       - Default root directory (default: client)")
    print("  VERCEL_BRANCH         - Default production branch (default: main)")
    print("  VERCEL_TARGET         - Default deployment target (default: production)")
    print("  VERCEL_TIMEOUT        - Deployment timeout in seconds (default: 600)")
    print("  VERCEL_POLL_INTERVAL  - Status polling interval (default: 10)")
    print("  VERCEL_REPO_OWNER     - Default repository owner")
    print("  VERCEL_REPO_NAME      - Default repository name")
    print()
    print("Example setup (macOS/Linux):")
    print("  export VERCEL_TOKEN='your_token_here'")
    print("  export VERCEL_TEAM_ID='your_team_id'")
    print()
    print("Example setup (Windows):")
    print("  set VERCEL_TOKEN=your_token_here")
    print("  set VERCEL_TEAM_ID=your_team_id")
    print()
    print("🔍 To check current configuration:")
    print("  python vercel_config.py check")


def check_configuration():
    """Check and display current configuration."""
    print("🔍 CURRENT VERCEL CONFIGURATION")
    print("=" * 35)
    
    try:
        config = load_config()
        config.validate()
        
        print("✅ Configuration is valid!")
        print()
        print("Settings:")
        for key, value in config.to_dict().items():
            print(f"  {key:25}: {value}")
        
        print(f"  {'token':25}: {'*' * 20} (hidden)")
        
        return True
        
    except Exception as e:
        print(f"❌ Configuration error: {e}")
        print()
        setup_environment_guide()
        return False


if __name__ == "__main__":
    import sys
    
    if len(sys.argv) > 1:
        command = sys.argv[1]
        
        if command == "check":
            check_configuration()
        elif command == "setup":
            setup_environment_guide()
        elif command == "sample":
            output_path = sys.argv[2] if len(sys.argv) > 2 else "vercel_config.json"
            create_sample_config(output_path)
        else:
            print(f"Unknown command: {command}")
            print("Available commands: check, setup, sample")
    else:
        print("Vercel Deployer Configuration")
        print("Commands:")
        print("  check  - Check current configuration")
        print("  setup  - Show setup guide")
        print("  sample - Create sample config file")

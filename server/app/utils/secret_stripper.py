"""
Secret detection and stripping utility for auto-fix pipeline
"""
import re
import logging
from typing import Dict, List, Tuple

logger = logging.getLogger(__name__)


class SecretStripper:
    """Simple utility to detect and strip secrets from code"""
    
    # Common secret patterns
    SECRET_PATTERNS = [
        # API Keys
        (r'["\']([A-Za-z0-9_-]{20,})["\']', 'API_KEY'),
        # JWT tokens
        (r'eyJ[A-Za-z0-9_-]+\.eyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+', 'JWT_TOKEN'),
        # Database URLs
        (r'(postgres|mysql|mongodb)://[^:]+:[^@]+@[^\s\'"]+', 'DATABASE_URL'),
        # AWS keys
        (r'AKIA[0-9A-Z]{16}', 'AWS_ACCESS_KEY'),
        # Generic secret patterns (key=value with suspicious names)
        (r'(api[_-]?key|secret|password|token|auth)["\']?\s*[:=]\s*["\']([^"\']+)["\']', 'SECRET'),
    ]
    
    # Environment variable patterns
    ENV_VAR_PATTERN = r'process\.env\.([A-Z_][A-Z0-9_]*)|import\.meta\.env\.([A-Z_][A-Z0-9_]*)'
    
    def __init__(self):
        self.detected_secrets: Dict[str, str] = {}  # original -> placeholder
        self.secret_count = 0
    
    def strip_secrets(self, content: str) -> Tuple[str, int]:
        """
        Strip secrets from content and replace with placeholders
        
        Args:
            content: Original content
            
        Returns:
            Tuple of (stripped_content, number_of_secrets_found)
        """
        stripped_content = content
        secrets_found = 0
        
        # First, preserve environment variable references (these are safe)
        env_vars = re.findall(self.ENV_VAR_PATTERN, stripped_content)
        logger.info(f"Found {len(env_vars)} environment variable references (safe)")
        
        # Detect and replace secrets
        for pattern, secret_type in self.SECRET_PATTERNS:
            matches = re.finditer(pattern, stripped_content, re.IGNORECASE)
            
            for match in matches:
                secret_value = match.group(0)
                
                # Skip if it's an env var reference
                if 'process.env' in secret_value or 'import.meta.env' in secret_value:
                    continue
                
                # Skip if it looks like a placeholder already
                if secret_value.startswith('ENV_') or secret_value.startswith('PLACEHOLDER_'):
                    continue
                
                # Create placeholder
                self.secret_count += 1
                placeholder = f"ENV_{secret_type}_{self.secret_count}"
                
                # Store mapping
                self.detected_secrets[secret_value] = placeholder
                
                # Replace in content
                stripped_content = stripped_content.replace(secret_value, placeholder)
                secrets_found += 1
                
                logger.info(f"Stripped secret: {secret_type} -> {placeholder}")
        
        return stripped_content, secrets_found
    
    def restore_secrets(self, content: str) -> str:
        """
        Restore secrets in content (for applying patches)
        
        Args:
            content: Content with placeholders
            
        Returns:
            Content with secrets restored
        """
        restored_content = content
        
        for original, placeholder in self.detected_secrets.items():
            restored_content = restored_content.replace(placeholder, original)
        
        return restored_content
    
    def validate_safe(self, content: str, file_path: str = "") -> Tuple[bool, List[str]]:
        """
        Validate that content is safe (no inline secrets, protected paths)
        
        Args:
            content: Content to validate
            file_path: Path of the file being validated (optional, for protected path checks)
            
        Returns:
            Tuple of (is_safe, list_of_violations)
        """
        violations = []
        
        # Check for inline secrets (not placeholders)
        for pattern, secret_type in self.SECRET_PATTERNS:
            matches = re.finditer(pattern, content, re.IGNORECASE)
            
            for match in matches:
                secret_value = match.group(0)
                
                # Skip env vars and placeholders
                if ('process.env' in secret_value or 
                    'import.meta.env' in secret_value or
                    secret_value.startswith('ENV_') or 
                    secret_value.startswith('PLACEHOLDER_')):
                    continue
                
                violations.append(f"Found inline secret: {secret_type}")
        
        # Check for protected paths only if file_path is provided
        if file_path:
            protected_patterns = [
                r'node_modules/',
                r'\.git/',
                r'\.env',
                r'package-lock\.json',
                r'yarn\.lock',
                r'Dockerfile',
                r'docker-compose',
                r'\.github/',
                r'\.vscode/',
            ]
            
            for pattern in protected_patterns:
                if re.search(pattern, file_path):
                    violations.append(f"Attempting to modify protected path: {pattern}")
        
        is_safe = len(violations) == 0
        return is_safe, violations
    
    def summarize_errors(self, issues: List[dict]) -> str:
        """
        Summarize validation issues into compact error brief
        
        Args:
            issues: List of validation issues
            
        Returns:
            Compact error summary
        """
        if not issues:
            return "No validation issues found."
        
        # Group by file
        files_with_errors = {}
        for issue in issues:
            file_path = issue.get('filePath', 'unknown')
            if file_path not in files_with_errors:
                files_with_errors[file_path] = []
            
            files_with_errors[file_path].append({
                'line': issue.get('line', 0),
                'message': issue.get('message', ''),
                'severity': issue.get('severity', 'warning')
            })
        
        # Build summary
        summary_lines = [f"Found {len(issues)} validation issues:"]
        
        for file_path, file_issues in files_with_errors.items():
            summary_lines.append(f"\n{file_path}:")
            for issue in file_issues:
                severity_emoji = "❌" if issue['severity'] == 'error' else "⚠️"
                summary_lines.append(f"  {severity_emoji} Line {issue['line']}: {issue['message']}")
        
        return "\n".join(summary_lines)

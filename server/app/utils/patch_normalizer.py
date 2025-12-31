"""
Patch normalization and application utility
"""
import re
import logging
from typing import List, Dict, Optional, Tuple

logger = logging.getLogger(__name__)


class PatchNormalizer:
    """Utility to normalize and validate patches"""
    
    def __init__(self):
        self.applied_patches = []
    
    def normalize_llm_response(self, llm_response: str) -> Tuple[bool, List[Dict], Optional[str]]:
        """
        Normalize LLM response into structured file fixes with full content
        
        Args:
            llm_response: Raw LLM response
            
        Returns:
            Tuple of (success, files_list, error_message)
        """
        try:
            import json
            
            # Try to extract JSON from response
            json_match = re.search(r'\{[\s\S]*\}', llm_response)
            if not json_match:
                return False, [], "No JSON found in LLM response"
            
            json_str = json_match.group(0)
            data = json.loads(json_str)
            
            # Validate structure - accept both 'files' (new) and 'patches' (legacy)
            if 'files' not in data and 'patches' not in data:
                return False, [], "No 'files' or 'patches' field in response"
            
            files = data.get('files', data.get('patches', []))
            if not isinstance(files, list):
                return False, [], "'files' must be a list"
            
            # Normalize each file
            normalized_files = []
            for file_item in files:
                if not isinstance(file_item, dict):
                    continue
                
                file_path = file_item.get('filePath', '')
                content = file_item.get('content', file_item.get('patch', ''))
                
                if not file_path or not content:
                    continue
                
                # Validate file has content
                if not content.strip():
                    logger.warning(f"Empty content for {file_path}")
                    continue
                
                # Count approximate lines changed (for audit)
                lines_changed = content.count('\n') if content else 0
                
                normalized_files.append({
                    'filePath': file_path,
                    'content': content,
                    'explanation': file_item.get('explanation', ''),
                    'linesChanged': lines_changed
                })
            
            if not normalized_files:
                return False, [], "No valid files found in response"
            
            return True, normalized_files, None
            
        except json.JSONDecodeError as e:
            return False, [], f"Invalid JSON: {str(e)}"
        except Exception as e:
            return False, [], f"Error normalizing response: {str(e)}"
    
    
    def _count_hunks(self, patch: str) -> int:
        """Count number of hunks in patch - deprecated but kept for compatibility"""
        return len(re.findall(r'@@.*@@', patch))

    
    
    def apply_patch_to_content(self, original_content: str, patch: str) -> Tuple[bool, Optional[str], Optional[str]]:
        """
        Apply patch to content - deprecated in favor of direct content replacement
        Kept for backward compatibility only
        
        Args:
            original_content: Original file content (ignored)
            patch: Full file content to use
            
        Returns:
            Tuple of (success, modified_content, error_message)
        """
        # In the new system, "patch" is actually the full file content
        return True, patch, None

    
    def validate_patch_safety(self, files: List[Dict]) -> Tuple[bool, List[str]]:
        """
        Validate that file fixes are safe to apply
        
        Args:
            files: List of normalized file fixes with full content
            
        Returns:
            Tuple of (is_safe, list_of_violations)
        """
        violations = []
        
        # Protected file patterns
        protected_patterns = [
            r'node_modules/',
            r'\.git/',
            r'\.env$',
            r'package-lock\.json',
            r'yarn\.lock',
            r'^Dockerfile$',
            r'docker-compose',
            r'\.github/',
            r'alembic/',
            r'\.vscode/',
            r'\.circleci/',
        ]
        
        for file_item in files:
            file_path = file_item.get('filePath', '')
            content = file_item.get('content', '')
            
            # Check protected paths
            for pattern in protected_patterns:
                if re.search(pattern, file_path, re.IGNORECASE):
                    violations.append(f"Attempting to modify protected file: {file_path}")
                    break
            
            # Check for inline secrets in content
            secret_patterns = [
                r'["\']([A-Za-z0-9_-]{32,})["\']',  # Long strings that might be keys
                r'password\s*[:=]\s*["\'][^"\']{6,}["\']',
                r'(api[_-]?key|secret|token)\s*[:=]\s*["\'][^"\']+["\']',
            ]
            
            for pattern in secret_patterns:
                if re.search(pattern, content, re.IGNORECASE):
                    # Check if it's a placeholder
                    if not re.search(r'ENV_|PLACEHOLDER_', content):
                        violations.append(f"File {file_path} may contain inline secret")
                        break
        
        is_safe = len(violations) == 0
        return is_safe, violations

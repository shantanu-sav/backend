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
        Normalize LLM response into structured patches
        
        Args:
            llm_response: Raw LLM response
            
        Returns:
            Tuple of (success, patches_list, error_message)
        """
        try:
            import json
            
            # Try to extract JSON from response
            json_match = re.search(r'\{[\s\S]*\}', llm_response)
            if not json_match:
                return False, [], "No JSON found in LLM response"
            
            json_str = json_match.group(0)
            data = json.loads(json_str)
            
            # Validate structure
            if 'patches' not in data:
                return False, [], "No 'patches' field in response"
            
            patches = data['patches']
            if not isinstance(patches, list):
                return False, [], "'patches' must be a list"
            
            # Normalize each patch
            normalized_patches = []
            for patch in patches:
                if not isinstance(patch, dict):
                    continue
                
                file_path = patch.get('filePath', '')
                patch_content = patch.get('patch', '')
                
                if not file_path or not patch_content:
                    continue
                
                # Validate patch format
                if not self._is_valid_patch(patch_content):
                    logger.warning(f"Invalid patch format for {file_path}")
                    continue
                
                normalized_patches.append({
                    'filePath': file_path,
                    'patch': patch_content,
                    'explanation': patch.get('explanation', ''),
                    'hunks': self._count_hunks(patch_content)
                })
            
            if not normalized_patches:
                return False, [], "No valid patches found in response"
            
            return True, normalized_patches, None
            
        except json.JSONDecodeError as e:
            return False, [], f"Invalid JSON: {str(e)}"
        except Exception as e:
            return False, [], f"Error normalizing response: {str(e)}"
    
    def _is_valid_patch(self, patch: str) -> bool:
        """Validate patch format"""
        # Check for unified diff markers
        if not patch.strip():
            return False
        
        # Must have @@ markers
        if '@@' not in patch:
            return False
        
        lines = patch.split('\n')
        has_changes = False
        
        for line in lines:
            # Skip header lines
            if line.startswith('@@'):
                continue
            
            # Must have +/- for changes
            if line.startswith('+') or line.startswith('-'):
                has_changes = True
                break
        
        return has_changes
    
    def _count_hunks(self, patch: str) -> int:
        """Count number of hunks in patch"""
        return len(re.findall(r'@@.*@@', patch))
    
    def apply_patch_to_content(self, original_content: str, patch: str) -> Tuple[bool, Optional[str], Optional[str]]:
        """
        Apply patch to content (simple implementation)
        
        Args:
            original_content: Original file content
            patch: Unified diff patch
            
        Returns:
            Tuple of (success, modified_content, error_message)
        """
        try:
            lines = original_content.split('\n')
            patch_lines = patch.split('\n')
            
            # Parse patch header to find line numbers
            hunk_match = re.search(r'@@\s*-(\d+)(?:,(\d+))?\s*\+(\d+)(?:,(\d+))?\s*@@', patch)
            if not hunk_match:
                return False, None, "Invalid patch header format"
            
            old_start = int(hunk_match.group(1)) - 1  # Convert to 0-indexed
            new_start = int(hunk_match.group(3)) - 1
            
            # Simple patch application
            result_lines = lines[:old_start]
            
            i = 0
            while i < len(patch_lines):
                line = patch_lines[i]
                
                if line.startswith('@@'):
                    i += 1
                    continue
                
                if line.startswith('-'):
                    # Skip removed line
                    i += 1
                    continue
                
                if line.startswith('+'):
                    # Add new line
                    result_lines.append(line[1:])
                    i += 1
                    continue
                
                # Context line
                if line.startswith(' '):
                    result_lines.append(line[1:])
                    i += 1
                    continue
                
                i += 1
            
            # Add remaining lines
            # This is simplified - production would need more sophisticated patch logic
            modified_content = '\n'.join(result_lines)
            
            return True, modified_content, None
            
        except Exception as e:
            return False, None, f"Error applying patch: {str(e)}"
    
    def validate_patch_safety(self, patches: List[Dict]) -> Tuple[bool, List[str]]:
        """
        Validate that patches are safe to apply
        
        Args:
            patches: List of normalized patches
            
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
        
        for patch in patches:
            file_path = patch.get('filePath', '')
            patch_content = patch.get('patch', '')
            
            # Check protected paths
            for pattern in protected_patterns:
                if re.search(pattern, file_path, re.IGNORECASE):
                    violations.append(f"Attempting to modify protected file: {file_path}")
                    break
            
            # Check for inline secrets in patch
            secret_patterns = [
                r'["\']([A-Za-z0-9_-]{32,})["\']',  # Long strings that might be keys
                r'password\s*[:=]\s*["\'][^"\']{6,}["\']',
                r'(api[_-]?key|secret|token)\s*[:=]\s*["\'][^"\']+["\']',
            ]
            
            for pattern in secret_patterns:
                if re.search(pattern, patch_content, re.IGNORECASE):
                    # Check if it's a placeholder
                    if not re.search(r'ENV_|PLACEHOLDER_', patch_content):
                        violations.append(f"Patch for {file_path} may contain inline secret")
                        break
        
        is_safe = len(violations) == 0
        return is_safe, violations

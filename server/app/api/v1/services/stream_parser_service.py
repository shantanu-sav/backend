import re
import json
from typing import Dict, Tuple, Optional, List
from dataclasses import dataclass, field
from enum import Enum

class SectionType(Enum):
    THOUGHT = "thought"
    REASONING = "reasoning"
    HTML = "html"
    CSS = "css"
    JS = "js"
    ARTIFACT = "artifact"
    ACTION = "action"

@dataclass
class ParsedContent:
    thought: str = ""
    reasoning: str = ""
    artifacts: List[Dict] = field(default_factory=list)
    current_artifact: Optional[Dict] = None
    current_action: Optional[Dict] = None

class StreamParser:
    """Efficient streaming content parser with state management"""
    
    def __init__(self):
        self.buffer = ""
        self.current_section = SectionType.THOUGHT
        self.content = ParsedContent()
        self.in_code_block = False
        self.code_block_lang = ""
        self.code_buffer = ""
        
        # Regex patterns for efficient parsing
        self.patterns = {
            'artifact_start': re.compile(r'<savArtifact\s+id="([^"]+)"\s+title="([^"]+)">', re.IGNORECASE),
            'artifact_end': re.compile(r'</savArtifact>', re.IGNORECASE),
            'action_start': re.compile(r'<savAction\s+type="([^"]+)"\s+filePath="([^"]+)">', re.IGNORECASE),
            'action_end': re.compile(r'</savAction>', re.IGNORECASE),
            'code_block_start': re.compile(r'```(\w+)?'),
            'code_block_end': re.compile(r'```'),
            'section_marker': re.compile(r'^(THOUGHT|REASONING):\s*', re.MULTILINE | re.IGNORECASE)
        }
    
    def parse_chunk(self, chunk: str) -> Tuple[str, Dict]:
        """Parse incoming chunk and return structured output"""
        self.buffer += chunk
        output = {"type": "text", "content": "", "section": self.current_section.value}
        
        # Check for section markers first (THOUGHT: or REASONING:)
        if marker_match := self.patterns['section_marker'].search(self.buffer):
            section_name = marker_match.group(1).upper()
            self.current_section = SectionType[section_name]
            
            # Split buffer at marker
            before_marker = self.buffer[:marker_match.start()]
            after_marker = self.buffer[marker_match.end():]
            
            # Process any content before marker
            if before_marker.strip():
                # This belongs to previous section
                pass
            
            # Update buffer with content after marker
            self.buffer = after_marker
            
            # Store content based on section
            if section_name == "THOUGHT":
                self.content.thought = self.buffer
            elif section_name == "REASONING":
                self.content.reasoning = self.buffer
            
            output = {
                "type": section_name.lower(),
                "content": self.buffer,
                "section": self.current_section.value
            }
            self.buffer = ""  # Clear buffer after processing section marker
        
        # Check for artifact tags
        elif artifact_match := self.patterns['artifact_start'].search(self.buffer):
            artifact_id = artifact_match.group(1)
            title = artifact_match.group(2)
            self.content.current_artifact = {
                "id": artifact_id,
                "title": title,
                "actions": []
            }
            self.buffer = self.buffer[artifact_match.end():]
            output = {"type": "artifact_start", "id": artifact_id, "title": title}
        
        elif self.patterns['artifact_end'].search(self.buffer):
            if self.content.current_artifact:
                self.content.artifacts.append(self.content.current_artifact)
                output = {"type": "artifact_end", "artifact": self.content.current_artifact}
                self.content.current_artifact = None
            self.buffer = ""
        
        # Check for action tags
        elif action_match := self.patterns['action_start'].search(self.buffer):
            action_type = action_match.group(1)
            file_path = action_match.group(2)
            self.content.current_action = {
                "type": action_type,
                "filePath": file_path,
                "content": ""
            }
            self.buffer = self.buffer[action_match.end():]
            output = {"type": "action_start", "action_type": action_type, "file_path": file_path}
        
        elif self.patterns['action_end'].search(self.buffer):
            if self.content.current_action and self.content.current_artifact:
                # Clean up the content
                self.content.current_action["content"] = self._clean_code_content(
                    self.content.current_action["content"]
                )
                self.content.current_artifact["actions"].append(self.content.current_action)
                output = {"type": "action_end", "action": self.content.current_action}
                self.content.current_action = None
            self.buffer = ""
        
        # Handle code blocks
        elif self.patterns['code_block_start'].search(self.buffer) and not self.in_code_block:
            match = self.patterns['code_block_start'].search(self.buffer)
            self.in_code_block = True
            self.code_block_lang = match.group(1) or ""
            self.buffer = self.buffer[match.end():]
            self.code_buffer = ""
        
        elif self.patterns['code_block_end'].search(self.buffer) and self.in_code_block:
            self.in_code_block = False
            if self.content.current_action:
                self.content.current_action["content"] += self.code_buffer
            output = {"type": "code", "language": self.code_block_lang, "content": self.code_buffer}
            self.code_buffer = ""
            self.buffer = ""
        
        elif self.in_code_block:
            self.code_buffer += self.buffer
            self.buffer = ""
        
        # Accumulate content for current action
        elif self.content.current_action:
            self.content.current_action["content"] += self.buffer
            self.buffer = ""
        
        return self.current_section.value, output
    
    def _clean_code_content(self, content: str) -> str:
        """Clean and normalize code content"""
        # Remove leading/trailing whitespace
        content = content.strip()
        # Remove any remaining code block markers
        content = re.sub(r'```\w*\n?', '', content)
        content = re.sub(r'```', '', content)
        return content
    
    def get_artifacts(self) -> List[Dict]:
        """Get all parsed artifacts"""
        # Should return a list of artifacts, each with actions containing filePath and content
        return self.content.artifacts
    
    def get_summary(self) -> Dict:
        """Get parsing summary"""
        return {
            "thought": self.content.thought.strip(),
            "reasoning": self.content.reasoning.strip(),
            "artifacts_count": len(self.content.artifacts),
            "total_files": sum(len(a.get("actions", [])) for a in self.content.artifacts)
        }

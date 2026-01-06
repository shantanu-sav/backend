import re
import uuid
import logging
import asyncio
import time
from typing import Dict, Optional, List
from dataclasses import dataclass, field
from enum import Enum
from app.services.v1.chat_history_service import ChatHistoryService
from .memory_service import memory_service, MemoryPhase

logger = logging.getLogger(__name__)

class SectionType(Enum):
    THOUGHT = "thought"
    REASONING = "reasoning"
    ARTIFACT = "artifact"
    SUGGESTIONS = "suggestions"
    DEVMODE = "devmode"

@dataclass
class ParsedContent:
    thought: str = ""
    reasoning: str = ""
    suggestions: str = ""
    devmode: str = ""
    artifacts: List[Dict] = field(default_factory=list)
    current_artifact: Optional[Dict] = None
    current_action: Optional[Dict] = None

class StreamingContentParser:
    """Zero-latency streaming parser with memory-only chat history tracking"""

    def __init__(self, workspace_id: int = None, user_id: int = None, project_uid: str = None, project=None, db=None):
        self.buffer = ""
        self.current_section = None
        self.content = ParsedContent()
        self.artifact_detected = False
        self.artifact_complete = False
        self.last_streamed_thought = ""
        self.last_streamed_reasoning = ""
        self.last_streamed_suggestions = ""
        self.last_streamed_devmode = ""
        self.message_id = f"aimsg_{str(uuid.uuid4()).replace('-', '')[:20]}"
        self.detected_files = set()  # Track already detected files
        self.suggestions_detected = False  # Track if suggestions section started
        self.devmode_detected = False  # Track if devmode section started
        
        # Chat history tracking - memory only, zero external calls
        self.user_id = user_id
        self.project_uid = project_uid
        self.workspace_id = workspace_id  # Default workspace_id
        self.project = project
        self.project_id = project.id 
        self.db = db
        
        self.user_prompt = ""  # Store user prompt for chat history
        self.chat_mode_content = ""  # Store chat mode content
        self.accumulated_chat_data = {
            "message_id": self.message_id,
            "thought": "",
            "reasoning": "",
            "suggestions": "",
            "devmode": "",
            "files": [],
            "third_party": [],
            "timestamp": time.time()
        }
        
        # Regex patterns for section detection
        self.patterns = {
            'thought_marker': re.compile(r'<savthought>', re.IGNORECASE),
            'thought_end': re.compile(r'</savthought>', re.IGNORECASE),
            'reasoning_marker': re.compile(r'<savreasoning>', re.IGNORECASE),
            'reasoning_end': re.compile(r'</savreasoning>', re.IGNORECASE),
            'artifact_start': re.compile(r'<savArtifact\s+id="([^"]+)"\s+title="([^"]+)">', re.IGNORECASE),
            'artifact_end': re.compile(r'</savArtifact>', re.IGNORECASE),
            'action_pattern': re.compile(r'<savAction\s+type="file"\s+filePath="([^"]+)"[^>]*>(.*?)</savAction>', re.DOTALL),
            'action_start': re.compile(r'<savAction\s+type="file"\s+filePath="([^"]+)"[^>]*>', re.IGNORECASE),
            'suggestions_marker': re.compile(r'<savsuggestions>', re.IGNORECASE),
            'suggestions_end': re.compile(r'</savsuggestions>', re.IGNORECASE),
            'devmode_marker': re.compile(r'<savdevmode>', re.IGNORECASE),
            'devmode_end': re.compile(r'</savdevmode>', re.IGNORECASE),
        }
    
    def process_token(self, token: str):
        """Process tokens with zero-latency - pure memory operations only"""
        self.buffer += token
        events = []
        
        # Check for <savthought> section marker
        if self.patterns['thought_marker'].search(self.buffer) and self.current_section != SectionType.THOUGHT:
            self.current_section = SectionType.THOUGHT
        
        # Check for <savreasoning> section marker  
        elif self.patterns['reasoning_marker'].search(self.buffer) and self.current_section != SectionType.REASONING:
            self.current_section = SectionType.REASONING
        
        # Stream incremental THOUGHT content
        if self.current_section == SectionType.THOUGHT:
            thought_content = self._extract_section_content("thought")
            if thought_content and thought_content != self.last_streamed_thought:
                # Stream only the new content (delta)
                new_content = thought_content[len(self.last_streamed_thought):]
                if new_content.strip():
                    events.append({
                        "event": "thought",
                        "data": {
                            "message_id": self.message_id,
                            "content": new_content,
                            "is_done": False,
                        }
                    })
                    
                    # Zero-latency: just accumulate in memory
                    self.accumulated_chat_data["thought"] += new_content
                    self.last_streamed_thought = thought_content
        
        # Stream incremental REASONING content
        elif self.current_section == SectionType.REASONING:
            reasoning_content = self._extract_section_content("reasoning")
            if reasoning_content and reasoning_content != self.last_streamed_reasoning:
                # Stream only the new content (delta)
                new_content = reasoning_content[len(self.last_streamed_reasoning):]
                if new_content.strip():
                    events.append({
                        "event": "reasoning",
                        "data": {
                            "message_id": self.message_id,
                            "content": new_content,
                            "is_done": False,
                        }
                    })
                    
                    # Zero-latency: just accumulate in memory
                    self.accumulated_chat_data["reasoning"] += new_content
                    self.last_streamed_reasoning = reasoning_content
        
        # Independent suggestions detection (doesn't interfere with artifact flow)
        if not self.suggestions_detected and self.patterns['suggestions_marker'].search(self.buffer):
            self.suggestions_detected = True
        
        # Stream suggestions independently if detected
        if self.suggestions_detected:
            suggestions_content = self._extract_suggestions_content()
            if suggestions_content and suggestions_content != self.last_streamed_suggestions:
                # Stream only the new content (delta)
                new_content = suggestions_content[len(self.last_streamed_suggestions):]
                if new_content.strip():
                    events.append({
                        "event": "suggestions",
                        "data": {
                            "message_id": self.message_id,
                            "content": new_content,
                            "is_done": False,
                        }
                    })
                    
                    # Zero-latency: just accumulate in memory
                    self.accumulated_chat_data["suggestions"] += new_content
                    self.last_streamed_suggestions = suggestions_content
        
        # Independent devmode detection (doesn't interfere with artifact flow)
        if not self.devmode_detected and self.patterns['devmode_marker'].search(self.buffer):
            self.devmode_detected = True
        
        # Stream devmode independently if detected
        if self.devmode_detected:
            devmode_content = self._extract_devmode_content()
            if devmode_content and devmode_content != self.last_streamed_devmode:
                # Stream only the new content (delta)
                new_content = devmode_content[len(self.last_streamed_devmode):]
                if new_content.strip():
                    events.append({
                        "event": "devmode",
                        "data": {
                            "message_id": self.message_id,
                            "content": new_content,
                            "is_done": False,
                        }
                    })
                    
                    # Zero-latency: just accumulate in memory
                    self.accumulated_chat_data["devmode"] += new_content
                    self.last_streamed_devmode = devmode_content
        
        # Detect artifact silently (no streaming)
        if not self.artifact_detected and self.patterns['artifact_start'].search(self.buffer):
            self.artifact_detected = True
            self.current_section = SectionType.ARTIFACT
        
        # Detect and stream new files
        if self.artifact_detected:
            file_events = self._detect_new_files()
            events.extend(file_events)
        
        # Detect artifact completion silently
        if self.artifact_detected and not self.artifact_complete and self.patterns['artifact_end'].search(self.buffer):
            self.artifact_complete = True
        
        return events
    
    def handle_third_party_event(self, services_data: List[Dict]):
        """Handle third-party detected event and store in accumulated data"""
        if services_data:
            self.accumulated_chat_data["third_party"] = services_data
            logger.info(f"📦 Stored {len(services_data)} third-party services in chat history")
    
    def _detect_new_files(self):
        """Zero-latency file detection with memory-only accumulation"""
        events = []
        
        # Find all file actions in the current buffer
        matches = self.patterns['action_start'].finditer(self.buffer)
        
        for match in matches:
            file_path = match.group(1).strip()
            if file_path and file_path not in self.detected_files:
                # Clean the file path
                clean_path = file_path.lstrip('/')
                self.detected_files.add(file_path)
                
                # Stream file event
                events.append({
                    "event": "file",
                    "data": {
                        "message_id": self.message_id,
                        "content": clean_path,
                        "is_done": False,
                    }
                })
                
                # Zero-latency: just accumulate in memory
                if clean_path not in self.accumulated_chat_data["files"]:
                    self.accumulated_chat_data["files"].append(clean_path)
        
        return events
    
    def _extract_suggestions_content(self) -> str:
        """Extract suggestions content separately from main section flow"""
        start_pattern = self.patterns['suggestions_marker']
        end_pattern = self.patterns['suggestions_end']
        
        start_match = start_pattern.search(self.buffer)
        if not start_match:
            return ""
        
        # Get content after the opening tag
        after_start = self.buffer[start_match.end():]
        
        # Find the closing tag
        end_match = end_pattern.search(after_start)
        if end_match:
            return after_start[:end_match.start()].strip()
        else:
            # Return all content after suggestions start (streaming case)
            return after_start.strip()
    
    def _extract_devmode_content(self) -> str:
        """Extract devmode content separately from main section flow (excluding tags)"""
        start_pattern = self.patterns['devmode_marker']
        end_pattern = self.patterns['devmode_end']
        
        start_match = start_pattern.search(self.buffer)
        if not start_match:
            return ""
        
        # Get content after the opening tag (excluding the tag itself)
        after_start = self.buffer[start_match.end():]
        
        # Find the closing tag
        end_match = end_pattern.search(after_start)
        if end_match:
            # Return content between tags, excluding both opening and closing tags
            return after_start[:end_match.start()].strip()
        else:
            # Return all content after devmode start (streaming case, excluding opening tag)
            return after_start.strip()
    
    def _extract_section_content(self, section_name: str) -> str:
        """Extract content from XML-style tags (excluding suggestions and devmode)"""
        if section_name == "suggestions":
            return self._extract_suggestions_content()
        
        if section_name == "devmode":
            return self._extract_devmode_content()
        
        start_pattern = self.patterns[f'{section_name}_marker']
        end_pattern = self.patterns[f'{section_name}_end']
        
        start_match = start_pattern.search(self.buffer)
        if not start_match:
            return ""
        
        # Get content after the opening tag
        after_start = self.buffer[start_match.end():]
        
        # Find the closing tag
        end_match = end_pattern.search(after_start)
        if end_match:
            return after_start[:end_match.start()].strip()
        else:
            # If closing tag not found yet, return content up to artifact start
            artifact_match = self.patterns['artifact_start'].search(after_start)
            if artifact_match:
                return after_start[:artifact_match.start()].strip()
            else:
                return after_start.strip()
    
    def extract_artifact_files(self):
        """Extract files from completed artifacts with enhanced path handling"""
        if not self.artifact_complete:
            return None
        
        # Find artifact boundaries
        start_pos = self.buffer.find("<savArtifact")
        end_pos = self.buffer.find("</savArtifact>") + len("</savArtifact>")
        
        if start_pos == -1 or end_pos <= start_pos:
            return None
        
        artifact_xml = self.buffer[start_pos:end_pos]
        files = {}
        
        # Extract files using regex
        matches = self.patterns['action_pattern'].finditer(artifact_xml)
        
        for match in matches:
            file_path = match.group(1).strip()
            content = match.group(2).strip()
            
            if file_path and content:
                # Clean the file path but preserve directory structure
                clean_path = file_path.lstrip('/')
                
                # Log file operations for debugging
                if clean_path in files:
                    logger.info(f"🔄 Updating existing file: {clean_path}")
                else:
                    logger.info(f"📄 Creating new file: {clean_path}")
                
                files[clean_path] = content
        
        return files if files else None
    
    def get_final_result(self):
        """Get final result with artifacts for file saving"""
        return {
            "artifact": self.extract_artifact_files() if self.artifact_complete else None,
            "thought": self._extract_section_content("thought"),
            "reasoning": self._extract_section_content("reasoning"),
            "suggestions": self._extract_section_content("suggestions"),
            "devmode": self._extract_section_content("devmode")
        }
    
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
            "suggestions": self.content.suggestions.strip(),
            "artifacts_count": len(self.content.artifacts),
            "total_files": sum(len(a.get("actions", [])) for a in self.content.artifacts)
        }
    
    def get_completion_event(self, project_uid: str = None, files_saved: int = 0):
        """Generate final completion event with file operation details"""
        return {
            "event": "completion",
            "data": {
                "message_id": self.message_id,
                "content": f"Generation completed! {files_saved} files processed.",
                "is_done": False,
                "project_uid": project_uid,
                "files_saved": files_saved,
                "operation_type": "update" if files_saved > 0 else "new"
            }
        }

    def get_preview_event(self, project_uid: str = None, files_saved: int = 0):
        """Generate preview event started"""
        return {
            "event": "preview",
            "data": {
                "message_id": self.message_id,
                "content": "Preview generation started!",
                "is_done": False,
                "project_uid": project_uid,
                "files_saved": files_saved
            }
        }

    def finalize_chat_history(self):
        """Save accumulated chat history only at the very end"""
        
        # Use simple timestamp instead of complex formatting
        current_timestamp = time.time()
        
        if self.user_id and self.project_id and self.workspace_id:
            logger.info(f"Finalizing chat history for user_id={self.user_id}, project_id={self.project_id}, workspace_id={self.workspace_id}")
            asyncio.create_task(
                ChatHistoryService.save_final_accumulated_data(
                    self.project_id,
                    self.user_id,
                    self.workspace_id,
                    {
                        "chat_history": [
                            {
                                "message_id": self.accumulated_chat_data["message_id"],
                                "sender": "user",
                                "prompt": self.user_prompt,
                                "time": current_timestamp
                            },
                            {
                                "message_id": self.accumulated_chat_data["message_id"],
                                "sender": "assistant",
                                "ai_response": {
                                    "thought": self.accumulated_chat_data["thought"].strip(),
                                    "reasoning": self.accumulated_chat_data["reasoning"].strip(),
                                    "suggestions": self.accumulated_chat_data["suggestions"].strip(),
                                    "files": self.accumulated_chat_data["files"],
                                    "third_party": self.accumulated_chat_data["third_party"],
                                    "chat": self.chat_mode_content.strip()
                                },
                                "time": current_timestamp
                            }
                        ]
                    }
                )
            )
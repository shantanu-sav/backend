"""
Example: Using Checkpoints in Your Agent
=========================================

This example shows how to implement checkpoint-based resume functionality
in your custom agent.
"""

from typing import Any, Dict

from app.orchestrator.agents.base_agent import BaseAgent, AgentContext
from langgraph.graph import StateGraph, END


class FileProcessorAgent(BaseAgent):
    """
    Example agent that processes files with checkpoint support.
    
    Can resume from checkpoint if execution is interrupted or paused.
    """
    
    async def build_graph(self, context: AgentContext) -> StateGraph:
        """Build agent graph with checkpoint resume support."""
        
        async def process_files(state: Dict[str, Any]) -> Dict[str, Any]:
            """Process files with checkpoint support."""
            
            # ---------------------------------------------------------
            # 1. Load checkpoint if exists (for resume scenarios)
            # ---------------------------------------------------------
            checkpoint = context.get("checkpoint")
            
            if checkpoint:
                # Resume from checkpoint
                self.log_info("Resuming from checkpoint")
                processed_files = checkpoint.get("processed_files", [])
                start_index = checkpoint.get("current_index", 0)
                partial_results = checkpoint.get("partial_results", {})
            else:
                # Fresh start
                self.log_info("Starting fresh (no checkpoint)")
                processed_files = []
                start_index = 0
                partial_results = {}
            
            # ---------------------------------------------------------
            # 2. Get files to process
            # ---------------------------------------------------------
            all_files = state.get("files", [])
            remaining_files = all_files[start_index:]
            
            self.log_info(
                f"Processing {len(remaining_files)} files "
                f"(already processed: {len(processed_files)})"
            )
            
            # ---------------------------------------------------------
            # 3. Process files (this is where checkpoint helps)
            # ---------------------------------------------------------
            for i, file_path in enumerate(remaining_files):
                current_index = start_index + i
                
                # Process the file
                result = await self._process_single_file(file_path)
                
                processed_files.append(file_path)
                partial_results[file_path] = result
                
                # Save progress periodically (every 10 files)
                # This creates intermediate checkpoints
                if (current_index + 1) % 10 == 0:
                    self.log_info(f"Progress: {current_index + 1}/{len(all_files)}")
            
            # ---------------------------------------------------------
            # 4. Return final output (this becomes the checkpoint)
            # ---------------------------------------------------------
            return {
                "processed_files": processed_files,
                "current_index": len(all_files),  # All done
                "partial_results": partial_results,
                "total_processed": len(processed_files),
                "completion": "success",
            }
        
        # Build simple graph
        graph = StateGraph(dict)
        graph.add_node("process", process_files)
        graph.set_entry_point("process")
        graph.add_edge("process", END)
        
        return graph.compile()
    
    async def _process_single_file(self, file_path: str) -> Dict[str, Any]:
        """Process a single file (placeholder)."""
        # Your actual file processing logic here
        return {
            "file": file_path,
            "lines": 100,
            "issues": 5,
        }


# =============================================================================
# Usage Scenario 1: Normal Execution (No Interruption)
# =============================================================================

"""
Run 1 (Fresh start):
- checkpoint = None
- Process all 100 files
- Output becomes checkpoint: 
  {
    "processed_files": ["file1.py", "file2.py", ...],
    "current_index": 100,
    "partial_results": {...}
  }
- ✅ Success
"""


# =============================================================================
# Usage Scenario 2: Execution with Retry (Failure at file 50)
# =============================================================================

"""
Run 1 (Fresh start):
- Process files 0-49
- ❌ FAIL at file 50 (network timeout)
- Checkpoint saved: {"processed_files": [...49 files], "current_index": 49}

Run 2 (Retry attempt 1):
- checkpoint = {"processed_files": [...49 files], "current_index": 49}
- Resume from file 50
- Process files 50-99
- ✅ Success (only processed 50 files, not all 100 again!)
"""


# =============================================================================
# Usage Scenario 3: Human Pause and Resume
# =============================================================================

"""
Run 1 (Fresh start):
- Process files 0-29
- Human calls: POST /orchestrator/{session_id}/pause
- Checkpoint saved: {"processed_files": [...30 files], "current_index": 30}

Human reviews checkpoint:
- GET /orchestrator/{session_id}/checkpoints/file_processor
- Reviews processed_files list
- Decides to skip some files

Human modifies checkpoint:
- POST /orchestrator/{session_id}/resume
- Body: {
    "modified_checkpoint": {
      "processed_files": [...30 files + 5 skipped files],
      "current_index": 35,  # Skip 5 files
      "skip_files": ["file31.py", "file32.py", ...]
    }
  }

Run 2 (Resumed with modified checkpoint):
- checkpoint = modified checkpoint (starts at index 35)
- Process files 35-99
- ✅ Success (files 31-35 were skipped per human decision)
"""


# =============================================================================
# Key Benefits of Checkpoints
# =============================================================================

"""
1. **Efficiency**: Don't re-process already completed work
2. **Resilience**: Survive failures and resume from last good state
3. **Human Control**: Humans can review and modify intermediate state
4. **Cost Savings**: Don't waste LLM tokens re-processing same data
5. **Transparency**: Clear visibility into what was done vs what remains
"""

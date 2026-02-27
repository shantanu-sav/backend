"""
Example Agent Using Phase Management
======================================

This example demonstrates how to use context.phases in your agents.
"""

from typing import Dict, Any, TypedDict
from langgraph.graph import StateGraph, END

from app.orchestrator.agents.base_agent import BaseAgent, AgentContext, AgentType
from app.orchestrator.phases import AgentPhase


class DesignAgentState(TypedDict):
    """State for design agent graph."""
    # Required by orchestrator
    prompt: str
    session_id: str
    project_uid: str
    user_id: int
    
    # Custom fields
    business_context: Dict[str, Any]
    design_output: Dict[str, Any]


class ExampleDesignAgent(BaseAgent):
    """
    Example agent that uses phase management.
    
    This agent:
    1. Fetches BUSINESS phase context
    2. Generates design based on business info
    3. Stores DESIGN phase output for downstream agents
    """
    
    @property
    def name(self) -> str:
        return "example_design_agent"
    
    @property
    def description(self) -> str:
        return "Generates UI/UX design using phase management"
    
    @property
    def version(self) -> str:
        return "1.0.0"
    
    @property
    def agent_type(self) -> AgentType:
        return AgentType.SINGLE_PASS
    
    async def build_graph(self, context: AgentContext) -> StateGraph:
        """Build LangGraph for design generation."""
        
        # Graph nodes
        async def fetch_upstream_context(state: DesignAgentState) -> DesignAgentState:
            """Fetch business context from previous phase."""
            
            # Option 1: Fetch specific phase
            business = await context.phases.fetch(AgentPhase.BUSINESS)
            
            # Option 2: Fetch with dependencies (gets all upstream phases)
            # upstream = await context.phases.fetch_dependencies(
            #     phase=AgentPhase.DESIGN,
            #     include_current=False
            # )
            # business = upstream.get("business", {})
            
            state["business_context"] = business
            return state
        
        async def generate_design(state: DesignAgentState) -> DesignAgentState:
            """Generate design based on business context."""
            
            business = state["business_context"]
            business_name = business.get("business_name", "Unknown")
            industry = business.get("industry", "General")
            
            # Emit progress
            await context.emitter.emit_progress(
                f"Generating design for {business_name} ({industry})"
            )
            
            # Call LLM for design generation
            design_prompt = f"""Generate a modern UI/UX design for {business_name}.
Industry: {industry}
Include: color scheme, layout, typography, components.
"""
            
            llm_result = await self.call_llm(
                prompt=design_prompt,
                context=context,
                max_tokens=2000
            )
            
            # Parse LLM output (simplified)
            design_output = {
                "color_scheme": ["#1a73e8", "#ffffff", "#202124"],
                "layout": "responsive_grid",
                "typography": "Inter",
                "components": ["Header", "Hero", "Features", "Footer"],
                "llm_output": llm_result.content,
            }
            
            state["design_output"] = design_output
            return state
        
        async def store_phase_output(state: DesignAgentState) -> DesignAgentState:
            """Store design output for downstream agents (Frontend, Content, etc.)."""
            
            design = state["design_output"]
            
            # Store in phase context for downstream agents
            await context.phases.store(
                phase=AgentPhase.DESIGN,
                context_data=design,
                agent_name=self.name,
                metadata={
                    "model_used": self.preferred_llm["model_name"],
                    "component_count": len(design.get("components", [])),
                }
            )
            
            await context.emitter.emit_progress(
                f"Design stored: {len(design.get('components', []))} components"
            )
            
            return state
        
        # Build graph
        graph = StateGraph(DesignAgentState)
        
        graph.add_node("fetch_upstream", fetch_upstream_context)
        graph.add_node("generate", generate_design)
        graph.add_node("store_output", store_phase_output)
        
        graph.set_entry_point("fetch_upstream")
        graph.add_edge("fetch_upstream", "generate")
        graph.add_edge("generate", "store_output")
        graph.add_edge("store_output", END)
        
        return graph.compile()


class ExampleFrontendAgent(BaseAgent):
    """
    Example frontend agent that uses multiple upstream phases.
    
    This agent:
    1. Fetches DESIGN, CONTENT, BUSINESS phases automatically
    2. Generates frontend code
    3. Stores FRONTEND phase output
    """
    
    @property
    def name(self) -> str:
        return "example_frontend_agent"
    
    @property
    def description(self) -> str:
        return "Generates frontend code using multiple phase contexts"
    
    @property
    def version(self) -> str:
        return "1.0.0"
    
    @property
    def agent_type(self) -> AgentType:
        return AgentType.SINGLE_PASS
    
    async def build_graph(self, context: AgentContext) -> StateGraph:
        """Build LangGraph for frontend generation."""
        
        class FrontendState(TypedDict):
            prompt: str
            session_id: str
            project_uid: str
            user_id: int
            upstream_contexts: Dict[str, Dict[str, Any]]
            frontend_output: Dict[str, Any]
        
        async def fetch_all_dependencies(state: FrontendState) -> FrontendState:
            """Fetch all upstream phase contexts."""
            
            # This automatically fetches BUSINESS, DESIGN, CONTENT
            # based on FRONTEND's dependencies
            upstream = await context.phases.fetch_dependencies(
                phase=AgentPhase.FRONTEND,
                include_current=False
            )
            
            state["upstream_contexts"] = upstream
            
            await context.emitter.emit_progress(
                f"Loaded context from: {', '.join(upstream.keys())}"
            )
            
            return state
        
        async def generate_frontend(state: FrontendState) -> FrontendState:
            """Generate frontend code using all upstream contexts."""
            
            upstream = state["upstream_contexts"]
            
            # Extract data from different phases
            business = upstream.get("business", {})
            design = upstream.get("design", {})
            content = upstream.get("content", {})
            
            business_name = business.get("business_name", "App")
            colors = design.get("color_scheme", ["#000", "#fff"])
            hero_text = content.get("hero_text", "Welcome")
            
            # Generate code (simplified)
            frontend_output = {
                "files": [
                    "App.tsx",
                    "index.html",
                    "styles.css"
                ],
                "tech_stack": "React + TypeScript",
                "colors_used": colors,
                "title": business_name,
                "hero_content": hero_text,
            }
            
            state["frontend_output"] = frontend_output
            return state
        
        async def store_output(state: FrontendState) -> FrontendState:
            """Store frontend output."""
            
            output = state["frontend_output"]
            
            await context.phases.store(
                phase=AgentPhase.FRONTEND,
                context_data=output,
                agent_name=self.name,
                metadata={
                    "file_count": len(output["files"]),
                    "tech_stack": output["tech_stack"],
                }
            )
            
            return state
        
        # Build graph
        graph = StateGraph(FrontendState)
        
        graph.add_node("fetch_deps", fetch_all_dependencies)
        graph.add_node("generate", generate_frontend)
        graph.add_node("store", store_output)
        
        graph.set_entry_point("fetch_deps")
        graph.add_edge("fetch_deps", "generate")
        graph.add_edge("generate", "store")
        graph.add_edge("store", END)
        
        return graph.compile()


# How to use these agents:
"""
1. Register in agent_factory:
   
   from app.orchestrator.engine.agent_factory import agent_factory
   agent_factory.register("example_design_agent", ExampleDesignAgent)
   agent_factory.register("example_frontend_agent", ExampleFrontendAgent)

2. Add to pipeline:
   
   {
       "name": "example_pipeline",
       "steps": [
           {"agents": ["intent_agent"]},
           {"agents": ["business_agent"]},  # Stores BUSINESS phase
           {"agents": ["example_design_agent"]},  # Fetches BUSINESS, stores DESIGN
           {"agents": ["example_frontend_agent"]},  # Fetches BUSINESS + DESIGN + CONTENT
       ]
   }

3. Frontend agent automatically gets:
   - Business context (business_name, industry, etc.)
   - Design context (colors, layout, components)
   - Content context (hero_text, etc.)
   
   No manual context passing needed!
"""

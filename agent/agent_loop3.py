# agent/agent_loop3.py (complete)

import uuid
import json
from datetime import datetime
from perception.perception import Perception, build_perception_input
from planning.planning import Planner, build_planner_input
from decision.decision import Decision, build_decision_input
from summarization.summarizer import Summarizer
from agent.contextManager import ContextManager
from agent.agentSession import AgentSession
from action.executor import run_user_code
from utils.utils import log_step, log_error, save_final_plan, log_json_block


class Route:
    SUMMARIZE = "summarize"
    PLAN = "plan"
    CODE = "code"
    DECISION = "decision"
    BROWSER_AGENT = "browserAgent"


class StepType:
    ROOT = "ROOT"
    CODE = "CODE"


class AgentLoop:
    def __init__(
        self,
        perception_prompt,
        decision_prompt,
        browser_decision_prompt,
        summarizer_prompt,
        planning_prompt,
        multi_mcp,
        strategy="exploratory"
    ):
        self.perception = Perception(perception_prompt)
        self.planner = Planner(planning_prompt)
        self.decision = Decision(decision_prompt, multi_mcp, browser_decision_prompt_path=browser_decision_prompt)
        self.summarizer = Summarizer(summarizer_prompt)
        self.multi_mcp = multi_mcp
        self.strategy = strategy
        self.status: str = "in_progress"
        self.final_output = None

    async def run(self, query: str):
        self._initialize_session(query)
        
        # Step 1: Perception (1 LLM call)
        await self._run_initial_perception()

        if self._should_early_exit():
            return await self._summarize()

        route = self.p_out.get("route")

        # Step 2: Planning (1 LLM call) - if needed
        plan_steps = []
        if route in [Route.PLAN, Route.CODE, Route.DECISION]:
            plan_steps = await self._run_planning()

        # Step 3: Code Generation + Execution (1 LLM call) - for ALL steps
        if plan_steps:
            success = await self._run_code_generation(plan_steps)
            
            if success:
                # Step 4: Post-execution Perception (1 LLM call)
                await self._run_post_execution_perception()
                
                if self.p_out.get("original_goal_achieved"):
                    self.status = "success"
        else:
            log_error("No plan steps generated")

        # Step 5: Summarize (1 LLM call)
        self.final_output = await self._summarize()
        
        # Save session log
        self._save_session_log()
        
        return self.final_output

    def _initialize_session(self, query):
        self.session_id = str(uuid.uuid4())
        self.ctx = ContextManager(self.session_id, query)
        self.session = AgentSession(self.session_id, query)
        self.query = query
        self.memory = []
        self.ctx.globals = {}
        self.p_out = {}

    async def _run_initial_perception(self):
        log_step("[SENDING PROMPT TO PERCEPTION...]", symbol="→")
        p_input = build_perception_input(self.query, self.memory, self.ctx)
        self.p_out = await self.perception.run(p_input, session=self.session)
        
        # Register ROOT step
        self.ctx.add_step(step_id=StepType.ROOT, description="initial query", step_type=StepType.ROOT)
        self.ctx.mark_step_completed(StepType.ROOT)
        self.ctx.attach_perception(StepType.ROOT, self.p_out)
        
        log_json_block('📌 Perception output (ROOT)', self.p_out)
        self.ctx._print_graph(depth=2)

    def _should_early_exit(self) -> bool:
        return (
            self.p_out.get("original_goal_achieved") or
            self.p_out.get("route") == Route.SUMMARIZE
        )

    async def _run_planning(self) -> list:
        """Run planner and return list of steps."""
        log_step("📋 Running Planner...", symbol="")
        
        plan_input = build_planner_input(self.query, self.ctx, self.p_out)
        plan_out = await self.planner.run(plan_input, session=self.session)
        
        log_json_block("📋 Planner Output", plan_out)
        
        # Handle plan_graph parsing
        plan_graph = plan_out.get("plan_graph", {})
        if isinstance(plan_graph, str):
            try:
                plan_graph = json.loads(plan_graph)
            except json.JSONDecodeError:
                log_error("Failed to parse plan_graph as JSON")
                plan_graph = {"nodes": []}
        
        if not isinstance(plan_graph, dict):
            plan_graph = {"nodes": []}
        
        nodes = plan_graph.get("nodes", [])
        
        # Validate and normalize nodes
        validated_steps = []
        for i, node in enumerate(nodes):
            if isinstance(node, dict):
                step = {
                    "id": str(node.get("id", i)),
                    "description": node.get("description", f"Step {i}"),
                    "phase": node.get("phase", "execution")
                }
                validated_steps.append(step)
                
                # Register step in context
                self.ctx.add_step(
                    step_id=step["id"],
                    description=step["description"],
                    step_type=StepType.CODE,
                    from_node=StepType.ROOT
                )
            elif isinstance(node, str):
                step = {
                    "id": str(i),
                    "description": node,
                    "phase": "execution"
                }
                validated_steps.append(step)
                
                self.ctx.add_step(
                    step_id=str(i),
                    description=node,
                    step_type=StepType.CODE,
                    from_node=StepType.ROOT
                )
            else:
                log_error(f"Skipping invalid node type: {type(node)}")
        
        log_step(f"📋 Plan has {len(validated_steps)} steps", symbol="✓")
        return validated_steps

    async def _run_code_generation(self, plan_steps: list) -> bool:
        """Generate and execute code for ALL steps at once."""
        log_step("🔧 Generating code for all steps...", symbol="")
        
        # Build input with ALL steps
        d_input = build_decision_input(self.ctx, self.query, self.p_out, plan_steps)
        
        # Generate code (1 LLM call for ALL steps)
        d_out = await self.decision.run(d_input, session=self.session)
        log_json_block("📌 Code Generator Output", d_out)
        
        code_variants = d_out.get("code_variants", {})
        
        if not code_variants:
            log_error("No code variants generated")
            return False
        
        # Try each variant until one succeeds
        for variant_name, code in code_variants.items():
            log_step(f"🐍 Executing {variant_name}...", symbol="")
            
            try:
                result = await run_user_code(code, self.multi_mcp, self.session_id)
                
                if result.get("status") == "success":
                    log_step(f"✅ {variant_name} succeeded!", symbol="")
                    log_json_block("Execution Result", result.get("result", {}))
                    
                    # Store results in context globals
                    result_data = result.get("result", {})
                    if isinstance(result_data, dict):
                        self.ctx.globals.update(result_data)
                    else:
                        self.ctx.globals["result"] = result_data
                    
                    # Mark all steps as completed
                    for step in plan_steps:
                        step_id = str(step.get("id", ""))
                        if step_id and step_id in self.ctx.steps:
                            self.ctx.mark_step_completed(step_id)
                    
                    self.status = "success"
                    return True
                else:
                    error_msg = result.get('error', 'Unknown error')
                    log_error(f"{variant_name} failed: {error_msg}")
                    
            except Exception as e:
                log_error(f"{variant_name} exception: {str(e)}")
                import traceback
                traceback.print_exc()
                continue
        
        log_error("❌ All code variants failed")
        self.status = "failed"
        return False

    async def _run_post_execution_perception(self):
        """Check if goal is achieved after execution."""
        log_step("[POST-EXECUTION PERCEPTION...]", symbol="→")
        p_input = build_perception_input(self.query, self.memory, self.ctx, snapshot_type="step_result")
        self.p_out = await self.perception.run(p_input, session=self.session)
        log_json_block('📌 Post-execution Perception', self.p_out)

    async def _summarize(self):
        """Generate final summary."""
        log_step("[SENDING PROMPT TO SUMMARIZER...]", symbol="🟢")
        try:
            summary = await self.summarizer.summarize(self.query, self.ctx, self.p_out, self.session)
            return summary
        except Exception as e:
            log_error(f"Summarizer failed: {str(e)}")
            return "Summary generation failed due to internal error."

    def _save_session_log(self):
        """Save the session log to disk."""
        try:
            save_final_plan(self.session_id, {
                "context": self.ctx.get_context_snapshot() if hasattr(self.ctx, 'get_context_snapshot') else {},
                "session": self.session.to_json() if hasattr(self.session, 'to_json') else {},
                "status": self.status,
                "timestamp": datetime.utcnow().isoformat(),
                "original_query": self.query,
                "globals": {k: str(v)[:500] for k, v in self.ctx.globals.items()}
            })
            log_step(f"📝 Saved session log: {self.session_id}", symbol="")
        except Exception as e:
            log_error(f"Failed to save session log: {str(e)}")

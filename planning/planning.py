import json
import time
from pathlib import Path
from typing import Optional
from datetime import datetime

from utils.utils import log_step, log_error, log_json_block
from utils.json_parser import parse_llm_json
from agent.model_manager import ModelManager
from agent.agentSession import AgentSession


class Planner:
    def __init__(self, planning_prompt_path: str, model: str = "gemini-2.0-flash"):
        self.planning_prompt_path = planning_prompt_path
        self.model = ModelManager()

    async def run(self, p_input: dict, session: Optional[AgentSession] = None) -> dict:
        prompt_template = Path(self.planning_prompt_path).read_text(encoding="utf-8").strip()
        
        original_query = p_input.get('original_query', '')
        
        # Replace placeholder with actual query at the TOP
        if '{ORIGINAL_QUERY}' in prompt_template:
            prompt_with_query = prompt_template.replace(
                '{ORIGINAL_QUERY}', 
                f'"{original_query}"'
            )
        else:
            # Fallback: prepend query
            prompt_with_query = f'## CREATE A PLAN FOR: "{original_query}"\n\n{prompt_template}'
        
        full_prompt = (
            f"{prompt_with_query}\n\n"
            f"## Input Data\n```json\n{json.dumps(p_input, indent=2)}\n```"
        )

        log_step("[SENDING PROMPT TO PLANNER...]", symbol="→")
        time.sleep(2)

        try:
            response = await self.model.generate_text(prompt=full_prompt)
            log_step("[RECEIVED PLAN FROM PLANNER...]", symbol="←")

            output = parse_llm_json(response, required_keys=['plan_graph'])

            # Ensure plan_graph is a dict, not a string
            if isinstance(output.get("plan_graph"), str):
                try:
                    output["plan_graph"] = json.loads(output["plan_graph"])
                except json.JSONDecodeError:
                    log_error("plan_graph is string but not valid JSON")
                    output["plan_graph"] = {"nodes": [], "edges": [], "phases": []}

            plan_graph = output.get("plan_graph", {})
            if not isinstance(plan_graph, dict):
                plan_graph = {"nodes": [], "edges": [], "phases": []}
                output["plan_graph"] = plan_graph

            if "nodes" not in plan_graph:
                plan_graph["nodes"] = []

            # DEBUG
            print(f"DEBUG nodes type: {type(plan_graph.get('nodes'))}")
            print(f"DEBUG first node type: {type(plan_graph.get('nodes', [None])[0]) if plan_graph.get('nodes') else 'empty'}")
            print(f"DEBUG nodes: {plan_graph.get('nodes')}")

            # Ensure first_step_id is a string
            if "first_step_id" in output:
                output["first_step_id"] = str(output["first_step_id"])
            else:
                nodes = plan_graph.get("nodes", [])
                if nodes and isinstance(nodes[0], dict):
                    output["first_step_id"] = str(nodes[0].get("id", "0"))
                else:
                    output["first_step_id"] = "0"

            return output

        except Exception as e:
            log_error("Planner failed", e)
            import traceback
            traceback.print_exc()
            return {
                "plan_graph": {
                    "nodes": [],
                    "edges": [],
                    "phases": []
                },
                "first_step_id": "0",
                "error": str(e)
            }


def build_planner_input(query: str, ctx, perception_output: dict) -> dict:
    return {
        "original_query": query,
        "timestamp": datetime.utcnow().isoformat(),
        "perception_summary": perception_output.get("solution_summary", ""),
        "entities": perception_output.get("entities", []),
        "result_requirement": perception_output.get("result_requirement", ""),
        "globals_schema": {
            k: (type(v).__name__, str(v)[:120]) for k, v in ctx.globals.items()
        }
    }

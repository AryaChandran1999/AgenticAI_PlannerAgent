# decision/decision.py

import json
import time
from pathlib import Path
from typing import Optional
from datetime import datetime
from utils.utils import log_step, log_error, log_json_block
from utils.json_parser import parse_llm_json
from agent.model_manager import ModelManager
from agent.agentSession import AgentSession


class Decision:
    """
    Code Generator - takes a COMPLETE PLAN and generates executable code for all steps.
    """

    def __init__(self, decision_prompt_path: str, multi_mcp, browser_decision_prompt_path: str = None):
        self.decision_prompt_path = decision_prompt_path
        self.browser_decision_prompt_path = browser_decision_prompt_path
        self.multi_mcp = multi_mcp
        self.model = ModelManager()

    async def run(self, d_input: dict, session: Optional[AgentSession] = None) -> dict:
        prompt_template = Path(self.decision_prompt_path).read_text(encoding="utf-8").strip()

        # Get available tools from MCP
        tools_description = await self._get_tools_description()

        full_prompt = (
            f"{prompt_template}\n\n"
            f"## Available Tools\n{tools_description}\n\n"
            f"## Task Input\n```json\n{json.dumps(d_input, indent=2)}\n```"
        )

        log_step("[SENDING PROMPT TO CODE GENERATOR...]", symbol="→")
        time.sleep(2)

        try:
            response = await self.model.generate_text(prompt=full_prompt)
            log_step("[RECEIVED CODE FROM CODE GENERATOR...]", symbol="←")

            output = parse_llm_json(response, required_keys=['code_variants'])
            return output

        except Exception as e:
            log_error("Code Generator failed", e)
            return {
                "code_variants": {},
                "error": str(e)
            }

    async def _get_tools_description(self) -> str:
        tools = self.multi_mcp.get_all_tools()
        lines = []
        for tool in tools:
            if isinstance(tool, str):
                lines.append(f"- {tool}")
            elif isinstance(tool, dict):
                lines.append(f"- {tool.get('name', 'unknown')}: {tool.get('description', '')}")
            elif hasattr(tool, 'name'):
                lines.append(f"- {tool.name}: {getattr(tool, 'description', '')}")
            else:
                lines.append(f"- {str(tool)}")
        return "\n".join(lines)


def build_decision_input(ctx, query: str, perception_output: dict, plan_steps: list) -> dict:
    """
    Build input for code generation - includes ALL steps from the plan.
    """
    return {
        "original_query": query,
        "timestamp": datetime.utcnow().isoformat(),
        
        # ALL steps from the plan
        "plan_steps": [
            {
                "step_id": str(step.get("id", i)),
                "description": step.get("description", ""),
                "phase": step.get("phase", ""),
            }
            for i, step in enumerate(plan_steps)
        ],
        
        # Context from any previous executions
        "completed_steps": [
            {
                "step_id": ctx.steps[n].index,
                "description": ctx.steps[n].description,
                "result_summary": str(ctx.steps[n].result)[:200] if ctx.steps[n].result else None
            }
            for n in ctx.steps if ctx.steps[n].status == "completed"
        ],
        
        # Available variables
        "globals_schema": {
            k: (type(v).__name__, str(v)[:120]) for k, v in ctx.globals.items()
        },
        
        # Perception context
        "perception_hints": {
            "entities": perception_output.get("entities", []),
            "result_requirement": perception_output.get("result_requirement", "")
        }
    }

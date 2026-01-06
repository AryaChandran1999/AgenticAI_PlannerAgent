# main.py (modified)

from utils.utils import log_step, log_error
import asyncio
import yaml
from dotenv import load_dotenv
from mcp_servers.multiMCP import MultiMCP
from agent.agent_loop3 import AgentLoop


BANNER = """
──────────────────────────────────────────────────────
🔸  Agentic Query Assistant  🔸
Type your question and press Enter.
Type 'exit' or 'quit' to leave.
──────────────────────────────────────────────────────
"""


async def interactive() -> None:
    log_step(BANNER, symbol="")
    log_step('Loading MCP Servers...', symbol="📥")

    with open("config/mcp_server_config.yaml", "r") as f:
        profile = yaml.safe_load(f)
        mcp_servers_list = profile.get("mcp_servers", [])
        configs = list(mcp_servers_list)

    multi_mcp = MultiMCP(server_configs=configs)
    await multi_mcp.initialize()

    # NEW: Add planning_prompt path
    loop = AgentLoop(
        perception_prompt="prompts/perception_prompt.txt",
        decision_prompt="prompts/decision_prompt.txt",
        browser_decision_prompt="prompts/browser_decision_prompt.txt",
        summarizer_prompt="prompts/summarizer_prompt.txt",
        planning_prompt="prompts/planning_prompt.txt",  # NEW
        multi_mcp=multi_mcp,
        strategy="exploratory"
    )

    try:
        while True:
            print("\n\n")
            query = input("📝  You: ").strip()
            if query.lower() in {"exit", "quit"}:
                log_step("Goodbye!", symbol="👋")
                break

            try:
                response = await loop.run(query)  # Pass only current query
                log_step("Agent Resting now", symbol="😴")
            except Exception as e:
                if "Unknown SSE event" in str(e):
                    pass
                else:
                    log_error("Agent failed", e)

            follow = input("Continue? (press Enter) or type 'exit': ").strip()
            if follow.lower() in {"exit", "quit"}:
                log_step("Goodbye!", symbol="👋")
                break
    finally:
        await multi_mcp.shutdown()


if __name__ == "__main__":
    load_dotenv()
    asyncio.run(interactive())

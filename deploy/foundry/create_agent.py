# SPDX-License-Identifier: Apache-2.0
"""Create (or add a version of) a Microsoft Foundry agent that uses the Niyamic-ai MCP server.

    pip install -e ".[azure]"
    az login            # or a managed identity / service principal for DefaultAzureCredential
    python deploy/foundry/create_agent.py \
        --endpoint https://<resource>.services.ai.azure.com/api/projects/<project> \
        --model <model-deployment-name> \
        --server-url https://niyamic-ai.<your-domain>/mcp \
        --connection <project-connection-id-holding-the-niyamic-ai-auth>

The agent can call the Niyamic-ai MCP server only. State-changing tools that start work or change
what is approved (niyamic_ai_run, niyamic_ai_build_environment, niyamic_ai_approve_odd) need a
human to approve every call in Foundry. The MATLAB MCP server is never given to the agent:
Niyamic-ai calls it from the VM.

Credentials: Azure sign-in comes from DefaultAzureCredential. The Niyamic-ai server's credential is
kept in a Foundry project connection (``--connection``), not in this script, its arguments,
or the agent definition.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

TOOLS = ["niyamic_ai_ontology_resolve", "niyamic_ai_author_odd", "niyamic_ai_validate",
         "niyamic_ai_approve_odd", "niyamic_ai_build_environment", "niyamic_ai_run",
         "niyamic_ai_job_status", "niyamic_ai_job_result", "niyamic_ai_test_report",
         "niyamic_ai_verify_report", "niyamic_ai_plan"]
NEEDS_APPROVAL = ["niyamic_ai_run", "niyamic_ai_build_environment", "niyamic_ai_approve_odd"]

INSTRUCTIONS = """\
You help engineers test control policies with Niyamic-ai. Follow docs/agent-playbook.md:
- Verdicts come only from niyamic_ai_job_result. Never state, round or reinterpret a verdict the
  tools did not return; a FAIL or INCONCLUSIVE is not a pass.
- You cannot approve ODDs. Ask a human to run `niyamic-ai approve ODD_ID` and give you the token.
- Run only policies listed in niyamic-ai://policies.
- Size runs with niyamic_ai_plan before niyamic_ai_run. Poll niyamic_ai_job_status; do not
  resubmit a job that is still running.
- Always cite the report digest, the failure-probability bounds, and the ODD the verdict holds
  in. Say that model constants marked as placeholders limit what the verdict means."""


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("--endpoint", required=True, help="Foundry project endpoint")
    p.add_argument("--model", required=True, help="model deployment name")
    p.add_argument("--server-url", required=True, help="the Niyamic-ai MCP server's HTTPS URL")
    p.add_argument("--connection", required=True,
                   help="project connection id that holds the Niyamic-ai server's auth")
    p.add_argument("--agent-name", default="niyamic-ai-evaluator")
    p.add_argument("--instructions-file", help="replace the built-in instructions")
    args = p.parse_args(argv)
    if not args.server_url.startswith("https://"):
        print("--server-url must be https://", file=sys.stderr)
        return 2

    from azure.ai.projects import AIProjectClient
    from azure.ai.projects.models import (
        MCPTool,
        MCPToolFilter,
        MCPToolRequireApproval,
        PromptAgentDefinition,
    )
    from azure.identity import DefaultAzureCredential

    instructions = (Path(args.instructions_file).read_text("utf-8")
                    if args.instructions_file else INSTRUCTIONS)
    tool = MCPTool(
        server_label="niyamic_ai",
        server_url=args.server_url,
        server_description="Niyamic-ai: statistical safety verdicts for control policies.",
        project_connection_id=args.connection,
        allowed_tools=TOOLS,
        require_approval=MCPToolRequireApproval(
            always=MCPToolFilter(tool_names=NEEDS_APPROVAL),
            never=MCPToolFilter(tool_names=[t for t in TOOLS if t not in NEEDS_APPROVAL]),
        ),
    )
    with AIProjectClient(endpoint=args.endpoint, credential=DefaultAzureCredential()) as client:
        agent = client.agents.create_version(
            agent_name=args.agent_name,
            definition=PromptAgentDefinition(model=args.model, instructions=instructions,
                                             tools=[tool]),
            description="Evaluates control policies with Niyamic-ai over MCP.",
        )
    print(f"Agent {agent.name} version {agent.version} created.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

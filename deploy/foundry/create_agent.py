# SPDX-License-Identifier: Apache-2.0
"""Create (or add a version of) a Microsoft Foundry agent that uses the Niyam MCP server.

    pip install -e ".[azure]"
    az login            # or a managed identity / service principal for DefaultAzureCredential
    python deploy/foundry/create_agent.py \
        --endpoint https://<resource>.services.ai.azure.com/api/projects/<project> \
        --model <model-deployment-name> \
        --server-url https://niyam.<your-domain>/mcp \
        --connection <project-connection-id-holding-the-niyam-auth>

The agent can call the Niyam MCP server only. State-changing tools that start work or change
what is approved (niyam_run, niyam_build_environment, niyam_approve_odd) need a human to
approve every call in Foundry. The MATLAB MCP server is never given to the agent: Niyam calls
it from the VM.

Credentials: Azure sign-in comes from DefaultAzureCredential. The Niyam server's credential is
kept in a Foundry project connection (``--connection``), not in this script, its arguments,
or the agent definition.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

TOOLS = ["niyam_ontology_resolve", "niyam_author_odd", "niyam_validate", "niyam_approve_odd",
         "niyam_build_environment", "niyam_run", "niyam_job_status", "niyam_job_result",
         "niyam_test_report", "niyam_verify_report", "niyam_plan"]
NEEDS_APPROVAL = ["niyam_run", "niyam_build_environment", "niyam_approve_odd"]

INSTRUCTIONS = """\
You help engineers test control policies with Niyam. Follow docs/agent-playbook.md:
- Verdicts come only from niyam_job_result. Never state, round or reinterpret a verdict the
  tools did not return; a FAIL or INCONCLUSIVE is not a pass.
- You cannot approve ODDs. Ask a human to run `niyam approve ODD_ID` and give you the token.
- Run only policies listed in niyam://policies.
- Size runs with niyam_plan before niyam_run. Poll niyam_job_status; do not resubmit a job
  that is still running.
- Always cite the report digest, the failure-probability bounds, and the ODD the verdict holds
  in. Say that model constants marked as placeholders limit what the verdict means."""


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("--endpoint", required=True, help="Foundry project endpoint")
    p.add_argument("--model", required=True, help="model deployment name")
    p.add_argument("--server-url", required=True, help="the Niyam MCP server's HTTPS URL")
    p.add_argument("--connection", required=True,
                   help="project connection id that holds the Niyam server's auth")
    p.add_argument("--agent-name", default="niyam-evaluator")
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
        server_label="niyam",
        server_url=args.server_url,
        server_description="Niyam: statistical safety verdicts for control policies.",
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
            description="Evaluates control policies with Niyam over MCP.",
        )
    print(f"Agent {agent.name} version {agent.version} created.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

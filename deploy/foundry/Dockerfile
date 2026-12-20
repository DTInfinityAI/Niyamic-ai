# The Niyamic-ai MCP server over streamable HTTP, for hosting option (b): Azure Container Apps
# with MATLAB on a separate VM. This image does not contain MATLAB. matlab_mcp runs go to the
# Niyamic-ai MATLAB worker on the VM (NIYAMIC_AI_MATLAB_WORKER, HTTPS, NIYAMIC_AI_WORKER_TOKEN), which talks
# to the MATLAB MCP server over stdio there. See deploy.md and containerapp.yaml.
#
#   docker build -f deploy/foundry/Dockerfile -t niyamic-ai-mcp .
#   docker run -p 127.0.0.1:8765:8765 -v $PWD/workspace:/workspace \
#     -e NIYAMIC_AI_MCP_TOKEN -e NIYAMIC_AI_APPROVAL_KEY -e NIYAMIC_AI_SIGNING_KEY niyamic-ai-mcp --auth token
FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
WORKDIR /opt/niyamic-ai
COPY pyproject.toml README.md LICENSE NOTICE ./
COPY niyamic_ai ./niyamic_ai
RUN pip install ".[mcp,sign]" && useradd --create-home --uid 10001 niyamic-ai \
    && mkdir /workspace && chown niyamic-ai /workspace
USER niyamic-ai
WORKDIR /workspace
EXPOSE 8765
# Secrets come from the environment (Container Apps secrets or Key Vault references), never
# from this file. Entra arguments are appended at run time, e.g.
#   --auth entra --entra-tenant <tenant> --entra-audience api://niyamic-ai --entra-role Niyamic-ai.Run
#   --public-url https://niyamic-ai.example.internal/mcp --allowed-host niyamic-ai.example.internal
ENTRYPOINT ["niyamic-ai-mcp", "--transport", "http", "--host", "0.0.0.0", "--port", "8765", \
            "--root", "/workspace"]
CMD ["--auth", "entra"]

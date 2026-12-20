# The Niyam MCP server over streamable HTTP, for hosting option (b): Azure Container Apps
# with MATLAB on a separate VM. This image does not contain MATLAB. matlab_mcp runs go to the
# Niyam MATLAB worker on the VM (NIYAM_MATLAB_WORKER, HTTPS, NIYAM_WORKER_TOKEN), which talks
# to the MATLAB MCP server over stdio there. See deploy.md and containerapp.yaml.
#
#   docker build -f deploy/foundry/Dockerfile -t niyam-mcp .
#   docker run -p 127.0.0.1:8765:8765 -v $PWD/workspace:/workspace \
#     -e NIYAM_MCP_TOKEN -e NIYAM_APPROVAL_KEY -e NIYAM_SIGNING_KEY niyam-mcp --auth token
FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
WORKDIR /opt/niyam
COPY pyproject.toml README.md LICENSE NOTICE ./
COPY niyam ./niyam
RUN pip install ".[mcp,sign]" && useradd --create-home --uid 10001 niyam \
    && mkdir /workspace && chown niyam /workspace
USER niyam
WORKDIR /workspace
EXPOSE 8765
# Secrets come from the environment (Container Apps secrets or Key Vault references), never
# from this file. Entra arguments are appended at run time, e.g.
#   --auth entra --entra-tenant <tenant> --entra-audience api://niyam --entra-role Niyam.Run
#   --public-url https://niyam.example.internal/mcp --allowed-host niyam.example.internal
ENTRYPOINT ["niyam-mcp", "--transport", "http", "--host", "0.0.0.0", "--port", "8765", \
            "--root", "/workspace"]
CMD ["--auth", "entra"]

# Optional Agent Framework Adapters

NEXUS supports optional smolagents and PydanticAI adapters.

Both frameworks are disabled by default in the example runtime configuration. Ollama remains the default provider.

Run an enabled framework explicitly through:
`AgentRuntime.run_framework(framework, nexus_agent, task, model)`

Security:
- Only permitted NEXUS safe tools are exposed.
- Tool calls use the existing NEXUS executor and role checks.
- Framework execution is bounded.
- Trading, publishing, mining, deletion, credential access and production model promotion are not granted.
- No unrestricted shell, filesystem, network or MCP access is provided.

Optional packages are listed in `requirements-agent-frameworks.txt` and are not installed with base requirements. No model downloads or remote services are started automatically.

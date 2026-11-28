# LiteLLM Provider Integration

LiteLLM is an optional provider inside the existing NEXUS AgentRuntime.
Ollama remains the default. LiteLLM is disabled unless explicitly enabled
in the runtime configuration.

The example configuration routes through the local Ollama endpoint using
`ollama_chat/qwen2.5:1.5b`. Change the model identifier and API base only
when intentionally configuring another LiteLLM-supported provider.

Set `provider` to `litellm` and `litellm.enabled` to `true` to select it.
If routing fails, the existing `fallback_to_ollama` setting controls whether
NEXUS falls back to Ollama. LiteLLM receives chat messages only; this adapter
does not expose NEXUS tools or grant external-action permissions.

Install the optional dependency separately from `requirements-litellm.txt`.
No package installation, model download, service startup, or account action
is performed by this integration patch.

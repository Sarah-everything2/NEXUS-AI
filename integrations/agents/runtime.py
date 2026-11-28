import inspect
import json
import os
from pathlib import Path


class AgentRuntime:
    def __init__(self, config_path=None, environ=None):
        self.environ = os.environ if environ is None else environ
        self.config_path = Path(config_path) if config_path else (
            Path(__file__).resolve().parents[2] / "config" / "agent_runtime.json"
        )
        self.config = {
            "provider": "ollama",
            "fallback_to_ollama": True,
            "openai": {
                "enabled": False,
                "model": "gpt-5-mini",
                "max_turns": 2
            },
            "litellm": {
                "enabled": False,
                "model": "ollama_chat/qwen2.5:1.5b",
                "api_base": "http://localhost:11434",
                "max_tokens": 512
            }
        }
        if self.config_path.exists():
            loaded = json.loads(self.config_path.read_text(encoding="utf-8"))
            if not isinstance(loaded, dict):
                raise ValueError("Agent Runtime config must be an object.")
            self.config.update({k:v for k,v in loaded.items() if k != "openai"})
            if isinstance(loaded.get("openai"), dict):
                self.config["openai"].update(loaded["openai"])
            if isinstance(loaded.get("litellm"), dict):
                self.config["litellm"].update(loaded["litellm"])

        if self.config["provider"] not in ("ollama", "openai", "huggingface", "litellm"):
            raise ValueError("Unsupported Agent Runtime provider.")
        litellm = self.config["litellm"]
        if not isinstance(litellm.get("enabled"), bool):
            raise ValueError("litellm.enabled must be true or false.")
        if not isinstance(litellm.get("model"), str) or not litellm["model"].strip():
            raise ValueError("litellm.model must be a non-empty string.")
        if not isinstance(litellm.get("max_tokens"), int) or isinstance(litellm.get("max_tokens"), bool) or not 1 <= litellm["max_tokens"] <= 8192:
            raise ValueError("litellm.max_tokens must be between 1 and 8192.")
        if litellm.get("api_base") is not None and not isinstance(litellm["api_base"], str):
            raise ValueError("litellm.api_base must be a string or null.")

        hf = self.config.get("huggingface", {})
        if not isinstance(hf, dict):
            raise ValueError("huggingface configuration must be an object.")
        self.config["huggingface"] = hf
        openai = self.config["openai"]
        if not isinstance(openai.get("enabled"), bool):
            raise ValueError("openai.enabled must be true or false.")
        if not isinstance(self.config.get("fallback_to_ollama"), bool):
            raise ValueError("fallback_to_ollama must be true or false.")
        if not isinstance(openai.get("model"), str) or not openai["model"].strip():
            raise ValueError("openai.model must be a non-empty string.")
        turns = openai["max_turns"]
        if not isinstance(turns, int) or isinstance(turns, bool) or not 1 <= turns <= 10:
            raise ValueError("max_turns must be between 1 and 10.")

    async def run_framework(self, framework, nexus_agent, task, model):
        """Explicitly run an enabled optional agent framework."""
        settings = self.config.get("frameworks", {})
        framework_config = settings.get(framework, {})
        if not isinstance(framework_config, dict) or framework_config.get("enabled") is not True:
            raise RuntimeError(f"{framework} framework is disabled.")
        from .framework_adapters import run_framework
        return await run_framework(framework, nexus_agent, task, model)

    async def generate(self, ollama_generate, messages):
        cfg = self.config
        if cfg["provider"] == "litellm":
            if cfg["litellm"].get("enabled") is not True:
                return await self._fallback(
                    ollama_generate, messages, "LiteLLM provider is disabled."
                )
            try:
                return await self._litellm(messages)
            except Exception as exc:
                return await self._fallback(
                    ollama_generate, messages,
                    f"LiteLLM runtime failed: {type(exc).__name__}: {exc}"
                )

        if cfg["provider"] == "huggingface":
            if cfg["huggingface"].get("enabled") is not True:
                return await self._fallback(
                    ollama_generate, messages, "Hugging Face provider is disabled."
                )
            try:
                from .huggingface_runtime import HuggingFaceRuntime
                runtime = HuggingFaceRuntime(
                    cfg["huggingface"], environ=self.environ
                )
                return await runtime.generate(messages)
            except Exception as exc:
                return await self._fallback(
                    ollama_generate, messages,
                    f"Hugging Face runtime failed: {type(exc).__name__}: {exc}"
                )

        if cfg["provider"] != "openai" or not cfg["openai"]["enabled"]:
            return await self._ollama(ollama_generate, messages)

        if not self.environ.get("OPENAI_API_KEY"):
            return await self._fallback(
                ollama_generate, messages, "OPENAI_API_KEY is missing."
            )

        try:
            return await self._openai(messages)
        except Exception as exc:
            return await self._fallback(
                ollama_generate, messages,
                f"OpenAI runtime failed: {type(exc).__name__}: {exc}"
            )

    async def _fallback(self, callback, messages, reason):
        if self.config.get("fallback_to_ollama", True):
            return await self._ollama(callback, messages)
        raise RuntimeError(reason)

    @staticmethod
    async def _ollama(callback, messages):
        result = callback(messages)
        return await result if inspect.isawaitable(result) else result


    async def _litellm(self, messages):
        """Route chat messages through optional LiteLLM without exposing NEXUS tools."""
        from litellm import acompletion

        if isinstance(messages, dict):
            message_items = [messages]
        elif isinstance(messages, list):
            message_items = messages
        else:
            message_items = [{"role": "user", "content": str(messages)}]

        safe_messages = []
        for item in message_items:
            if not isinstance(item, dict):
                continue
            role = item.get("role", "user")
            if role not in ("system", "developer", "user", "assistant"):
                continue
            content = item.get("content", "")
            if not isinstance(content, str):
                content = json.dumps(content, ensure_ascii=False)
            safe_messages.append({"role": role, "content": content})

        if not safe_messages:
            raise ValueError("LiteLLM requires at least one valid chat message.")

        cfg = self.config["litellm"]
        kwargs = {
            "model": cfg["model"],
            "messages": safe_messages,
            "max_tokens": cfg["max_tokens"],
        }
        if cfg.get("api_base"):
            kwargs["api_base"] = cfg["api_base"]

        response = await acompletion(**kwargs)
        choices = response.get("choices") if isinstance(response, dict) else response.choices
        if not choices:
            raise RuntimeError("LiteLLM returned no response choices.")
        message = choices[0].get("message") if isinstance(choices[0], dict) else choices[0].message
        content = message.get("content") if isinstance(message, dict) else message.content
        if not isinstance(content, str):
            raise RuntimeError("LiteLLM returned an invalid response.")
        return content

    async def _openai(self, messages):
        from agents import Agent, Runner

        system = []
        history = []
        if isinstance(messages, dict):
            message_items = [messages]
        elif isinstance(messages, list):
            message_items = messages
        else:
            message_items = [{"role": "user", "content": str(messages)}]

        for item in message_items:
            if not isinstance(item, dict):
                continue
            role = item.get("role", "user")
            content = item.get("content", "")
            if not isinstance(content, str):
                content = json.dumps(content, ensure_ascii=False)
            if role in ("system", "developer"):
                system.append(content)
            elif role in ("user", "assistant"):
                history.append({"role": role, "content": content})

        agent = Agent(
            name="NEXUS Assistant",
            instructions="\n\n".join(system) or "You are a helpful assistant.",
            model=self.config["openai"]["model"],
            tools=[]
        )
        result = await Runner.run(
            agent,
            input=history or "Hello.",
            max_turns=self.config["openai"]["max_turns"]
        )
        return str(result.final_output)

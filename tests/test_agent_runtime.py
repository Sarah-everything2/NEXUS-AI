import json
import tempfile
import unittest
from unittest.mock import AsyncMock, patch
from pathlib import Path

from integrations.agents import AgentRuntime


class AgentRuntimeTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name) / "agent_runtime.json"

    async def asyncTearDown(self):
        self.temp.cleanup()

    async def ollama(self, messages):
        return "ollama-response"

    async def test_default_uses_ollama(self):
        runtime = AgentRuntime(self.path, environ={})
        result = await runtime.generate(self.ollama, [{"role": "user", "content": "Hi"}])
        self.assertEqual(result, "ollama-response")

    async def test_openai_without_key_falls_back(self):
        self.path.write_text(json.dumps({
            "provider": "openai",
            "fallback_to_ollama": True,
            "openai": {"enabled": True, "max_turns": 2}
        }), encoding="utf-8")
        runtime = AgentRuntime(self.path, environ={})
        result = await runtime.generate(self.ollama, "Hi")
        self.assertEqual(result, "ollama-response")

    async def test_openai_without_key_can_fail_closed(self):
        self.path.write_text(json.dumps({
            "provider": "openai",
            "fallback_to_ollama": False,
            "openai": {"enabled": True, "max_turns": 2}
        }), encoding="utf-8")
        runtime = AgentRuntime(self.path, environ={})
        with self.assertRaises(RuntimeError):
            await runtime.generate(self.ollama, "Hi")


    async def test_framework_dispatch_rejects_disabled_framework(self):
        runtime = AgentRuntime(self.path, environ={})
        with self.assertRaisesRegex(RuntimeError, "pydanticai framework is disabled"):
            await runtime.run_framework("pydanticai", object(), "safe task")

    async def test_framework_dispatch_builds_configured_model(self):
        self.path.write_text(json.dumps({
            "litellm": {
                "enabled": False,
                "model": "ollama_chat/qwen2.5:1.5b",
                "api_base": "http://localhost:11434",
                "max_tokens": 512
            },
            "frameworks": {
                "pydanticai": {
                    "enabled": True,
                    "model": "ollama_chat/test-model",
                    "api_base": "http://127.0.0.1:11434"
                }
            }
        }), encoding="utf-8")
        runtime = AgentRuntime(self.path, environ={})
        agent, model = object(), object()

        with patch(
            "integrations.agents.framework_adapters.build_framework_model",
            return_value=model
        ) as build_model, patch(
            "integrations.agents.framework_adapters.run_framework",
            new=AsyncMock(return_value="framework-result")
        ) as dispatch:
            result = await runtime.run_framework("pydanticai", agent, "safe task")

        self.assertEqual(result, "framework-result")
        build_model.assert_called_once_with("pydanticai", {
            "enabled": False,
            "model": "ollama_chat/test-model",
            "api_base": "http://127.0.0.1:11434",
            "max_tokens": 512
        })
        dispatch.assert_awaited_once_with("pydanticai", agent, "safe task", model)

    async def test_framework_dispatch_uses_explicit_model(self):
        self.path.write_text(json.dumps({
            "frameworks": {"smolagents": {"enabled": True}}
        }), encoding="utf-8")
        runtime = AgentRuntime(self.path, environ={})
        agent, model = object(), object()

        with patch(
            "integrations.agents.framework_adapters.build_framework_model"
        ) as build_model, patch(
            "integrations.agents.framework_adapters.run_framework",
            new=AsyncMock(return_value="ok")
        ) as dispatch:
            result = await runtime.run_framework(
                "smolagents", agent, "safe task", model=model
            )

        self.assertEqual(result, "ok")
        build_model.assert_not_called()
        dispatch.assert_awaited_once_with("smolagents", agent, "safe task", model)


    async def test_framework_rejects_unknown_name(self):
        runtime = AgentRuntime(self.path, environ={})
        with self.assertRaisesRegex(ValueError, "Unsupported agent framework"):
            await runtime.run_framework("unknown", object(), "safe task")

    async def test_framework_rejects_invalid_task(self):
        self.path.write_text(json.dumps({
            "frameworks": {"pydanticai": {"enabled": True}}
        }), encoding="utf-8")
        runtime = AgentRuntime(self.path, environ={})
        with self.assertRaisesRegex(ValueError, "Framework task"):
            await runtime.run_framework("pydanticai", object(), " ")

    async def test_framework_rejects_non_object_configuration(self):
        self.path.write_text(json.dumps({"frameworks": []}), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "frameworks configuration"):
            AgentRuntime(self.path, environ={})

    async def test_framework_rejects_unknown_config_key(self):
        self.path.write_text(json.dumps({
            "frameworks": {"untrusted_framework": {"enabled": True}}
        }), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "Unsupported agent framework"):
            AgentRuntime(self.path, environ={})

    async def test_framework_rejects_malformed_entry(self):
        self.path.write_text(json.dumps({
            "frameworks": {"pydanticai": {"enabled": "yes"}}
        }), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "enabled must be true or false"):
            AgentRuntime(self.path, environ={})


if __name__ == "__main__":
    unittest.main()

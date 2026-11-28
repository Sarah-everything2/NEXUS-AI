import json
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import patch

from integrations.agents import AgentRuntime


class LiteLLMRuntimeTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name) / "agent_runtime.json"

    async def asyncTearDown(self):
        self.temp.cleanup()

    async def ollama(self, messages):
        return "ollama-fallback"

    def configure(self, fallback=True, enabled=True):
        self.path.write_text(json.dumps({
            "provider": "litellm",
            "fallback_to_ollama": fallback,
            "litellm": {
                "enabled": enabled,
                "model": "ollama_chat/qwen2.5:1.5b",
                "api_base": "http://localhost:11434",
                "max_tokens": 128
            }
        }), encoding="utf-8")

    async def test_disabled_litellm_falls_back(self):
        self.configure(enabled=False)
        runtime = AgentRuntime(self.path, environ={})
        result = await runtime.generate(self.ollama, "hello")
        self.assertEqual(result, "ollama-fallback")

    async def test_litellm_routes_messages(self):
        self.configure()
        captured = {}

        async def fake_completion(**kwargs):
            captured.update(kwargs)
            return {"choices": [{"message": {"content": "litellm-response"}}]}

        fake_module = types.ModuleType("litellm")
        fake_module.acompletion = fake_completion
        runtime = AgentRuntime(self.path, environ={})
        with patch.dict(sys.modules, {"litellm": fake_module}):
            result = await runtime.generate(
                self.ollama, [{"role": "user", "content": "hello"}]
            )

        self.assertEqual(result, "litellm-response")
        self.assertEqual(captured["model"], "ollama_chat/qwen2.5:1.5b")
        self.assertEqual(captured["max_tokens"], 128)

    async def test_litellm_failure_falls_back(self):
        self.configure()
        async def failing_completion(**kwargs):
            raise ConnectionError("offline")

        fake_module = types.ModuleType("litellm")
        fake_module.acompletion = failing_completion
        runtime = AgentRuntime(self.path, environ={})
        with patch.dict(sys.modules, {"litellm": fake_module}):
            result = await runtime.generate(self.ollama, "hello")
        self.assertEqual(result, "ollama-fallback")

    async def test_litellm_failure_can_fail_closed(self):
        self.configure(fallback=False)
        async def failing_completion(**kwargs):
            raise ConnectionError("offline")

        fake_module = types.ModuleType("litellm")
        fake_module.acompletion = failing_completion
        runtime = AgentRuntime(self.path, environ={})
        with patch.dict(sys.modules, {"litellm": fake_module}):
            with self.assertRaises(RuntimeError):
                await runtime.generate(self.ollama, "hello")


if __name__ == "__main__":
    unittest.main()

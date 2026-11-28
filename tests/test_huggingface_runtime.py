import unittest
from unittest.mock import patch

from integrations.agents.huggingface_runtime import HuggingFaceRuntime


class HuggingFaceRuntimeTests(unittest.TestCase):
    def test_prompt_formats_chat_messages(self):
        prompt = HuggingFaceRuntime._format_prompt([
            {"role": "system", "content": "Be accurate."},
            {"role": "user", "content": "Hello"},
        ])
        self.assertIn("SYSTEM: Be accurate.", prompt)
        self.assertIn("USER: Hello", prompt)

    def test_invalid_generation_limit_is_rejected(self):
        runtime = HuggingFaceRuntime({"model": "test", "max_new_tokens": 0})
        with patch.object(runtime, "_load_pipeline", return_value=lambda *a, **k: []):
            with self.assertRaises(ValueError):
                runtime.generate_sync("hello")

    def test_remote_code_is_never_enabled(self):
        runtime = HuggingFaceRuntime({
            "model": "test",
            "trust_remote_code": True,
        })
        with self.assertRaises(PermissionError):
            runtime._load_pipeline()


if __name__ == "__main__":
    unittest.main()

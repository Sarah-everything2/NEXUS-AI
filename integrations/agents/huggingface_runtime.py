"""Optional Hugging Face Transformers inference runtime."""
import asyncio
import os
from threading import RLock


class HuggingFaceRuntime:
    """Lazy-loading text-generation runtime.

    Model downloads are disabled by default. Enable them explicitly
    in the Agent Runtime configuration before using remote models.
    """

    def __init__(self, config=None, environ=None):
        self.config = config or {}
        self.environ = os.environ if environ is None else environ
        self._pipeline = None
        self._lock = RLock()

    def _load_pipeline(self):
        with self._lock:
            if self._pipeline is not None:
                return self._pipeline

            model = self.config.get("model")
            if not isinstance(model, str) or not model.strip():
                raise ValueError("A Hugging Face model ID or local path is required.")

            allow_download = self.config.get("allow_downloads", False)
            if not isinstance(allow_download, bool):
                raise ValueError("huggingface.allow_downloads must be boolean.")

            trust_remote_code = self.config.get("trust_remote_code", False)
            if trust_remote_code is not False:
                raise PermissionError("trust_remote_code is disabled by default.")

            device = self.config.get("device", "auto")
            if device not in ("auto", "cpu", "cuda"):
                raise ValueError("Hugging Face device must be auto, cpu, or cuda.")

            try:
                import torch
                from transformers import pipeline
            except ImportError as exc:
                raise RuntimeError(
                    "Hugging Face support requires requirements-huggingface.txt."
                ) from exc

            if device == "auto":
                selected_device = 0 if torch.cuda.is_available() else -1
            elif device == "cuda":
                if not torch.cuda.is_available():
                    raise RuntimeError("CUDA was requested but is unavailable.")
                selected_device = 0
            else:
                selected_device = -1

            token = self.environ.get("HF_TOKEN") or self.environ.get(
                "HUGGINGFACE_HUB_TOKEN"
            )

            self._pipeline = pipeline(
                "text-generation",
                model=model,
                token=token,
                device=selected_device,
                local_files_only=not allow_download,
                trust_remote_code=False,
            )
            return self._pipeline

    @staticmethod
    def _format_prompt(messages):
        if isinstance(messages, str):
            return messages
        if isinstance(messages, dict):
            messages = [messages]
        if not isinstance(messages, list):
            return str(messages)

        parts = []
        for item in messages:
            if not isinstance(item, dict):
                continue
            role = item.get("role", "user")
            content = item.get("content", "")
            if not isinstance(content, str):
                content = str(content)
            if role in ("system", "developer", "user", "assistant"):
                parts.append(f"{role.upper()}: {content}")
        return "\\n".join(parts)

    def generate_sync(self, messages):
        generator = self._load_pipeline()
        prompt = self._format_prompt(messages)

        max_new_tokens = self.config.get("max_new_tokens", 512)
        if (
            not isinstance(max_new_tokens, int)
            or isinstance(max_new_tokens, bool)
            or not 1 <= max_new_tokens <= 8192
        ):
            raise ValueError("max_new_tokens must be between 1 and 8192.")

        output = generator(
            prompt,
            max_new_tokens=max_new_tokens,
            do_sample=bool(self.config.get("do_sample", False)),
            return_full_text=False,
        )

        if not isinstance(output, list) or not output:
            raise RuntimeError("Hugging Face returned an invalid generation result.")

        generated = output[0].get("generated_text")
        if not isinstance(generated, str):
            raise RuntimeError("Hugging Face returned no generated text.")
        return generated.strip()

    async def generate(self, messages):
        return await asyncio.to_thread(self.generate_sync, messages)

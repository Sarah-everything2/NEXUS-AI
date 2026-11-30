from pathlib import Path

root = Path(r"C:\NEXUS-AI")

# 1. Tighten the ComfyUI API check: no redirects, local host only.
manager_path = root / "integrations" / "media_generation" / "comfyui_manager.py"
manager = manager_path.read_text(encoding="utf-8-sig")

manager = manager.replace(
    "import json\nimport subprocess",
    "import http.client\nimport json\nimport subprocess",
)

manager = manager.replace(
    "from urllib.error import URLError\nfrom urllib.request import Request, urlopen\n",
    "",
)

start = manager.index("def _api_check(config):")
end = manager.index("\n\ndef comfyui_installation_status():", start)

new_api_check = '''def _api_check(config):
    connection = None

    try:
        connection = http.client.HTTPConnection(
            "127.0.0.1",
            config["port"],
            timeout=3,
        )
        connection.request(
            "GET",
            "/system_stats",
            headers={"Accept": "application/json"},
        )
        response = connection.getresponse()

        if response.status != 200:
            response.read(1024)
            return False, f"ComfyUI returned HTTP {response.status}; redirects are not followed."

        raw = response.read(1024 * 1024 + 1)

        if len(raw) > 1024 * 1024:
            return False, "ComfyUI status response exceeded the size limit."

        data = json.loads(raw.decode("utf-8"))

        if not isinstance(data, dict):
            return False, "ComfyUI returned an invalid status response."

        return True, data

    except (OSError, http.client.HTTPException, TimeoutError,
            json.JSONDecodeError, UnicodeDecodeError) as exc:
        return False, str(exc)[:300]

    finally:
        if connection is not None:
            connection.close()
'''

manager = manager[:start] + new_api_check + manager[end:]
manager_path.write_text(manager, encoding="utf-8")

# 2. Export the ComfyUI functions from the integration package.
init_path = root / "integrations" / "media_generation" / "__init__.py"

init_path.write_text('''"""NEXUS local-only video generation integration."""

from .engine import (
    local_video_engine_status,
    local_video_generate,
    local_video_job_status,
    local_video_list_jobs,
)

from .comfyui_manager import (
    comfyui_installation_status,
    comfyui_launch,
    comfyui_stop,
    comfyui_open_ui,
)

__all__ = [
    "local_video_engine_status",
    "local_video_generate",
    "local_video_job_status",
    "local_video_list_jobs",
    "comfyui_installation_status",
    "comfyui_launch",
    "comfyui_stop",
    "comfyui_open_ui",
]
''', encoding="utf-8")

# 3. Register the new controls without removing existing tools.
tools_path = root / "tools" / "manager.py"
tools = tools_path.read_text(encoding="utf-8-sig")

anchor = '''TOOLS.update({
    "local_video_engine_status": local_video_engine_status,
    "local_video_generate": local_video_generate,
    "local_video_job_status": local_video_job_status,
    "local_video_list_jobs": local_video_list_jobs,
})
'''

if "TOOLS[\"comfyui_installation_status\"]" not in tools:
    if anchor not in tools:
        raise RuntimeError("Could not find the expected existing video tool registration block.")

    addition = anchor + '''
# NEXUS local ComfyUI process controls
from integrations.media_generation import (
    comfyui_installation_status,
    comfyui_launch,
    comfyui_stop,
    comfyui_open_ui,
)

TOOLS.update({
    "comfyui_installation_status": comfyui_installation_status,
    "comfyui_launch": comfyui_launch,
    "comfyui_stop": comfyui_stop,
    "comfyui_open_ui": comfyui_open_ui,
})
'''
    tools = tools.replace(anchor, addition, 1)
    tools_path.write_text(tools, encoding="utf-8")

# 4. Create isolated safety tests. No real ComfyUI process is started.
test_path = root / "tests" / "test_comfyui_manager.py"

test_path.write_text(r'''
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from integrations.media_generation import comfyui_manager as cm


class ComfyUIManagerTests(unittest.TestCase):

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.config_path = Path(self.temp.name) / "comfyui.json"
        self.config = {
            "engine": "ComfyUI",
            "mode": "local",
            "host": "127.0.0.1",
            "port": 8188,
            "base_url": "http://127.0.0.1:8188",
            "install_path": "",
            "python_executable": "",
            "main_script": "",
            "allow_remote": False,
            "allow_cloud": False,
            "auto_start": False,
            "auto_download_models": False,
        }
        self.config_path.write_text(json.dumps(self.config), encoding="utf-8")
        self.config_patch = patch.object(cm, "CONFIG_FILE", self.config_path)
        self.config_patch.start()
        self.process_patch = patch.object(cm, "_PROCESS", None)
        self.process_patch.start()

    def tearDown(self):
        self.process_patch.stop()
        self.config_patch.stop()
        self.temp.cleanup()

    def test_local_configuration_is_accepted(self):
        self.assertEqual(cm._load_config()["host"], "127.0.0.1")

    def test_non_local_host_is_rejected(self):
        self.config["host"] = "0.0.0.0"
        self.config_path.write_text(json.dumps(self.config), encoding="utf-8")
        with self.assertRaises(RuntimeError):
            cm._load_config()

    def test_remote_access_must_be_disabled(self):
        self.config["allow_remote"] = True
        self.config_path.write_text(json.dumps(self.config), encoding="utf-8")
        with self.assertRaises(RuntimeError):
            cm._load_config()

    def test_cloud_generation_must_be_disabled(self):
        self.config["allow_cloud"] = True
        self.config_path.write_text(json.dumps(self.config), encoding="utf-8")
        with self.assertRaises(RuntimeError):
            cm._load_config()

    def test_invalid_port_is_rejected(self):
        self.config["port"] = True
        self.config_path.write_text(json.dumps(self.config), encoding="utf-8")
        with self.assertRaises(RuntimeError):
            cm._load_config()

    def test_base_url_must_match_port(self):
        self.config["base_url"] = "http://127.0.0.1:9999"
        self.config_path.write_text(json.dumps(self.config), encoding="utf-8")
        with self.assertRaises(RuntimeError):
            cm._load_config()

    def test_missing_installation_is_reported_without_launching(self):
        result = cm.comfyui_installation_status()
        self.assertTrue(result["configured"])
        self.assertFalse(result["running"])
        self.assertFalse(result["installation_valid"])

    def test_api_check_does_not_follow_redirects(self):
        response = Mock()
        response.status = 302
        response.read.return_value = b""

        connection = Mock()
        connection.getresponse.return_value = response

        with patch.object(cm.http.client, "HTTPConnection", return_value=connection):
            ok, details = cm._api_check(self.config)

        self.assertFalse(ok)
        self.assertIn("redirects are not followed", details)
        connection.request.assert_called_once()
        connection.close.assert_called_once()

    def test_stop_refuses_to_stop_unowned_process(self):
        result = cm.comfyui_stop()
        self.assertFalse(result["success"])
        self.assertEqual(result["status"], "NOT_OWNED")

    def test_launch_uses_loopback_and_no_shell(self):
        fake_root = Path(self.temp.name)
        fake_python = fake_root / "python.exe"
        fake_script = fake_root / "main.py"
        fake_python.touch()
        fake_script.touch()

        fake_process = Mock()
        fake_process.poll.return_value = None

        with patch.object(cm, "_api_check", return_value=(False, "offline")), \
             patch.object(cm, "_installation",
                          return_value=(fake_root, fake_python, fake_script)), \
             patch.object(cm.subprocess, "Popen", return_value=fake_process) as popen, \
             patch.object(cm.time, "sleep"):

            result = cm.comfyui_launch()

        self.assertTrue(result["success"])
        args, kwargs = popen.call_args
        self.assertIn("--listen", args[0])
        self.assertIn("127.0.0.1", args[0])
        self.assertIn("--port", args[0])
        self.assertFalse(kwargs["shell"])
        self.assertEqual(kwargs["cwd"], str(fake_root))


if __name__ == "__main__":
    unittest.main()
'''.lstrip(), encoding="utf-8")

print("ComfyUI integration patch applied.")
print("Updated:", manager_path)
print("Updated:", init_path)
print("Updated:", tools_path)
print("Created:", test_path)

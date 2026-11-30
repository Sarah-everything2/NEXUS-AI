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

    def test_wrong_engine_is_rejected(self):
        self.config["engine"] = "OtherEngine"
        self.config_path.write_text(json.dumps(self.config), encoding="utf-8")
        with self.assertRaises(RuntimeError):
            cm._load_config()

    def test_non_local_mode_is_rejected(self):
        self.config["mode"] = "cloud"
        self.config_path.write_text(json.dumps(self.config), encoding="utf-8")
        with self.assertRaises(RuntimeError):
            cm._load_config()

    def test_non_boolean_auto_start_is_rejected(self):
        self.config["auto_start"] = "false"
        self.config_path.write_text(json.dumps(self.config), encoding="utf-8")
        with self.assertRaises(RuntimeError):
            cm._load_config()

    def test_non_boolean_auto_download_is_rejected(self):
        self.config["auto_download_models"] = 1
        self.config_path.write_text(json.dumps(self.config), encoding="utf-8")
        with self.assertRaises(RuntimeError):
            cm._load_config()

    def test_invalid_launch_timeout_is_rejected(self):
        self.config["launch_timeout_seconds"] = True
        self.config_path.write_text(json.dumps(self.config), encoding="utf-8")
        with self.assertRaises(RuntimeError):
            cm._load_config()

    def test_relative_installation_path_is_rejected(self):
        config = dict(self.config)
        config["install_path"] = "ComfyUI"
        config["python_executable"] = "ComfyUI/python.exe"
        config["main_script"] = "ComfyUI/main.py"
        with self.assertRaises(RuntimeError):
            cm._installation(config)

    def test_non_string_installation_path_is_rejected(self):
        config = dict(self.config)
        config["install_path"] = 123
        with self.assertRaises(RuntimeError):
            cm._installation(config)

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
        self.assertEqual(result["status"], "NOT_INSTALLED")

    def test_status_reports_starting_for_owned_live_process(self):
        fake_process = Mock()
        fake_process.poll.return_value = None

        with patch.object(cm, "_api_check", return_value=(False, "offline")), \
             patch.object(cm, "_PROCESS", fake_process):
            result = cm.comfyui_installation_status()

        self.assertEqual(result["status"], "STARTING")
        self.assertFalse(result["running"])

    def test_status_reports_exited_owned_process(self):
        fake_process = Mock()
        fake_process.poll.return_value = 7

        with patch.object(cm, "_api_check", return_value=(False, "offline")), \
             patch.object(cm, "_PROCESS", fake_process):
            result = cm.comfyui_installation_status()

        self.assertEqual(result["status"], "EXITED")
        self.assertEqual(result["return_code"], 7)

    def test_status_reports_running_when_local_api_responds(self):
        with patch.object(cm, "_api_check", return_value=(True, {"system": {}})):
            result = cm.comfyui_installation_status()

        self.assertEqual(result["status"], "RUNNING")
        self.assertTrue(result["running"])

    def test_status_reports_stopped_for_valid_installation(self):
        fake_root = Path(self.temp.name)
        fake_python = fake_root / "python.exe"
        fake_script = fake_root / "main.py"
        fake_python.touch()
        fake_script.touch()

        self.config["install_path"] = str(fake_root)
        self.config["python_executable"] = str(fake_python)
        self.config["main_script"] = str(fake_script)
        self.config_path.write_text(json.dumps(self.config), encoding="utf-8")

        with patch.object(cm, "_api_check", return_value=(False, "offline")), \
             patch.object(
                 cm,
                 "_installation",
                 return_value=(fake_root, fake_python, fake_script),
             ):
            result = cm.comfyui_installation_status()

        self.assertEqual(result["status"], "STOPPED")
        self.assertTrue(result["installation_valid"])
        self.assertFalse(result["running"])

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

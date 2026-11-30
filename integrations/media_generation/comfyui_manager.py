"""Safe local ComfyUI installation and process manager for NEXUS-AI."""

import http.client
import json
import subprocess
import threading
import time
import webbrowser
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CONFIG_FILE = ROOT / "config" / "media_generation" / "comfyui.json"

_LOCK = threading.RLock()
_PROCESS = None


def _load_config():
    if not CONFIG_FILE.is_file():
        raise RuntimeError("ComfyUI configuration file is missing.")

    try:
        config = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise RuntimeError(f"Cannot read ComfyUI configuration: {exc}") from exc

    if not isinstance(config, dict):
        raise RuntimeError("ComfyUI configuration must be a JSON object.")

    if config.get("engine") != "ComfyUI":
        raise RuntimeError("The configured media engine must be ComfyUI.")

    if config.get("mode") != "local":
        raise RuntimeError("ComfyUI must use local mode.")

    if config.get("host") != "127.0.0.1":
        raise RuntimeError("ComfyUI must bind exclusively to 127.0.0.1.")

    if config.get("allow_remote") is not False:
        raise RuntimeError("Remote ComfyUI access must remain disabled.")

    if config.get("allow_cloud") is not False:
        raise RuntimeError("Cloud generation must remain disabled.")

    port = config.get("port")
    if isinstance(port, bool) or not isinstance(port, int) or not 1 <= port <= 65535:
        raise RuntimeError("ComfyUI port must be an integer from 1 to 65535.")

    expected_url = f"http://127.0.0.1:{port}"
    if config.get("base_url") != expected_url:
        raise RuntimeError("ComfyUI base_url does not match the local host and port.")

    for flag in ("auto_start", "auto_download_models"):
        if flag in config and not isinstance(config[flag], bool):
            raise RuntimeError(f"ComfyUI {flag} must be a boolean.")

    timeout = config.get("launch_timeout_seconds", 120)
    if (
        isinstance(timeout, bool)
        or not isinstance(timeout, int)
        or not 5 <= timeout <= 600
    ):
        raise RuntimeError(
            "ComfyUI launch_timeout_seconds must be an integer from 5 to 600."
        )

    return config


def _installation(config):
    path_keys = ("install_path", "python_executable", "main_script")
    raw_paths = {}

    for key in path_keys:
        value = config.get(key)

        if not isinstance(value, str) or not value.strip():
            raise RuntimeError(f"ComfyUI {key} has not been configured.")

        candidate = Path(value).expanduser()

        if not candidate.is_absolute():
            raise RuntimeError(f"ComfyUI {key} must be an absolute path.")

        raw_paths[key] = candidate

    try:
        root = raw_paths["install_path"].resolve(strict=True)
        python_path = raw_paths["python_executable"].resolve(strict=True)
        script_path = raw_paths["main_script"].resolve(strict=True)
    except (OSError, RuntimeError) as exc:
        raise RuntimeError(f"ComfyUI installation path is unavailable: {exc}") from exc

    if not root.is_dir():
        raise RuntimeError("ComfyUI install_path must be a directory.")

    if not python_path.is_file() or not script_path.is_file():
        raise RuntimeError("ComfyUI Python executable or main.py is missing.")

    if not python_path.is_relative_to(root) or not script_path.is_relative_to(root):
        raise RuntimeError("ComfyUI executable and main.py must be inside install_path.")

    return root, python_path, script_path


def _api_check(config):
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


def comfyui_installation_status():
    try:
        with _LOCK:
            config = _load_config()
            running, details = _api_check(config)

            result = {
                "engine": "ComfyUI",
                "configured": True,
                "running": running,
                "base_url": config["base_url"],
                "remote_access": False,
                "cloud_generation": False,
                "auto_start": config.get("auto_start") is True,
                "auto_download_models": config.get("auto_download_models") is True,
            }

            installation_keys = (
                "install_path",
                "python_executable",
                "main_script",
            )
            installation_configured = all(
                isinstance(config.get(key), str)
                and bool(config[key].strip())
                for key in installation_keys
            )

            try:
                root, python_path, script_path = _installation(config)
                result["installation_valid"] = True
                result["install_path"] = str(root)
                result["python_executable"] = str(python_path)
                result["main_script"] = str(script_path)
                installation_error = None
            except (OSError, RuntimeError) as exc:
                result["installation_valid"] = False
                result["installation_message"] = str(exc)
                installation_error = str(exc)

            if running:
                result["status"] = "RUNNING"
                result["api_status"] = details
                result["message"] = "ComfyUI is responding on the local endpoint."
                return result

            process = _PROCESS

            if process is not None:
                return_code = process.poll()

                if return_code is None:
                    result["status"] = "STARTING"
                    result["message"] = (
                        "NEXUS-AI launched ComfyUI; its API is not ready yet."
                    )
                else:
                    result["status"] = "EXITED"
                    result["return_code"] = return_code
                    result["message"] = (
                        "The ComfyUI process launched by NEXUS-AI has exited."
                    )
            elif not installation_configured:
                result["status"] = "NOT_INSTALLED"
                result["message"] = (
                    "ComfyUI installation paths have not been configured."
                )
            elif installation_error is not None:
                result["status"] = "INSTALLATION_INVALID"
                result["message"] = installation_error
            else:
                result["status"] = "STOPPED"
                result["message"] = (
                    "ComfyUI is installed but is not currently responding."
                )

            if not running:
                result["api_message"] = (
                    "ComfyUI is not responding on the configured local endpoint."
                )

            return result

    except Exception as exc:
        return {
            "engine": "ComfyUI",
            "configured": False,
            "running": False,
            "status": "CONFIG_ERROR",
            "remote_access": False,
            "cloud_generation": False,
            "error": str(exc)[:500],
        }


def comfyui_launch():
    global _PROCESS

    with _LOCK:
        config = _load_config()
        running, details = _api_check(config)

        if running:
            return {
                "success": True,
                "status": "ALREADY_RUNNING",
                "message": "ComfyUI is already responding locally.",
                "api_status": details,
            }

        root, python_path, script_path = _installation(config)

        if _PROCESS is not None and _PROCESS.poll() is None:
            return {
                "success": True,
                "status": "STARTING",
                "message": "The ComfyUI process started by NEXUS-AI is still running.",
            }

        command = [
            str(python_path),
            str(script_path),
            "--listen",
            "127.0.0.1",
            "--port",
            str(config["port"]),
        ]

        try:
            _PROCESS = subprocess.Popen(
                command,
                cwd=str(root),
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                shell=False,
                close_fds=True,
            )
        except OSError as exc:
            _PROCESS = None
            return {
                "success": False,
                "status": "LAUNCH_FAILED",
                "error": str(exc)[:500],
            }

        time.sleep(1)

        if _PROCESS.poll() is not None:
            code = _PROCESS.returncode
            _PROCESS = None
            return {
                "success": False,
                "status": "EXITED",
                "return_code": code,
                "message": "ComfyUI exited during startup. Check its installation and logs.",
            }

        return {
            "success": True,
            "status": "STARTING",
            "message": "ComfyUI was launched locally. Check status again after startup.",
            "base_url": config["base_url"],
        }


def comfyui_stop():
    global _PROCESS

    with _LOCK:
        if _PROCESS is None:
            return {
                "success": False,
                "status": "NOT_OWNED",
                "message": "NEXUS-AI has no tracked ComfyUI process to stop.",
            }

        process = _PROCESS

        if process.poll() is not None:
            _PROCESS = None
            return {
                "success": True,
                "status": "ALREADY_EXITED",
                "message": "The tracked ComfyUI process has already exited.",
            }

        try:
            process.terminate()
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=5)
        except OSError as exc:
            return {
                "success": False,
                "status": "STOP_FAILED",
                "error": str(exc)[:500],
            }

        _PROCESS = None

        return {
            "success": True,
            "status": "STOPPED",
            "message": "The ComfyUI process started by NEXUS-AI was stopped.",
        }


def comfyui_open_ui():
    try:
        config = _load_config()
        running, details = _api_check(config)

        if not running:
            return {
                "success": False,
                "status": "NOT_RUNNING",
                "message": "ComfyUI is not responding. Start it before opening the UI.",
            }

        opened = webbrowser.open(config["base_url"], new=2)

        return {
            "success": bool(opened),
            "status": "OPENED" if opened else "BROWSER_FAILED",
            "url": config["base_url"],
            "api_status": details,
        }

    except Exception as exc:
        return {
            "success": False,
            "status": "ERROR",
            "error": str(exc)[:500],
        }

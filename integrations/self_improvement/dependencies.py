from __future__ import annotations

import hashlib
import json
import platform
import subprocess
import sys

from pathlib import Path
from typing import Any


def capture_dependency_lock(
    output_dir: str | Path = "reports/dependency_locks",
) -> dict[str, Any]:
    """
    Capture an exact environment snapshot.

    Snapshots are specific to their OS and Python version.
    They are evidence for reproducing a CI environment, not a
    universal cross-platform requirements file.
    """

    directory = Path(output_dir)
    directory.mkdir(parents=True, exist_ok=True)

    result = subprocess.run(
        [sys.executable, "-m", "pip", "freeze", "--all"],
        capture_output=True,
        text=True,
        check=True,
    )

    packages = sorted(
        line.strip()
        for line in result.stdout.splitlines()
        if line.strip()
    )

    content = "\n".join(packages) + "\n"
    digest = hashlib.sha256(content.encode("utf-8")).hexdigest()

    os_name = platform.system().lower()
    py_version = f"{sys.version_info.major}{sys.version_info.minor}"

    filename = f"requirements-{os_name}-py{py_version}.lock"
    path = directory / filename

    path.write_text(content, encoding="utf-8")

    metadata = {
        "file": filename,
        "sha256": digest,
        "platform": platform.platform(),
        "python": sys.version,
        "package_count": len(packages),
    }

    metadata_path = path.with_suffix(".json")
    metadata_path.write_text(
        json.dumps(metadata, indent=2),
        encoding="utf-8",
    )

    return metadata

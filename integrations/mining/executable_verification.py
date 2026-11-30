"""Fail-closed SHA-256 verification for miner executables."""

import hashlib
import hmac
import os
import re
import stat
from pathlib import Path


# Deliberately empty until provenance and integrity reviews are complete.
APPROVED_EXECUTABLE_SHA256 = {
    "xmrig": frozenset(),
    "cpuminer-opt": frozenset(),
    "srbminer-multi": frozenset(),
}

_HASH_PATTERN = re.compile(r"^[0-9a-f]{64}$")


def _is_reparse_point(file_stat):
    """Detect Windows reparse points, including junctions."""
    attributes = getattr(file_stat, "st_file_attributes", 0)
    reparse_flag = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
    return bool(attributes & reparse_flag)


def _identity(file_stat):
    """Metadata used to detect replacement or modification during hashing."""
    return (
        file_stat.st_dev,
        file_stat.st_ino,
        file_stat.st_size,
        file_stat.st_mtime_ns,
    )


def _inspect_regular_file_without_links(candidate):
    """Inspect every path component without resolving links."""
    absolute = Path(os.path.abspath(os.fspath(candidate)))
    parts = absolute.parts

    if not parts:
        raise RuntimeError("Miner executable verification failed: invalid path.")

    current = Path(parts[0])
    final_stat = None

    for index, part in enumerate(parts[1:], start=1):
        current = current / part

        try:
            component_stat = current.lstat()
        except OSError as exc:
            raise RuntimeError(
                "Miner executable verification failed: cannot safely inspect "
                f"path component {current!s}."
            ) from exc

        if stat.S_ISLNK(component_stat.st_mode):
            raise RuntimeError(
                "Miner executable verification failed: symbolic links are not permitted."
            )

        if _is_reparse_point(component_stat):
            raise RuntimeError(
                "Miner executable verification failed: reparse points are not permitted."
            )

        if index == len(parts) - 1:
            final_stat = component_stat
        elif not stat.S_ISDIR(component_stat.st_mode):
            raise RuntimeError(
                "Miner executable verification failed: a parent path component is not a directory."
            )

    if final_stat is None or not stat.S_ISREG(final_stat.st_mode):
        raise RuntimeError(
            "Miner executable verification failed: target is not a regular file."
        )

    return absolute, final_stat


def verify_miner_executable(engine, executable):
    """Reject unapproved, malformed, linked, missing, or changing miner files."""
    if not isinstance(engine, str) or engine not in APPROVED_EXECUTABLE_SHA256:
        raise RuntimeError(
            "Miner executable verification failed: unknown engine."
        )

    approved = APPROVED_EXECUTABLE_SHA256[engine]
    if not isinstance(approved, frozenset):
        raise RuntimeError(
            "Miner executable verification failed: approval manifest is malformed."
        )

    if not approved:
        raise RuntimeError(
            f"Mining blocked: no executable has been approved for {engine}."
        )

    for digest in approved:
        if not isinstance(digest, str) or not _HASH_PATTERN.fullmatch(digest):
            raise RuntimeError(
                "Miner executable verification failed: approval manifest "
                "contains an invalid SHA-256."
            )

    try:
        candidate = Path(executable).expanduser()
        absolute, before = _inspect_regular_file_without_links(candidate)

        digest = hashlib.sha256()
        with absolute.open("rb") as handle:
            opened_stat = os.fstat(handle.fileno())

            if _identity(opened_stat) != _identity(before):
                raise RuntimeError(
                    "Miner executable verification failed: file changed before hashing."
                )

            for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                digest.update(chunk)

            after_open = os.fstat(handle.fileno())

        _, after_path = _inspect_regular_file_without_links(absolute)

        if (
            _identity(before) != _identity(after_open)
            or _identity(after_open) != _identity(after_path)
        ):
            raise RuntimeError(
                "Miner executable verification failed: file changed during verification."
            )

        actual = digest.hexdigest()

    except RuntimeError:
        raise
    except (OSError, TypeError, ValueError) as exc:
        raise RuntimeError(
            f"Miner executable verification failed: cannot safely inspect {executable!s}."
        ) from exc

    if not any(hmac.compare_digest(actual, item) for item in approved):
        raise RuntimeError(
            f"Mining blocked: SHA-256 for {engine} executable is not approved."
        )

    return actual

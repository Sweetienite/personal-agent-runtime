"""Opt-in dialogue snapshots in the private PAR data directory."""
import json
import os
import re
import secrets
import stat

from par.mcp.catalog import ArgumentProblem
from par.mcp.protocol import decode

LIMIT = 384 * 1024


def snapshot(root, token=None, *, save=None, delete=False):
    if save is not None:
        token = secrets.token_hex(16)
    if not isinstance(token, str) or not re.fullmatch("[a-f0-9]{32}", token):
        raise ArgumentProblem("Invalid snapshot id")
    path = root / ("dialogue-" + token + ".json")
    if save is not None:
        raw = json.dumps(save, ensure_ascii=False).encode()
        if len(raw) > LIMIT:
            raise ArgumentProblem("Transcript exceeds snapshot size limit")
        with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as f:
            f.write(raw)
        return token
    try:
        with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as f:
            meta = os.fstat(f.fileno())
            if (not stat.S_ISREG(meta.st_mode) or meta.st_nlink != 1 or meta.st_uid != os.getuid()
                    or meta.st_mode & 0o077 or meta.st_size > LIMIT):
                raise ArgumentProblem("Unsafe snapshot")
            if delete:
                path.unlink()
                return None
            return decode(f.read(LIMIT + 1))
    except (OSError, ValueError):
        raise ArgumentProblem("Snapshot unavailable or malformed") from None

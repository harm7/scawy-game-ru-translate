"""Atomically replace a file while keeping its permissions."""

import os
from pathlib import Path
import stat
import tempfile


def replace(path, content):
    mode = stat.S_IMODE(path.stat().st_mode) if path.exists() else 0o644
    with tempfile.NamedTemporaryFile(dir=path.parent, prefix='.scawy-', delete=False) as stream:
        temp = Path(stream.name)
        try:
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
            stream.close()
            temp.chmod(mode)
            os.replace(temp, path)
        finally:
            stream.close()
            temp.unlink(missing_ok=True)

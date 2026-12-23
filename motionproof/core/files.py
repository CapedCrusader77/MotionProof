"""Files that are replaced whole: a reader never sees half of one, a crash never loses one."""

from __future__ import annotations

import os
import time
import uuid
from pathlib import Path


def write_atomic(path: str | Path, text: str) -> Path:
    """Write ``text`` next to ``path`` and move it into place in one step.

    Until the move the old file stays complete; after it the new one is. On Windows the move is
    refused while another thread has the old file open for reading, which lasts milliseconds, so
    it is tried again for up to two seconds.
    """
    target = Path(path)
    work = target.with_name(f".{target.name}.{uuid.uuid4().hex[:8]}.tmp")
    try:
        with work.open("w", encoding="utf-8", newline="") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        for attempt in range(40):
            try:
                os.replace(work, target)
                break
            except PermissionError:
                if attempt == 39:
                    raise
                time.sleep(0.05)
    finally:
        work.unlink(missing_ok=True)
    return target

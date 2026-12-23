"""Nonblocking directory locks shared by project and Box operations."""

import fcntl
import os
from contextlib import contextmanager
from pathlib import Path


@contextmanager
def directory_lock(root: Path, message: str):
    from kitflow.catalog import KitFlowError

    descriptor = os.open(root, os.O_RDONLY)
    try:
        try:
            fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as error:
            raise KitFlowError(message) from error
        yield
    finally:
        os.close(descriptor)

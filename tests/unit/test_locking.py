from __future__ import annotations

import pytest

from goes_service.core.errors import LockError
from goes_service.core.locking import ProcessLock


def test_lock_exclusive(tmp_path):
    path = tmp_path / "x.lock"
    with ProcessLock(path):
        with pytest.raises(LockError):
            with ProcessLock(path):
                pass
    with ProcessLock(path):
        pass


def test_lock_supports_bounded_wait_timeout(tmp_path):
    path = tmp_path / "wait.lock"
    with ProcessLock(path):
        with pytest.raises(LockError, match="tras esperar"):
            with ProcessLock(path, timeout=0.05):
                pass


def test_existing_empty_lock_file_is_reusable_when_not_locked(tmp_path):
    path = tmp_path / "old.lock"
    path.touch()

    with ProcessLock(path):
        assert path.exists()

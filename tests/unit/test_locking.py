import pytest
from goes_service.core.locking import ProcessLock
from goes_service.core.errors import LockError

def test_lock_exclusive(tmp_path):
    p=tmp_path/'x.lock'
    with ProcessLock(p):
        with pytest.raises(LockError):
            with ProcessLock(p): pass
    with ProcessLock(p):
        pass

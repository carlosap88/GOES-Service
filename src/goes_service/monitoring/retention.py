from pathlib import Path
from datetime import datetime, timezone, timedelta

def remove_older_than(root: Path, age: timedelta, *, dry_run=False):
    now=datetime.now(timezone.utc).timestamp(); removed=[]
    if not root.exists(): return removed
    for p in root.rglob('*'):
        if p.is_file() and now-p.stat().st_mtime > age.total_seconds():
            removed.append(p)
            if not dry_run: p.unlink(missing_ok=True)
    return removed

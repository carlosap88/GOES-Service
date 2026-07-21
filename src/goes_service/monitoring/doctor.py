from __future__ import annotations
from dataclasses import dataclass
from pathlib import Path
import shutil, sqlite3
from goes_service.core.config import Settings

@dataclass(frozen=True)
class Check:
    name: str; ok: bool; detail: str

def run_doctor(settings: Settings):
    checks=[]
    for n in ('input','output','cache','temp','state','logs','assets'):
        p=settings.path(n); p.mkdir(parents=True,exist_ok=True); checks.append(Check(f'path:{n}',p.is_dir() and p.exists(),str(p)))
    checks.append(Check('python',True,shutil.which('python') or 'python actual'))
    try:
        settings.database.parent.mkdir(parents=True,exist_ok=True); c=sqlite3.connect(settings.database); c.execute('select 1'); c.close(); checks.append(Check('sqlite',True,str(settings.database)))
    except Exception as exc: checks.append(Check('sqlite',False,str(exc)))
    for name,cfg in settings.section('products').items():
        if cfg.get('enabled') and cfg.get('plugin')=='legacy_subprocess':
            cmd=cfg.get('command',[]); script=Path(cmd[-1]) if cmd else Path('')
            if not script.is_absolute(): script=settings.source.parent.parent/script
            checks.append(Check(f'product:{name}',script.exists(),str(script)))
    return checks

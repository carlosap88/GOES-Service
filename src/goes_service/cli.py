from __future__ import annotations
import argparse, json, sys
from pathlib import Path
from datetime import timedelta
from goes_service import __version__
from goes_service.core.config import load_settings
from goes_service.core.logging import configure_logging
from goes_service.core.locking import ProcessLock
from goes_service.application.container import build_container
from goes_service.application.orchestrator import Orchestrator
from goes_service.monitoring.doctor import run_doctor
from goes_service.monitoring.status import status_payload
from goes_service.monitoring.retention import remove_older_than

DEFAULT_CONFIG='config/settings.yaml'

def parser():
    p=argparse.ArgumentParser(prog='goes-service'); p.add_argument('--config',default=DEFAULT_CONFIG)
    sub=p.add_subparsers(dest='command',required=True)
    for name in ('run','discover','process','clean'):
        q=sub.add_parser(name); q.add_argument('--dry-run',action='store_true')
        if name == 'run':
            q.add_argument('--skip-download',action='store_true')
            q.add_argument(
                '--latest',
                action='store_true',
                help='procesa únicamente el escaneo más reciente disponible',
            )
        if name == 'process':
            q.add_argument('--limit',type=int,default=100)
            q.add_argument(
                '--latest',
                action='store_true',
                help='procesa únicamente el escaneo pendiente más reciente',
            )
    sub.add_parser('doctor'); sub.add_parser('status'); sub.add_parser('products'); sub.add_parser('config-check'); sub.add_parser('version'); sub.add_parser('recover')
    return p

def main(argv=None):
    args=parser().parse_args(argv)
    if args.command=='version': print(__version__); return 0
    s=load_settings(args.config); configure_logging(s.path('logs'),str(s.section('service').get('log_level','INFO'))); c=build_container(s)
    if args.command=='config-check': print('Configuración válida:',s.source); return 0
    if args.command=='doctor':
        checks=run_doctor(s)
        for x in checks: print(('OK  ' if x.ok else 'FAIL'),x.name,'-',x.detail)
        return 0 if all(x.ok for x in checks) else 2
    if args.command=='status': print(json.dumps(status_payload(c),indent=2,default=str)); return 0
    if args.command=='products':
        for n,cfg in s.section('products').items(): print(f"{n}: {'enabled' if cfg.get('enabled') else 'disabled'} [{cfg.get('plugin')}]")
        return 0
    lock_value=s.section('service').get('lock_file','./runtime/goes-service.lock'); lock=Path(lock_value)
    if not lock.is_absolute(): lock=s.source.parent.parent/lock
    with ProcessLock(lock):
        if args.command=='run':
            c.scans.latest_only = args.latest
            Orchestrator(c).run(dry_run=args.dry_run,skip_download=args.skip_download)
            return 0
        if args.command=='discover': print(len(c.discovery_service.execute(persist=True))); return 0
        if args.command=='process':
            c.scans.latest_only = args.latest
            limit = 1 if args.latest else args.limit
            print(len(c.processing_service.execute(dry_run=args.dry_run,limit=limit)))
            return 0
        if args.command=='recover':
            print('Use workflow.stale_processing_minutes; recuperación automática prevista en timer.'); return 0
        if args.command=='clean':
            r=s.section('retention'); removed=[]
            removed+=remove_older_than(s.path('temp'),timedelta(hours=int(r.get('temp_hours',24))),dry_run=args.dry_run)
            removed+=remove_older_than(s.path('logs'),timedelta(days=int(r.get('logs_days',30))),dry_run=args.dry_run)
            print('\n'.join(map(str,removed)) or 'Nada que eliminar'); return 0
    return 0

if __name__=='__main__': raise SystemExit(main())
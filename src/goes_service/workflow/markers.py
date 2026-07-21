from pathlib import Path
from goes_service.core.atomic import atomic_write_text

class MarkerStore:
    def __init__(self,state_dir: Path): self.state_dir=state_dir
    def set(self,scan_id: str,state: str,message: str=''):
        folder=self.state_dir/state.upper(); folder.mkdir(parents=True,exist_ok=True)
        for other in ('READY','PROCESSING','DONE','ERROR'):
            if other != state.upper(): (self.state_dir/other/f'{scan_id}.state').unlink(missing_ok=True)
        atomic_write_text(folder/f'{scan_id}.state',message)

class NoopProvider:
    def fetch(self, *, dry_run=False):
        return None

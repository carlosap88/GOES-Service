from datetime import datetime, timezone

def utcnow():
    return datetime.now(timezone.utc)

def iso_now():
    return utcnow().isoformat()

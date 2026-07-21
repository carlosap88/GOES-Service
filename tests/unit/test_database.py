from goes_service.infrastructure.database import Database

def test_database_initializes(tmp_path):
    db=Database(tmp_path/'db.sqlite3'); db.initialize()
    with db.connect() as c:
        assert c.execute("select count(*) from scans").fetchone()[0] == 0

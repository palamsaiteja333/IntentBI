"""Read-only SQLite access. Execute constructed SQLAlchemy Select objects only."""
import sqlite3
from time import monotonic
from sqlalchemy.exc import DBAPIError
from pathlib import Path
from sqlalchemy import create_engine,event
from sqlalchemy.sql import Select

def open_readonly(path):
    path=Path(path).resolve(strict=True)
    uri=path.as_uri()+"?mode=ro"
    def connect():
        return sqlite3.connect(uri,uri=True,timeout=5)
    engine=create_engine("sqlite://",creator=connect)
    @event.listens_for(engine,"connect")
    def configure(dbapi,_):
        dbapi.execute("PRAGMA query_only=ON")
    return engine

class ExecutionLimitError(ValueError):
    pass

def read(engine,statement,bindings,max_rows=5000,timeout_seconds=2):
    if not isinstance(statement,Select):
        raise ValueError("Only constructed read statements permitted")
    with engine.connect() as connection:
        dbapi=connection.connection.driver_connection
        deadline=monotonic()+timeout_seconds
        dbapi.set_progress_handler(lambda: int(monotonic()>=deadline),1000)
        try:
            cursor=connection.execute(statement,bindings)
            result=cursor.mappings().fetchmany(max_rows+1)
            if len(result)>max_rows:
                raise ExecutionLimitError("Result size limit exceeded. Narrow the question.")
            return [dict(row) for row in result]
        except DBAPIError as exc:
            if getattr(exc.orig,"sqlite_errorcode",None)==sqlite3.SQLITE_INTERRUPT:
                raise ExecutionLimitError("Query time limit exceeded. Narrow the question.") from None
            raise
        finally:
            dbapi.set_progress_handler(None,0)

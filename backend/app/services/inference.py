from contextlib import contextmanager
from threading import BoundedSemaphore
from time import monotonic, sleep

from sqlalchemy import create_engine, text
from sqlalchemy.pool import NullPool

from app.database import database_url

_WAITERS = BoundedSemaphore(3)
_ACQUIRE = text("SELECT pg_try_advisory_lock(574203, 6)")
_RELEASE = text("SELECT pg_advisory_unlock(574203, 6)")


class InferenceBusy(RuntimeError):
    pass


class InferenceCancelled(RuntimeError):
    pass


def coordination_engine(settings):
    url = database_url(settings)
    if url.port == 6543 and url.host.endswith(".pooler.supabase.com"):
        raise ValueError("Shared inference requires a session-mode PostgreSQL connection.")
    return create_engine(url, poolclass=NullPool, isolation_level="AUTOCOMMIT",
                         connect_args={"connect_timeout": 5}, hide_parameters=True)


@contextmanager
def inference_slot(engine, seconds, cancelled=lambda: False):
    start = monotonic()
    if not _WAITERS.acquire(blocking=False):
        raise InferenceBusy("The assistant is busy. Try again shortly.")
    try:
        with engine.connect() as connection:
            connection.execute(text("SET statement_timeout = '5s'"))
            while True:
                if cancelled():
                    raise InferenceCancelled()
                if monotonic() - start >= seconds:
                    raise InferenceBusy("The AI model is busy processing another request. Try again shortly.")
                if connection.execute(_ACQUIRE).scalar_one():
                    break
                sleep(0.12)
            try:
                yield monotonic() - start
            finally:
                # This dedicated, unpooled session also releases the lock if the process exits.
                connection.execute(_RELEASE)
    finally:
        _WAITERS.release()

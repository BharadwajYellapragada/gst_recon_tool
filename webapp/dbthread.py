"""
The single worker thread every db.py call runs on (see webapp/api.py's
module docstring for why): app/db.py's sqlite3 connection only works from the
thread that opened it. Shared by api.py and workflow.py.
"""
import functools
from concurrent.futures import ThreadPoolExecutor

_DB_EXECUTOR = ThreadPoolExecutor(max_workers=1, thread_name_prefix="db-worker")


def run_db(fn, *args, **kwargs):
    """Runs fn on the db-worker thread and waits for its result."""
    return _DB_EXECUTOR.submit(fn, *args, **kwargs).result()


def _threaded(method):
    """Marshals a method call onto the shared db-worker thread."""
    @functools.wraps(method)
    def wrapper(self, *args, **kwargs):
        return _DB_EXECUTOR.submit(method, self, *args, **kwargs).result()
    return wrapper

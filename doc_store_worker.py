"""The document store's worker (ADR-193): `python doc_store_worker.py`, its own process beside the
web app (the compose service `worker`). It does nothing while
DOCUMENT_STORE_ENABLED is off, and exits cleanly for a planned restart: run it with
Restart=always (systemd) or restart: unless-stopped (compose).
"""
import pyodbc

# Before anything connects: a long-running process leaks connections with ODBC pooling on
# The setting only takes effect before the first connection.
pyodbc.pooling = False

import logging  # noqa: E402
import os  # noqa: E402
import sys  # noqa: E402

from app import create_app  # noqa: E402
from app.services.doc_store_worker import Worker  # noqa: E402


def main() -> int:
    app = create_app(os.environ.get('FLASK_ENV', 'production'))
    if not app.logger.handlers:
        logging.basicConfig(level=logging.INFO)
    app.logger.setLevel(logging.INFO)
    Worker(app).run()
    return 0


if __name__ == '__main__':
    sys.exit(main())

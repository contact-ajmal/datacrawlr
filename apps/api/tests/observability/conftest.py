"""Re-export the API test fixtures so observability tests can share them.

Pytest scopes conftest fixtures to the directory they live in, so the
``client`` + ``stub_session`` + ``stub_search_client`` fixtures from
``tests/api/conftest.py`` aren't visible here without an explicit
re-export. We just import the fixture functions; pytest picks them up
the same way it would if they were defined locally.
"""

from __future__ import annotations

from tests.api.conftest import (  # noqa: F401
    StubSession,
    client,
    make_row,
    stub_search_client,
    stub_session,
)

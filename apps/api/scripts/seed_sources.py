"""Thin runner for the seed-sources flow.

Delegates to :mod:`datacrawlr.seed` so the same code is reachable from
``python -m scripts.seed_sources`` and from the ``datacrawlr seed-sources``
CLI subcommand.
"""

from __future__ import annotations

from datacrawlr.seed import run

if __name__ == "__main__":  # pragma: no cover
    run()

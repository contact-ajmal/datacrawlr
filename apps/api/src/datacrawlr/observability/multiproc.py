"""Prometheus multi-process helpers.

The API server, Celery workers, and short-lived CLI invocations all
emit metrics through ``datacrawlr.observability.metrics``. In a
single-process world that's fine — each importer increments a
module-level counter in its own memory and a single ``/metrics``
handler dumps the default registry.

Once Celery enters the picture this falls apart: a worker process
increments its in-memory counter, finishes, and that increment is
lost to the API's ``/metrics`` scraper. Same story for the CLI.

``prometheus_client`` ships a multi-process mode for exactly this: when
``PROMETHEUS_MULTIPROC_DIR`` points to a writable directory, every
process writes its samples to an mmap file in that dir, and the
scrape-time aggregator (:class:`MultiProcessCollector`) sums them
back together. We turn it on in docker-compose by mounting a shared
volume into the api/worker/beat services; local ``uv run`` workflows
that don't set the env var stay on the default single-process path.

Two gotchas this module papers over:

    * **Gauges need a mode** — see :data:`metrics.datasets_total`.
    * **Worker children must clean up** — the per-PID mmap file
      lingers until ``mark_process_dead`` is called, so the Celery
      ``worker_process_shutdown`` signal hooks into :func:`mark_dead`.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from datacrawlr.utils.logger import get_logger

log = get_logger(__name__)

_ENV_VAR = "PROMETHEUS_MULTIPROC_DIR"


def multiproc_dir() -> Path | None:
    """Resolved multiproc directory, or ``None`` when single-process mode."""
    raw = os.environ.get(_ENV_VAR)
    return Path(raw) if raw else None


def init_multiproc_dir() -> Path | None:
    """Create the dir if missing.

    We intentionally *do not* wipe stale ``.db`` files on boot — when
    the API restarts but worker processes survive (or vice-versa),
    deleting their counters would zero out live series. Stale files
    from dead PIDs are pruned via :func:`mark_dead` on worker exit.
    """
    target = multiproc_dir()
    if target is None:
        return None
    try:
        target.mkdir(parents=True, exist_ok=True)
    except OSError as exc:  # pragma: no cover — perms/IO failure
        log.warning("multiproc_dir_init_failed", path=str(target), error=str(exc))
        return None
    return target


def build_registry() -> Any:
    """Return the registry the ``/metrics`` handler should serialise.

    In multiproc mode we hand back a fresh ``CollectorRegistry`` wired
    to a ``MultiProcessCollector`` so the scrape sees the union of all
    process samples. In single-process mode we use the default
    registry that the module-level counters already write to.
    """
    from prometheus_client import REGISTRY, CollectorRegistry
    from prometheus_client import multiprocess as _mp

    if multiproc_dir() is None:
        return REGISTRY
    registry = CollectorRegistry()
    _mp.MultiProcessCollector(registry)
    return registry


def mark_dead(pid: int) -> None:
    """Clean up a worker's mmap files at process exit."""
    if multiproc_dir() is None:
        return
    try:
        from prometheus_client import multiprocess as _mp

        _mp.mark_process_dead(pid)
    except Exception as exc:  # pragma: no cover — cleanup is best-effort
        log.warning("multiproc_mark_dead_failed", pid=pid, error=str(exc))


__all__ = ["build_registry", "init_multiproc_dir", "mark_dead", "multiproc_dir"]

"""Ops webhook notifier for source-health transitions.

POSTs a small JSON payload to ``settings.ops_webhook_url`` whenever a
source flips between status states. The payload shape is generic
enough to feed a Slack incoming webhook, a Discord webhook, or a
custom on-call endpoint without per-recipient adapters; surface
formatting (``blocks`` / ``embeds`` / etc.) is the receiver's job.

When the webhook is unset or the POST fails we log and move on — the
crawl that produced the transition has already committed its state to
Postgres, so the operator can still see it in ``/v1/admin/sources/health``.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass

import httpx

from datacrawlr.health.evaluator import HealthTransition
from datacrawlr.settings import get_settings
from datacrawlr.utils.logger import get_logger

log = get_logger(__name__)


@dataclass(frozen=True)
class HealthAlert:
    """Wire shape of the POST body."""

    source_name: str
    platform: str
    old_status: str
    new_status: str
    consecutive_failures: int
    recent_errors: list[str]
    severity: str  # info | warning | critical


def _severity_for(transition: HealthTransition) -> str:
    """Map a state transition onto a generic severity tier the receiver
    can colour-code without knowing about our specific statuses."""
    if transition.new_status == "failing":
        return "critical"
    if transition.new_status == "degraded":
        return "warning"
    return "info"


async def notify_transition(
    transition: HealthTransition,
    *,
    source_name: str,
    platform: str,
) -> bool:
    """Fire one transition alert. Returns ``True`` if the POST went out.

    Skips when ``OPS_WEBHOOK_URL`` is unset or the transition didn't
    actually change anything.
    """
    if not transition.changed:
        return False
    settings = get_settings()
    if not settings.ops_webhook_url:
        log.info(
            "health_transition_no_webhook",
            source=source_name,
            old=transition.old_status,
            new=transition.new_status,
        )
        return False

    alert = HealthAlert(
        source_name=source_name,
        platform=platform,
        old_status=transition.old_status,
        new_status=transition.new_status,
        consecutive_failures=transition.consecutive_failures,
        recent_errors=transition.recent_errors,
        severity=_severity_for(transition),
    )

    # Slack + Discord both accept a JSON body; we send our structured
    # payload as ``json`` plus a one-line ``text`` field so the most
    # common webhooks render a useful preview even before any custom
    # forwarder reformats the rest.
    payload = {
        "text": (
            f"Datacrawlr source health: {source_name} "
            f"{transition.old_status} → {transition.new_status}"
        ),
        "datacrawlr": asdict(alert),
    }

    try:
        async with httpx.AsyncClient(timeout=5.0) as http:
            response = await http.post(settings.ops_webhook_url, json=payload)
        if response.status_code >= 400:
            log.warning(
                "health_alert_post_failed",
                source=source_name,
                status=response.status_code,
            )
            return False
    except (TimeoutError, httpx.HTTPError) as exc:
        log.warning("health_alert_post_failed", source=source_name, error=str(exc))
        return False
    log.info(
        "health_alert_sent",
        source=source_name,
        severity=alert.severity,
        old=alert.old_status,
        new=alert.new_status,
    )
    return True


__all__ = ["HealthAlert", "notify_transition"]

"""Central license alias resolution.

Goals:
    - Map the noisy free-text license strings real sources publish onto a
      canonical SPDX-ish identifier (``Apache-2.0``, ``CC-BY-4.0``, ...).
    - Classify each canonical identifier into a coarse ``LicenseType``
      bucket (``permissive``, ``copyleft``, ``non_commercial``, ...).

``normalize_license`` is the only public entry point. Adapters delegate
all license normalization here so the buckets stay consistent across
sources.
"""

from __future__ import annotations

from datacrawlr.models.enums import LicenseType

# --------------------------------------------------------------------------
# Aliases — keys are normalised (lowercased, stripped) raw strings; values
# are the canonical identifier we surface to the API and frontend.
# --------------------------------------------------------------------------

LICENSE_ALIASES: dict[str, str] = {
    # Permissive
    "mit": "MIT",
    "mit license": "MIT",
    "the mit license": "MIT",
    "apache-2.0": "Apache-2.0",
    "apache 2.0": "Apache-2.0",
    "apache license 2.0": "Apache-2.0",
    "apache": "Apache-2.0",
    "bsd": "BSD-3-Clause",
    "bsd-2-clause": "BSD-2-Clause",
    "bsd-3-clause": "BSD-3-Clause",
    "bsd 3-clause": "BSD-3-Clause",
    "isc": "ISC",
    # Public domain / CC0
    "cc0": "CC0-1.0",
    "cc-zero": "CC0-1.0",
    "cc0-1.0": "CC0-1.0",
    "cc0 1.0": "CC0-1.0",
    "public": "Public-Domain",
    "public domain": "Public-Domain",
    "pddl": "PDDL-1.0",
    # Creative Commons
    "cc-by": "CC-BY-4.0",
    "cc-by-4.0": "CC-BY-4.0",
    "cc-by-3.0": "CC-BY-3.0",
    "creative commons attribution": "CC-BY-4.0",
    "creative commons attribution 4.0": "CC-BY-4.0",
    "cc-by-sa": "CC-BY-SA-4.0",
    "cc-by-sa-4.0": "CC-BY-SA-4.0",
    "cc-by-sa-3.0": "CC-BY-SA-3.0",
    "cc-by-nc": "CC-BY-NC-4.0",
    "cc-by-nc-4.0": "CC-BY-NC-4.0",
    "cc-by-nc-sa": "CC-BY-NC-SA-4.0",
    "cc-by-nc-sa-4.0": "CC-BY-NC-SA-4.0",
    "cc-by-nc-nd-4.0": "CC-BY-NC-ND-4.0",
    "cc-by-nd-4.0": "CC-BY-ND-4.0",
    # Copyleft
    "gpl": "GPL-3.0",
    "gpl-2.0": "GPL-2.0",
    "gpl-3.0": "GPL-3.0",
    "agpl-3.0": "AGPL-3.0",
    "lgpl-2.1": "LGPL-2.1",
    "lgpl-3.0": "LGPL-3.0",
    "mpl-2.0": "MPL-2.0",
    # Open data
    "odc-by": "ODC-By-1.0",
    "odc-by-1.0": "ODC-By-1.0",
    "odc-odbl": "ODbL-1.0",
    "odbl": "ODbL-1.0",
    # AI-specific
    "openrail": "OpenRAIL",
    "openrail++": "OpenRAIL++",
    "creativeml-openrail-m": "CreativeML-OpenRAIL-M",
    # Catch-alls
    "other-open": "Other-Open",
    "other-closed": "Proprietary",
    "proprietary": "Proprietary",
    "unknown": "Unknown",
    "other": "Unknown",
}


# --------------------------------------------------------------------------
# Canonical identifier → LicenseType bucket. Unknown identifiers default to
# ``LicenseType.UNKNOWN`` via ``normalize_license``.
# --------------------------------------------------------------------------

LICENSE_TYPES: dict[str, LicenseType] = {
    "MIT": LicenseType.PERMISSIVE,
    "Apache-2.0": LicenseType.PERMISSIVE,
    "BSD-2-Clause": LicenseType.PERMISSIVE,
    "BSD-3-Clause": LicenseType.PERMISSIVE,
    "ISC": LicenseType.PERMISSIVE,
    "CC-BY-4.0": LicenseType.PERMISSIVE,
    "CC-BY-3.0": LicenseType.PERMISSIVE,
    "ODC-By-1.0": LicenseType.PERMISSIVE,
    "Other-Open": LicenseType.PERMISSIVE,
    "CC-BY-SA-4.0": LicenseType.COPYLEFT,
    "CC-BY-SA-3.0": LicenseType.COPYLEFT,
    "ODbL-1.0": LicenseType.COPYLEFT,
    "GPL-2.0": LicenseType.COPYLEFT,
    "GPL-3.0": LicenseType.COPYLEFT,
    "AGPL-3.0": LicenseType.COPYLEFT,
    "LGPL-2.1": LicenseType.COPYLEFT,
    "LGPL-3.0": LicenseType.COPYLEFT,
    "MPL-2.0": LicenseType.COPYLEFT,
    "CC-BY-NC-4.0": LicenseType.NON_COMMERCIAL,
    "CC-BY-NC-SA-4.0": LicenseType.NON_COMMERCIAL,
    "CC-BY-NC-ND-4.0": LicenseType.NON_COMMERCIAL,
    "CC-BY-ND-4.0": LicenseType.RESTRICTIVE,
    "OpenRAIL": LicenseType.RESTRICTIVE,
    "OpenRAIL++": LicenseType.RESTRICTIVE,
    "CreativeML-OpenRAIL-M": LicenseType.RESTRICTIVE,
    "CC0-1.0": LicenseType.PUBLIC_DOMAIN,
    "PDDL-1.0": LicenseType.PUBLIC_DOMAIN,
    "Public-Domain": LicenseType.PUBLIC_DOMAIN,
    "Proprietary": LicenseType.PROPRIETARY,
    "Unknown": LicenseType.UNKNOWN,
}


def normalize_license(raw: str | None) -> tuple[str | None, LicenseType]:
    """Resolve a raw license string to ``(canonical, license_type)``.

    Unknown strings pass through unchanged with ``LicenseType.UNKNOWN``.
    ``None`` / empty → ``(None, UNKNOWN)``.
    """
    if not raw or not raw.strip():
        return None, LicenseType.UNKNOWN
    key = raw.strip().lower()
    canonical = LICENSE_ALIASES.get(key, raw.strip())
    return canonical, LICENSE_TYPES.get(canonical, LicenseType.UNKNOWN)


__all__ = ["LICENSE_ALIASES", "LICENSE_TYPES", "normalize_license"]

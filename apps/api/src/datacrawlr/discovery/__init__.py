"""Discovery layer: components that find datasets we don't know about.

Phase 10 wires together sitemap walking + JSON-LD extraction + heuristic
search-result interpretation. Each helper is deliberately decoupled from
any specific connector so multiple discovery flavours can reuse them.
"""

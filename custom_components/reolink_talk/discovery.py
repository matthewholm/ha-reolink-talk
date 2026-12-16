"""Work out which Reolink config entries and cameras Reolink Talk should use."""
from __future__ import annotations

from homeassistant.core import HomeAssistant

from .const import CONF_AUTO_INCLUDE, CONF_REOLINK_ENTRY_IDS, DEFAULT_AUTO_INCLUDE


def resolve_reolink_entry_ids(hass: HomeAssistant, options: dict) -> list[str]:
    """Return the Reolink entry ids to pull cameras from.

    With auto include on (the default) every Reolink entry is used, so
    cameras added to the official integration later are picked up without
    touching the options. With it off, only the entries the user picked.
    """
    all_ids = [e.entry_id for e in hass.config_entries.async_entries("reolink")]
    if options.get(CONF_AUTO_INCLUDE, DEFAULT_AUTO_INCLUDE):
        return all_ids
    selected = options.get(CONF_REOLINK_ENTRY_IDS) or []
    picked = [eid for eid in selected if eid in all_ids]
    return picked or all_ids


def camera_signature(hass: HomeAssistant, entry_ids: list[str]) -> frozenset:
    """Snapshot of (entry_id, channel) pairs the Reolink integration has loaded.

    Compared over time to notice new cameras, whether they arrive as a new
    config entry (standalone camera) or a new channel on a hub/NVR.
    """
    pairs = set()
    for entry_id in entry_ids:
        entry = hass.config_entries.async_get_entry(entry_id)
        if entry is None:
            continue
        host = getattr(getattr(entry, "runtime_data", None), "host", None)
        api = getattr(host, "api", None)
        if api is None:
            pairs.add((entry_id, None))
            continue
        try:
            channels = list(api.channels)
        except Exception:
            channels = []
        for ch in channels or [None]:
            pairs.add((entry_id, ch))
    return frozenset(pairs)

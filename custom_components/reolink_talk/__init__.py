from __future__ import annotations

import hashlib
import logging

from homeassistant.components.http import StaticPathConfig
from datetime import timedelta

from homeassistant.config_entries import (
    SIGNAL_CONFIG_ENTRY_CHANGED,
    ConfigEntry,
    ConfigEntryChange,
    ConfigEntryState,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.event import async_call_later, async_track_time_interval

from .const import (
    DOMAIN,
    RELOAD_DEBOUNCE_SECONDS,
    RESCAN_INTERVAL_MINUTES,
)
from .discovery import camera_signature, resolve_reolink_entry_ids
from .talk_live_view import async_register_views

_LOGGER = logging.getLogger(__name__)

PLATFORMS: list[str] = ["media_player"]

FRONTEND_URL = "/reolink_talk/reolink-talk-button.js"
FRONTEND_FILE = "frontend/reolink-talk-button.js"


async def _async_register_lovelace_resource(hass: HomeAssistant) -> None:
    """Register the element as a real Lovelace resource.

    add_extra_js_url() injects the script as a deferred module, which means a
    card can finish rendering before customElements.define() has run -- the
    card then reports "Custom element doesn't exist". Lovelace resources, by
    contrast, are awaited before dashboards render, so registering there
    removes the race entirely.
    """
    lovelace = hass.data.get("lovelace")
    if lovelace is None:
        return

    resources = getattr(lovelace, "resources", None)
    if resources is None:
        return

    try:
        if not resources.loaded:
            await resources.async_load()
            resources.loaded = True
    except Exception:  # storage-mode only; YAML dashboards manage their own
        _LOGGER.debug("Lovelace resources unavailable, falling back to extra_js_url")
        return

    # The file is served with a month-long cache header, so the URL carries a
    # hash of its content: a changed button gets a new URL and every client,
    # the companion app included, fetches it instead of running the old one.
    url = f"{FRONTEND_URL}?v={await hass.async_add_executor_job(_frontend_hash, hass)}"

    for item in resources.async_items():
        if item.get("url", "").split("?")[0] == FRONTEND_URL:
            if item["url"] != url:
                await resources.async_update_item(item["id"], {"url": url})
                _LOGGER.info("Updated Lovelace resource to %s", url)
            return

    await resources.async_create_item({"res_type": "module", "url": url})
    _LOGGER.info("Registered Lovelace resource %s", url)


def _frontend_hash(hass: HomeAssistant) -> str:
    path = hass.config.path(f"custom_components/{DOMAIN}/{FRONTEND_FILE}")
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()[:12]


async def _async_register_frontend(hass: HomeAssistant) -> None:
    """Serve the Lovelace element from the integration itself.

    Registered once per HA start, so multiple config entries don't try to
    claim the same static path.
    """
    if hass.data.setdefault(DOMAIN, {}).get("frontend_registered"):
        return

    await hass.http.async_register_static_paths(
        [
            StaticPathConfig(
                FRONTEND_URL,
                hass.config.path(f"custom_components/{DOMAIN}/{FRONTEND_FILE}"),
                True,
            )
        ]
    )
    await _async_register_lovelace_resource(hass)
    hass.data[DOMAIN]["frontend_registered"] = True


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    reolink_entry_ids = resolve_reolink_entry_ids(hass, dict(entry.options))

    # Let talk_live_view discover cameras/channels from these same Reolink
    # entries (instead of a hardcoded host/channel map that would need
    # per-user source edits and get clobbered on every HACS update).
    hass.data.setdefault(DOMAIN, {})["reolink_entry_ids"] = reolink_entry_ids

    await _async_register_frontend(hass)
    async_register_views(hass)
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)

    _async_watch_for_new_cameras(hass, entry, reolink_entry_ids)
    entry.async_on_unload(entry.add_update_listener(_async_options_updated))
    return True


async def _async_options_updated(hass: HomeAssistant, entry: ConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)


@callback
def _async_watch_for_new_cameras(
    hass: HomeAssistant, entry: ConfigEntry, used_entry_ids: list[str]
) -> None:
    """Reload this integration when the set of Reolink cameras changes.

    Entities are created once at setup, so without this a camera added
    later (a new Reolink config entry, or a new channel on a hub) only
    showed up after a full Home Assistant restart.
    """
    baseline_ids = set(used_entry_ids)
    baseline_sig = camera_signature(hass, used_entry_ids)
    pending: dict[str, object] = {"cancel": None}

    def _changed() -> bool:
        current_ids = resolve_reolink_entry_ids(hass, dict(entry.options))
        if set(current_ids) != baseline_ids:
            return True
        return camera_signature(hass, current_ids) != baseline_sig

    async def _do_reload(_now=None) -> None:
        pending["cancel"] = None
        if entry.state is not ConfigEntryState.LOADED or not _changed():
            return
        _LOGGER.info("Reolink cameras changed, reloading Reolink Talk to pick them up")
        await hass.config_entries.async_reload(entry.entry_id)

    @callback
    def _schedule_reload() -> None:
        if pending["cancel"] is not None:
            pending["cancel"]()
        pending["cancel"] = async_call_later(hass, RELOAD_DEBOUNCE_SECONDS, _do_reload)

    @callback
    def _on_entry_changed(change: ConfigEntryChange, changed: ConfigEntry) -> None:
        if changed.domain != "reolink":
            return
        if change is ConfigEntryChange.UPDATED and changed.state is not ConfigEntryState.LOADED:
            return
        _schedule_reload()

    @callback
    def _periodic(_now) -> None:
        if _changed():
            _schedule_reload()

    @callback
    def _cancel_pending() -> None:
        if pending["cancel"] is not None:
            pending["cancel"]()

    entry.async_on_unload(
        async_dispatcher_connect(hass, SIGNAL_CONFIG_ENTRY_CHANGED, _on_entry_changed)
    )
    entry.async_on_unload(
        async_track_time_interval(hass, _periodic, timedelta(minutes=RESCAN_INTERVAL_MINUTES))
    )
    entry.async_on_unload(_cancel_pending)


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)

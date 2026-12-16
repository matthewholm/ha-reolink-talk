DOMAIN = "reolink_talk"

CONF_REOLINK_ENTRY_IDS = "reolink_entry_ids"
CONF_CHANNEL = "channel"
CONF_AUTO_INCLUDE = "auto_include_new"

DEFAULT_CHANNEL = 0
DEFAULT_AUTO_INCLUDE = True

# How often to look for cameras that showed up without the Reolink
# integration reloading (e.g. a new camera paired to a Home Hub).
RESCAN_INTERVAL_MINUTES = 10
# Wait a moment after a Reolink entry changes before reloading, so a burst
# of state changes (setup_in_progress -> loaded) only causes one reload.
RELOAD_DEBOUNCE_SECONDS = 15

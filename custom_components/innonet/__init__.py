"""Initialisierung der INNOnet Integration."""
import logging
import voluptuous as vol
from homeassistant.config_entries import ConfigEntry, ConfigEntryNotReady
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant, ServiceCall
import homeassistant.helpers.config_validation as cv

from .const import BACKFILL_DAYS, BACKFILL_MAX_DAYS, DOMAIN
from .coordinator import InnonetDataUpdateCoordinator

_LOGGER = logging.getLogger(__name__)

# Liste der unterstützen Plattformen
# Wir binden nun auch die Button-Plattform ein
PLATFORMS: list[Platform] = [
    Platform.SENSOR,
    Platform.BINARY_SENSOR,
    Platform.BUTTON
]

async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Einrichten der Integration über einen Config Entry."""
    _LOGGER.debug("Setting up INNOnet integration: %s", entry.title)

    coordinator = InnonetDataUpdateCoordinator(hass, entry)

    # Erster Refresh, um zu prüfen ob die API erreichbar ist
    try:
        await coordinator.async_config_entry_first_refresh()
    except ConfigEntryNotReady:
        raise
    except Exception as err:
        _LOGGER.error("Failed to connect to INNOnet API: %s", err)
        raise ConfigEntryNotReady(f"API connection failed: {err}") from err

    # Speichere den Coordinator in hass.data
    hass.data.setdefault(DOMAIN, {})[entry.entry_id] = coordinator

    # Leite das Setup an die Plattformen weiter
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)

    if not hass.services.has_service(DOMAIN, "import_historical_energy"):
        async def handle_import_historical_energy(call: ServiceCall) -> None:
            days_back = call.data.get("days_back", BACKFILL_DAYS)
            for loaded_coordinator in hass.data.get(DOMAIN, {}).values():
                await loaded_coordinator.async_import_historical_energy(days_back)

        hass.services.async_register(
            DOMAIN,
            "import_historical_energy",
            handle_import_historical_energy,
            schema=vol.Schema({
                vol.Optional("days_back", default=BACKFILL_DAYS): vol.All(
                    cv.positive_int,
                    vol.Range(max=BACKFILL_MAX_DAYS),
                )
            }),
        )

    entry.async_create_background_task(
        hass,
        coordinator.async_start_initial_energy_import(),
        "innonet_initial_energy_import",
    )

    return True

async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Entfernen eines Config Entries."""
    unload_ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    
    if unload_ok:
        coordinator = hass.data[DOMAIN].pop(entry.entry_id)
        await coordinator.async_close()
        if not hass.data[DOMAIN]:
            hass.services.async_remove(DOMAIN, "import_historical_energy")

    return unload_ok
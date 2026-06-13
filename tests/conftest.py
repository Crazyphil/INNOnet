"""Test-Konfiguration für die INNOnet Custom Component."""

import pytest

from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.innonet.const import DOMAIN


@pytest.fixture
def mock_config_entry():
    """Erzeuge einen Mock-Config-Entry für INNOnet."""
    return MockConfigEntry(
        domain=DOMAIN,
        data={"api_key": "test-api-key-123"},
        entry_id="test_entry_id",
        title="INNOnet Test",
    )


@pytest.fixture
async def coordinator(hass, mock_config_entry):
    """Erzeuge einen Coordinator und räume Timer danach sauber auf."""
    from custom_components.innonet.coordinator import InnonetDataUpdateCoordinator

    mock_config_entry.add_to_hass(hass)
    coord = InnonetDataUpdateCoordinator(hass, mock_config_entry)
    yield coord
    await coord.async_close()
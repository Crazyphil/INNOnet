"""Konstanten für die INNOnet Integration."""

DOMAIN = "innonet"

# API Konfiguration
BASE_URL = "https://app-innonnetwebtsm-dev.azurewebsites.net/api/extensions/timeseriesauthorization/repositories/INNOnet-prod/apikey"
API_BASE_URL = BASE_URL # Alias für Kompatibilität

# Zeitsteuerung
UPDATE_OFFSET_SECONDS = 10
UPDATE_CRON_MINUTE = 0
ENERGY_UPDATE_HOUR = 1
ENERGY_UPDATE_MINUTE = 10

# Preis-Komponenten Identifikatoren
PRICE_COMPONENT_ENERGY_PREFIX = "innonet-tariff-"
PRICE_COMPONENT_BASE = "public-energy-tariff-cpid-LZA-tid-LZAPSP"
PRICE_COMPONENT_FEE = "public-energy-tariff-cpid-LZA-tid-LZAPSP-Fee"
PRICE_COMPONENT_VAT = "public-energy-tariff-cpid-LZA-tid-LZAPSP-Vat"

# Signal Identifikator
SIGNAL_TARIFF = "tariff-signal-"

# Verbrauchsdaten / Statistikimport
DATA_TYPE_VALIDATED = "validated-data"
VALIDATED_DATA_PREFIX = "validated-data"
VALIDATED_CONSUMPTION_SUFFIX = "obis-Lieferung-Wirkenergie"
INTERVAL_MINUTE = "Minute"
INTERVAL_DAY = "Day"
INTERVAL_MULTIPLIER_15_MIN = 15
FLAG_VALID = 9
FLAG_INVALID = 19
BACKFILL_DAYS = 90
BACKFILL_MAX_DAYS = 1825
BACKFILL_BATCH_DAYS = 7
BACKFILL_MAX_EMPTY_DAYS = 3
BACKFILL_GAP_THRESHOLD_DAYS = 2
HISTORY_DISCOVERY_DAYS = 1825
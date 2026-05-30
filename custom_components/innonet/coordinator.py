"""DataUpdateCoordinator für die INNOnet Integration."""
import logging
import async_timeout
import re
from collections import defaultdict
from datetime import datetime, timedelta

from homeassistant.core import HomeAssistant
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.helpers.event import async_track_time_change
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.const import CONF_API_KEY, UnitOfEnergy
from homeassistant.components.recorder import get_instance
from homeassistant.components.recorder.statistics import (
    StatisticData,
    StatisticMeanType,
    async_add_external_statistics,
    get_last_statistics,
    statistics_during_period,
)
from homeassistant.util import dt as dt_util

from .const import (
    BACKFILL_BATCH_DAYS,
    BACKFILL_DAYS,
    BACKFILL_GAP_THRESHOLD_DAYS,
    BACKFILL_MAX_DAYS,
    BACKFILL_MAX_EMPTY_DAYS,
    BASE_URL,
    DATA_TYPE_VALIDATED,
    DOMAIN,
    ENERGY_UPDATE_HOUR,
    ENERGY_UPDATE_MINUTE,
    FLAG_VALID,
    HISTORY_DISCOVERY_DAYS,
    INTERVAL_DAY,
    INTERVAL_MINUTE,
    INTERVAL_MULTIPLIER_15_MIN,
    UPDATE_CRON_MINUTE,
    UPDATE_OFFSET_SECONDS,
    VALIDATED_CONSUMPTION_SUFFIX,
    VALIDATED_DATA_PREFIX,
)

_LOGGER = logging.getLogger(__name__)

ENERGY_STATISTIC_NAME = "INNOnet Lieferung Wirkenergie"

class InnonetDataUpdateCoordinator(DataUpdateCoordinator):
    """Verwaltet den Datenabruf und die Persistenz."""

    def __init__(self, hass: HomeAssistant, entry):
        self.api_key = entry.data.get(CONF_API_KEY)
        self.entry = entry
        self.hass = hass
        self._persistent_values = {}
        self._session = async_get_clientsession(hass)
        self._energy_series_names = None
        self._energy_statistic_ids = {}
        self._backfill_running = False

        super().__init__(
            hass,
            _LOGGER,
            name=DOMAIN,
            update_interval=None,
        )

        # Stündlicher Timer (10 Sek. nach voll)
        self._unsub_timer = async_track_time_change(
            hass,
            self._async_scheduled_update,
            minute=UPDATE_CRON_MINUTE,
            second=UPDATE_OFFSET_SECONDS
        )
        self._unsub_energy_timer = async_track_time_change(
            hass,
            self._async_scheduled_energy_update,
            hour=ENERGY_UPDATE_HOUR,
            minute=ENERGY_UPDATE_MINUTE,
            second=UPDATE_OFFSET_SECONDS,
        )

    async def _async_scheduled_update(self, _now=None):
        _LOGGER.debug("Scheduled update at 10 seconds past the hour")
        await self.async_refresh()

    async def _async_update_data(self):
        # Wir rufen 24 Stunden ab, um die nächsten Sonnenfenster zuverlässig zu finden
        url = f"{BASE_URL}/{self.api_key}/timeseriescollections/selected-data?from=now[30m&to=now[30m%2B24h&interval=hour"
        
        try:
            async with async_timeout.timeout(20):
                response = await self._session.get(url)
                response.raise_for_status()
                data = await response.json()
                return self._process_data(data)
        except Exception as err:
            _LOGGER.error("API error: %s", err)
            raise UpdateFailed(f"Fetch failed: {err}")

    def _process_data(self, raw_data):
        processed = {}
        if not raw_data:
            return processed

        for item in raw_data:
            name = item.get("Name")
            sensor_id = item.get("ID")
            storage_key = f"{name}_{sensor_id}"
            
            data_points = item.get("Data", {}).get("Data", [])
            if not data_points:
                val = self._persistent_values.get(storage_key, 0.0)
            else:
                # Aktueller Wert
                new_value = data_points[0].get("Value")
                
                # Nullwert-Schutz
                if new_value == 0 or new_value == 0.0:
                    val = self._persistent_values.get(storage_key, 0.0)
                else:
                    self._persistent_values[storage_key] = new_value
                    val = new_value
            
            processed[storage_key] = {
                "value": val,
                "unit": item.get("Data", {}).get("Unit"),
                "name": name,
                "id": sensor_id,
                "time_series": data_points
            }

        return processed

    async def _async_scheduled_energy_update(self, _now=None):
        """Importiere validierte Verbrauchsdaten einmal täglich."""
        _LOGGER.debug("Scheduled validated energy import")
        await self.async_import_energy_statistics()

    async def async_import_energy_statistics(self) -> None:
        """Importiere den letzten abgeschlossenen Tag und fülle Lücken auf."""
        now = dt_util.utcnow()
        end = now.replace(hour=0, minute=0, second=0, microsecond=0)
        start = end - timedelta(days=1)
        await self._async_import_energy_range(start, end)
        await self._async_backfill_gap_if_needed()

    async def async_import_historical_energy(self, days_back: int = BACKFILL_DAYS) -> None:
        """Importiere historische Verbrauchsdaten manuell."""
        days = min(max(1, int(days_back)), BACKFILL_MAX_DAYS)
        await self._async_backfill_energy(days, replace_existing=True)

    async def async_start_initial_energy_import(self) -> None:
        """Starte initialen Statistikimport nach dem Setup."""
        if not await self._async_has_energy_statistics():
            await self._async_backfill_available_history()
            return
        await self.async_import_energy_statistics()

    async def _async_backfill_available_history(self) -> None:
        if self._backfill_running:
            _LOGGER.info("Historical energy import is already running")
            return

        self._backfill_running = True
        try:
            total = 0
            for series_name in await self._async_get_energy_series_names():
                start = await self._async_get_first_valid_day(series_name)
                if start is None:
                    _LOGGER.info(
                        "No validated history found for %s",
                        series_name,
                    )
                    continue
                count = await self._async_backfill_series_from(
                    series_name,
                    start,
                    replace_existing=True,
                )
                total += count
            _LOGGER.info(
                "Initial energy history import added %s statistics",
                total,
            )
        finally:
            self._backfill_running = False

    async def _async_has_energy_statistics(self) -> bool:
        for series_name in await self._async_get_energy_series_names():
            statistic_id = self._get_energy_statistic_id(series_name)
            last_stats = await get_instance(self.hass).async_add_executor_job(
                get_last_statistics,
                self.hass,
                1,
                statistic_id,
                True,
                {"sum"},
            )
            if not last_stats.get(statistic_id):
                return False
        return True

    async def _async_backfill_gap_if_needed(self) -> None:
        oldest_last_start = None
        for series_name in await self._async_get_energy_series_names():
            statistic_id = self._get_energy_statistic_id(series_name)
            last_stats = await get_instance(self.hass).async_add_executor_job(
                get_last_statistics,
                self.hass,
                1,
                statistic_id,
                True,
                {"sum"},
            )
            stats = last_stats.get(statistic_id)
            if not stats:
                continue

            last_start = self._stat_start_as_datetime(stats[0].get("start"))
            if last_start is None:
                continue
            if oldest_last_start is None or last_start < oldest_last_start:
                oldest_last_start = last_start

        if oldest_last_start is None:
            return

        now = dt_util.utcnow()
        if now - oldest_last_start > timedelta(days=BACKFILL_GAP_THRESHOLD_DAYS):
            days = min((now - oldest_last_start).days + 1, BACKFILL_MAX_DAYS)
            _LOGGER.info("Backfilling %s days of missing energy statistics", days)
            await self._async_backfill_energy(days, replace_existing=False)

    async def _async_backfill_energy(
        self,
        days_back: int,
        replace_existing: bool = False,
    ) -> None:
        if self._backfill_running:
            _LOGGER.info("Historical energy import is already running")
            return

        self._backfill_running = True
        try:
            now = dt_util.utcnow().replace(hour=0, minute=0, second=0, microsecond=0)
            start = now - timedelta(days=days_back)
            empty_batches = 0
            backfill_statistics = defaultdict(list)

            batch_start = start
            while batch_start < now:
                batch_end = min(batch_start + timedelta(days=BACKFILL_BATCH_DAYS), now)
                if replace_existing:
                    batch_statistics = await self._async_fetch_all_energy_statistics(
                        batch_start,
                        batch_end,
                    )
                    count = sum(len(values) for values in batch_statistics.values())
                    for series_name, statistics in batch_statistics.items():
                        backfill_statistics[series_name].extend(statistics)
                else:
                    count = await self._async_import_energy_range(batch_start, batch_end)
                if count == 0:
                    empty_batches += 1
                    if empty_batches >= BACKFILL_MAX_EMPTY_DAYS:
                        _LOGGER.info(
                            "Stopping backfill after %s empty batches",
                            empty_batches,
                        )
                        break
                else:
                    empty_batches = 0
                batch_start = batch_end

            if replace_existing and backfill_statistics:
                total = 0
                for series_name, statistics in backfill_statistics.items():
                    total += await self._async_write_energy_statistics(
                        series_name,
                        statistics,
                        replace_existing=True,
                    )
                _LOGGER.info(
                    "Historical energy import added %s statistics",
                    total,
                )
        finally:
            self._backfill_running = False

    async def _async_backfill_series_from(
        self,
        series_name: str,
        start: datetime,
        replace_existing: bool = True,
    ) -> int:
        now = dt_util.utcnow().replace(hour=0, minute=0, second=0, microsecond=0)
        backfill_statistics = []
        empty_batches = 0
        batch_start = start

        while batch_start < now:
            batch_end = min(batch_start + timedelta(days=BACKFILL_BATCH_DAYS), now)
            raw_data = await self._async_fetch_energy_series(
                series_name,
                batch_start,
                batch_end,
            )
            statistics = self._build_hourly_statistics(raw_data)
            if not statistics:
                empty_batches += 1
                if empty_batches >= BACKFILL_MAX_EMPTY_DAYS:
                    _LOGGER.info(
                        "Stopping %s backfill after %s empty batches",
                        series_name,
                        empty_batches,
                    )
                    break
            else:
                empty_batches = 0
                backfill_statistics.extend(statistics)
            batch_start = batch_end

        if not backfill_statistics:
            return 0
        return await self._async_write_energy_statistics(
            series_name,
            backfill_statistics,
            replace_existing=replace_existing,
        )

    async def _async_get_first_valid_day(self, series_name: str) -> datetime | None:
        end = dt_util.utcnow().replace(hour=0, minute=0, second=0, microsecond=0)
        start = end - timedelta(days=HISTORY_DISCOVERY_DAYS)
        raw_data = await self._async_fetch_energy_series(
            series_name,
            start,
            end,
            interval=INTERVAL_DAY,
            interval_multiplier=None,
        )

        for point in raw_data.get("Data", []):
            if point.get("Flag") != FLAG_VALID:
                continue
            if not point.get("Value"):
                continue
            point_start = dt_util.parse_datetime(point.get("From"))
            if point_start is None:
                continue
            return dt_util.as_utc(point_start).replace(
                hour=0,
                minute=0,
                second=0,
                microsecond=0,
            )
        return None

    async def _async_import_energy_range(
        self,
        start: datetime,
        end: datetime,
    ) -> int:
        series_statistics = await self._async_fetch_all_energy_statistics(start, end)
        if not series_statistics:
            _LOGGER.debug(
                "No validated energy data for %s to %s",
                start,
                end,
            )
            return 0
        count = 0
        for series_name, statistics in series_statistics.items():
            count += await self._async_write_energy_statistics(series_name, statistics)
        return count

    async def _async_fetch_all_energy_statistics(
        self,
        start: datetime,
        end: datetime,
    ) -> dict[str, list[StatisticData]]:
        result = {}
        for series_name in await self._async_get_energy_series_names():
            raw_data = await self._async_fetch_energy_series(series_name, start, end)
            statistics = self._build_hourly_statistics(raw_data)
            if statistics:
                result[series_name] = statistics
        return result

    async def _async_write_energy_statistics(
        self,
        series_name: str,
        statistics: list[StatisticData],
        replace_existing: bool = False,
    ) -> int:
        statistic_id = self._get_energy_statistic_id(series_name)
        first_start = min(statistic["start"] for statistic in statistics)
        last_start, last_sum = await self._async_get_last_stat(statistic_id)
        if replace_existing:
            last_start = None
            last_sum = await self._async_get_sum_before(statistic_id, first_start)

        ordered_statistics = sorted(statistics, key=lambda statistic: statistic["start"])
        prepared_statistics = []
        running_sum = last_sum
        seen_starts = set()
        for statistic in ordered_statistics:
            if statistic["start"] in seen_starts:
                continue
            seen_starts.add(statistic["start"])
            if last_start is not None and statistic["start"] <= last_start:
                continue
            running_sum += statistic["state"]
            prepared_statistics.append({**statistic, "sum": running_sum})

        if not prepared_statistics:
            _LOGGER.debug("No new validated energy data")
            return 0

        metadata = {
            "has_sum": True,
            "mean_type": StatisticMeanType.NONE,
            "name": self._get_energy_statistic_name(series_name),
            "source": DOMAIN,
            "statistic_id": statistic_id,
            "unit_class": "energy",
            "unit_of_measurement": UnitOfEnergy.KILO_WATT_HOUR,
        }
        async_add_external_statistics(self.hass, metadata, prepared_statistics)
        _LOGGER.info(
            "Importing %s energy statistics for %s",
            len(prepared_statistics),
            statistic_id,
        )
        return len(prepared_statistics)

    async def _async_get_last_stat(self, statistic_id: str) -> tuple[datetime | None, float]:
        last_stats = await get_instance(self.hass).async_add_executor_job(
            get_last_statistics,
            self.hass,
            1,
            statistic_id,
            True,
            {"sum"},
        )
        stats = last_stats.get(statistic_id)
        if not stats:
            return None, 0.0
        return (
            self._stat_start_as_datetime(stats[0].get("start")),
            float(stats[0].get("sum") or 0.0),
        )

    async def _async_get_sum_before(
        self,
        statistic_id: str,
        start: datetime,
    ) -> float:
        previous_start = start - timedelta(hours=1)
        stats = await get_instance(self.hass).async_add_executor_job(
            statistics_during_period,
            self.hass,
            previous_start,
            start,
            {statistic_id},
            "hour",
            None,
            {"sum"},
        )
        rows = stats.get(statistic_id) or []
        if not rows:
            return 0.0
        return float(rows[-1].get("sum") or 0.0)

    def _get_energy_statistic_id(self, series_name: str) -> str:
        if series_name not in self._energy_statistic_ids:
            object_id = series_name.replace(f"{VALIDATED_DATA_PREFIX}-", "")
            slug = self._slugify_statistic_object_id(object_id)
            self._energy_statistic_ids[series_name] = f"{DOMAIN}:energy_{slug}"
        return self._energy_statistic_ids[series_name]

    def _get_energy_statistic_name(self, series_name: str) -> str:
        zpn = self._extract_zpn_from_validated_name(series_name)
        if zpn:
            return f"INNOnet Lieferung Wirkenergie {zpn}"
        return ENERGY_STATISTIC_NAME

    async def _async_get_energy_series_names(self) -> list[str]:
        if self._energy_series_names is not None:
            return self._energy_series_names

        discovered = await self._async_discover_validated_series()
        if discovered:
            self._energy_series_names = discovered
            return self._energy_series_names

        self._energy_series_names = [
            f"{VALIDATED_DATA_PREFIX}-id-{zpn}-{VALIDATED_CONSUMPTION_SUFFIX}"
            for zpn in await self._async_discover_zpns()
        ]
        return self._energy_series_names

    async def _async_discover_zpns(self) -> list[str]:
        data = self.data or await self._async_update_data()
        zpns = []
        for info in data.values():
            name = info.get("name", "")
            if name.startswith("innonet-tariff-"):
                zpns.append(name.removeprefix("innonet-tariff-"))
            elif name.startswith("tariff-signal-"):
                zpns.append(name.removeprefix("tariff-signal-"))
        if zpns:
            return sorted(set(zpns))
        raise UpdateFailed("Could not determine metering point number from API data")

    async def _async_discover_validated_series(self) -> list[str]:
        params = {
            "from": "now-2d",
            "to": "now-1d",
            "interval": INTERVAL_MINUTE,
            "intervalMultiplier": str(INTERVAL_MULTIPLIER_15_MIN),
            "datatype": DATA_TYPE_VALIDATED,
        }
        url = f"{BASE_URL}/{self.api_key}/timeseriescollections/selected-data"
        try:
            async with async_timeout.timeout(30):
                response = await self._session.get(url, params=params)
                response.raise_for_status()
                data = await response.json()
        except Exception as err:
            _LOGGER.warning(
                "Could not discover validated energy time series: %s",
                err,
            )
            return []

        names = []
        for item in data or []:
            name = item.get("Name")
            if not name:
                continue
            if not name.startswith(VALIDATED_DATA_PREFIX):
                continue
            if not name.endswith(VALIDATED_CONSUMPTION_SUFFIX):
                continue
            names.append(name)
        return sorted(set(names))

    async def _async_fetch_energy_series(
        self,
        series_name: str,
        start: datetime,
        end: datetime,
        interval: str = INTERVAL_MINUTE,
        interval_multiplier: int | None = INTERVAL_MULTIPLIER_15_MIN,
    ) -> dict:
        params = {
            "from": self._format_api_datetime(start),
            "to": self._format_api_datetime(end),
            "interval": interval,
        }
        if interval_multiplier is not None:
            params["intervalMultiplier"] = str(interval_multiplier)
        url = f"{BASE_URL}/{self.api_key}/timeseries/{series_name}/data"
        try:
            async with async_timeout.timeout(60):
                response = await self._session.get(url, params=params)
                response.raise_for_status()
                return await response.json()
        except Exception as err:
            _LOGGER.warning("Failed to fetch validated energy data: %s", err)
            return {}

    def _build_hourly_statistics(self, raw_data: dict) -> list[StatisticData]:
        buckets = defaultdict(float)
        for point in raw_data.get("Data", []):
            if point.get("Flag") != FLAG_VALID:
                continue
            value = point.get("Value")
            if value is None:
                continue
            start = dt_util.parse_datetime(point.get("From"))
            if start is None:
                continue
            start = dt_util.as_utc(start).replace(minute=0, second=0, microsecond=0)
            buckets[start] += float(value)

        return [
            {"start": start, "state": round(value, 6)}
            for start, value in sorted(buckets.items())
            if value > 0
        ]

    @staticmethod
    def _format_api_datetime(value: datetime) -> str:
        return dt_util.as_utc(value).replace(microsecond=0).isoformat().replace("+00:00", "Z")

    @staticmethod
    def _slugify_statistic_object_id(value: str) -> str:
        return re.sub(r"_+", "_", re.sub(r"[^a-z0-9]+", "_", value.lower())).strip("_")

    @staticmethod
    def _extract_zpn_from_validated_name(series_name: str) -> str | None:
        match = re.search(r"-id-([A-Z0-9]+)-obis-", series_name)
        if not match:
            return None
        return match.group(1)

    @staticmethod
    def _stat_start_as_datetime(value) -> datetime | None:
        if value is None:
            return None
        if isinstance(value, datetime):
            return dt_util.as_utc(value)
        return dt_util.utc_from_timestamp(value)

    async def async_close(self):
        if self._unsub_timer:
            self._unsub_timer()
        if self._unsub_energy_timer:
            self._unsub_energy_timer()
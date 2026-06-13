"""Tests für reine/statische Coordinator-Methoden."""

from datetime import datetime, timezone

from custom_components.innonet.coordinator import InnonetDataUpdateCoordinator


class TestFormatApiDatetime:
    """Tests für _format_api_datetime."""

    def test_utc_datetime_with_microseconds(self):
        """Mikrosekunden werden entfernt, +00:00 wird durch Z ersetzt."""
        dt = datetime(2024, 3, 15, 10, 30, 45, 123456, tzinfo=timezone.utc)
        result = InnonetDataUpdateCoordinator._format_api_datetime(dt)
        assert result == "2024-03-15T10:30:45Z"

    def test_utc_datetime_without_microseconds(self):
        """Bereits bereinigter UTC-Zeitpunkt."""
        dt = datetime(2024, 1, 1, 0, 0, 0, tzinfo=timezone.utc)
        result = InnonetDataUpdateCoordinator._format_api_datetime(dt)
        assert result == "2024-01-01T00:00:00Z"

    def test_non_utc_datetime_converted(self):
        """Nicht-UTC-Zeitpunkte werden zuerst nach UTC umgerechnet."""
        # MEZ ist im Winter UTC+1
        from zoneinfo import ZoneInfo
        dt = datetime(2024, 3, 15, 11, 30, 0, tzinfo=ZoneInfo("Europe/Berlin"))
        result = InnonetDataUpdateCoordinator._format_api_datetime(dt)
        assert result == "2024-03-15T10:30:00Z"


class TestSlugifyStatisticObjectId:
    """Tests für _slugify_statistic_object_id."""

    def test_simple_name(self):
        """Ein einfacher alphanumerischer Name wird kleingeschrieben übernommen."""
        result = InnonetDataUpdateCoordinator._slugify_statistic_object_id("MyMeter")
        assert result == "mymeter"

    def test_special_characters_replaced(self):
        """Nicht-alphanumerische Zeichen werden zu Unterstrichen."""
        result = InnonetDataUpdateCoordinator._slugify_statistic_object_id(
            "id-DE1234567890-obis-Lieferung-Wirkenergie"
        )
        assert result == "id_de1234567890_obis_lieferung_wirkenergie"

    def test_consecutive_underscores_collapsed(self):
        """Mehrere Unterstriche werden auf einen reduziert."""
        result = InnonetDataUpdateCoordinator._slugify_statistic_object_id("a--b---c")
        assert result == "a_b_c"

    def test_leading_trailing_underscores_stripped(self):
        """Führende und abschließende Unterstriche werden entfernt."""
        result = InnonetDataUpdateCoordinator._slugify_statistic_object_id("--hello--")
        assert result == "hello"

    def test_empty_string(self):
        """Ein leerer String bleibt leer."""
        result = InnonetDataUpdateCoordinator._slugify_statistic_object_id("")
        assert result == ""

    def test_only_special_characters(self):
        """Ein String nur aus Sonderzeichen ist nach dem Bereinigen leer."""
        result = InnonetDataUpdateCoordinator._slugify_statistic_object_id("---")
        assert result == ""


class TestExtractZpnFromValidatedName:
    """Tests für _extract_zpn_from_validated_name."""

    def test_valid_series_name(self):
        """Extrahiert die ZPN aus einem regulären validierten Seriennamen."""
        result = InnonetDataUpdateCoordinator._extract_zpn_from_validated_name(
            "validated-data-id-DE1234567890-obis-Lieferung-Wirkenergie"
        )
        assert result == "DE1234567890"

    def test_different_zpn_format(self):
        """Funktioniert mit unterschiedlichen ZPN-Werten."""
        result = InnonetDataUpdateCoordinator._extract_zpn_from_validated_name(
            "validated-data-id-AT00XXXX-obis-consumption"
        )
        assert result == "AT00XXXX"

    def test_no_match(self):
        """Gibt None zurück, wenn das Muster nicht passt."""
        result = InnonetDataUpdateCoordinator._extract_zpn_from_validated_name(
            "some-other-series-name"
        )
        assert result is None

    def test_empty_string(self):
        """Gibt bei leerem String None zurück."""
        result = InnonetDataUpdateCoordinator._extract_zpn_from_validated_name("")
        assert result is None

    def test_partial_match_no_obis(self):
        """Gibt None zurück, wenn -id- existiert, aber -obis- fehlt."""
        result = InnonetDataUpdateCoordinator._extract_zpn_from_validated_name(
            "validated-data-id-DE1234567890-other"
        )
        assert result is None


class TestStatStartAsDatetime:
    """Tests für _stat_start_as_datetime."""

    def test_datetime_value(self):
        """Datetime-Objekte werden nach UTC umgerechnet."""
        dt = datetime(2024, 3, 15, 10, 0, 0, tzinfo=timezone.utc)
        result = InnonetDataUpdateCoordinator._stat_start_as_datetime(dt)
        assert result == dt

    def test_none_value(self):
        """None bleibt None."""
        result = InnonetDataUpdateCoordinator._stat_start_as_datetime(None)
        assert result is None

    def test_timestamp_value(self):
        """Numerische Zeitstempel werden in UTC-Datetimes umgewandelt."""
        # 2024-03-15 10:00:00 UTC als Epoch-Zeitstempel
        timestamp = 1710496800.0
        result = InnonetDataUpdateCoordinator._stat_start_as_datetime(timestamp)
        assert result is not None
        assert result.year == 2024
        assert result.month == 3
        assert result.day == 15
        assert result.hour == 10


class TestBuildHourlyStatistics:
    """Tests für _build_hourly_statistics.

    _build_hourly_statistics ist eine Instanzmethode, nutzt self aber nicht.
    Zum Erzeugen des Coordinators braucht async_get_clientsession eine laufende
    Event-Loop, daher sind diese Tests async und nutzen die hass-Fixture.
    """

    async def test_empty_data(self, hass, coordinator):
        """Leere Rohdaten liefern keine Statistiken."""
        result = coordinator._build_hourly_statistics({})
        assert result == []

    async def test_no_data_key(self, hass, coordinator):
        """Ein fehlender Data-Key liefert keine Statistiken."""
        result = coordinator._build_hourly_statistics({"other_key": []})
        assert result == []

    async def test_single_valid_point(self, hass, coordinator):
        """Ein einzelner gültiger 15-Minuten-Punkt erzeugt einen Stunden-Bucket."""
        raw_data = {
            "Data": [
                {
                    "Flag": 9,  # FLAG_VALID
                    "Value": 0.25,
                    "From": "2024-03-15T10:00:00+01:00",
                }
            ]
        }
        result = coordinator._build_hourly_statistics(raw_data)
        assert len(result) == 1
        assert result[0]["state"] == 0.25
        # Start ist der Stunden-Bucket in UTC mit minute=0
        assert result[0]["start"].hour == 9  # 10:00 MEZ = 09:00 UTC
        assert result[0]["start"].minute == 0

    async def test_multiple_points_same_hour(self, hass, coordinator):
        """Mehrere 15-Minuten-Punkte in derselben Stunde werden summiert."""
        raw_data = {
            "Data": [
                {"Flag": 9, "Value": 0.25, "From": "2024-03-15T10:00:00+01:00"},
                {"Flag": 9, "Value": 0.25, "From": "2024-03-15T10:15:00+01:00"},
                {"Flag": 9, "Value": 0.25, "From": "2024-03-15T10:30:00+01:00"},
                {"Flag": 9, "Value": 0.25, "From": "2024-03-15T10:45:00+01:00"},
            ]
        }
        result = coordinator._build_hourly_statistics(raw_data)
        assert len(result) == 1
        assert result[0]["state"] == 1.0  # 4 x 0.25 = 1.0 kWh

    async def test_points_across_two_hours(self, hass, coordinator):
        """Punkte über zwei Stunden erzeugen zwei Buckets."""
        raw_data = {
            "Data": [
                {"Flag": 9, "Value": 0.5, "From": "2024-03-15T10:00:00+01:00"},
                {"Flag": 9, "Value": 0.5, "From": "2024-03-15T10:15:00+01:00"},
                {"Flag": 9, "Value": 0.3, "From": "2024-03-15T11:00:00+01:00"},
                {"Flag": 9, "Value": 0.3, "From": "2024-03-15T11:15:00+01:00"},
            ]
        }
        result = coordinator._build_hourly_statistics(raw_data)
        assert len(result) == 2
        assert result[0]["state"] == 1.0
        assert result[1]["state"] == 0.6

    async def test_invalid_flag_filtered(self, hass, coordinator):
        """Punkte mit ungültigem Flag werden ausgeschlossen."""
        raw_data = {
            "Data": [
                {"Flag": 9, "Value": 0.5, "From": "2024-03-15T10:00:00+01:00"},
                {"Flag": 19, "Value": 0.5, "From": "2024-03-15T10:15:00+01:00"},  # FLAG_INVALID
            ]
        }
        result = coordinator._build_hourly_statistics(raw_data)
        assert len(result) == 1
        assert result[0]["state"] == 0.5

    async def test_none_value_filtered(self, hass, coordinator):
        """Punkte mit None-Wert werden ausgeschlossen."""
        raw_data = {
            "Data": [
                {"Flag": 9, "Value": None, "From": "2024-03-15T10:00:00+01:00"},
                {"Flag": 9, "Value": 0.5, "From": "2024-03-15T10:15:00+01:00"},
            ]
        }
        result = coordinator._build_hourly_statistics(raw_data)
        assert len(result) == 1
        assert result[0]["state"] == 0.5

    async def test_zero_sum_excluded(self, hass, coordinator):
        """Stunden-Buckets mit Summe Null werden ausgeschlossen."""
        raw_data = {
            "Data": [
                {"Flag": 9, "Value": 0.0, "From": "2024-03-15T10:00:00+01:00"},
            ]
        }
        result = coordinator._build_hourly_statistics(raw_data)
        assert result == []

    async def test_rounding_to_6_decimals(self, hass, coordinator):
        """Werte werden auf sechs Nachkommastellen gerundet."""
        raw_data = {
            "Data": [
                {"Flag": 9, "Value": 0.123456789, "From": "2024-03-15T10:00:00+01:00"},
                {"Flag": 9, "Value": 0.123456789, "From": "2024-03-15T10:15:00+01:00"},
            ]
        }
        result = coordinator._build_hourly_statistics(raw_data)
        assert len(result) == 1
        # 0.123456789 + 0.123456789 = 0.246913578, gerundet auf 6 = 0.246914
        assert result[0]["state"] == 0.246914

    async def test_unparseable_from_filtered(self, hass, coordinator):
        """Punkte mit nicht parsebarem From-Zeitstempel werden ausgeschlossen."""
        raw_data = {
            "Data": [
                {"Flag": 9, "Value": 0.5, "From": "not-a-date"},
                {"Flag": 9, "Value": 0.5, "From": "2024-03-15T10:00:00+01:00"},
            ]
        }
        result = coordinator._build_hourly_statistics(raw_data)
        assert len(result) == 1
        assert result[0]["state"] == 0.5

    async def test_sorted_by_start(self, hass, coordinator):
        """Ergebnisse werden nach Startzeit sortiert."""
        raw_data = {
            "Data": [
                {"Flag": 9, "Value": 0.3, "From": "2024-03-15T11:00:00+01:00"},
                {"Flag": 9, "Value": 0.5, "From": "2024-03-15T10:00:00+01:00"},
            ]
        }
        result = coordinator._build_hourly_statistics(raw_data)
        assert len(result) == 2
        assert result[0]["start"] < result[1]["start"]
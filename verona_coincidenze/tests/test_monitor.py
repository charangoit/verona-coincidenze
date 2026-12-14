import csv
import datetime as dt
import os
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import MagicMock, patch
from zoneinfo import ZoneInfo

import requests

from verona_coincidenze.client import ViaggiaTrenoClient, format_viaggiatreno_timestamp
from verona_coincidenze.main import run_once
from verona_coincidenze.matcher import calculate_connections, parse_numeric_track
from verona_coincidenze.parser import filter_and_parse_trains
from verona_coincidenze.storage import StorageManager

ROME_TZ = ZoneInfo("Europe/Rome")


def _epoch_ms(year: int, month: int, day: int, hour: int, minute: int) -> int:
    return int(dt.datetime(year, month, day, hour, minute, tzinfo=ROME_TZ).timestamp() * 1000)


class TestTimestampFormatting(unittest.TestCase):
    def test_format_winter_cet(self) -> None:
        dt_cet = dt.datetime(2026, 12, 13, 15, 30, 0, tzinfo=ROME_TZ)
        formatted = format_viaggiatreno_timestamp(dt_cet)
        self.assertEqual(
            formatted,
            "Sun Dec 13 2026 15:30:00 GMT+0100 (Central European Standard Time)",
        )

    def test_format_summer_cest(self) -> None:
        dt_cest = dt.datetime(2026, 7, 15, 9, 5, 0, tzinfo=ROME_TZ)
        formatted = format_viaggiatreno_timestamp(dt_cest)
        self.assertEqual(
            formatted,
            "Wed Jul 15 2026 09:05:00 GMT+0200 (Central European Summer Time)",
        )


class TestClientErrorHandling(unittest.TestCase):
    def test_handles_timeout_and_logs(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            log_path = Path(tmpdir) / "test.log"
            client = ViaggiaTrenoClient(station_code="S02043", log_path=log_path)
            try:
                with patch("verona_coincidenze.client.requests.Session.get", side_effect=requests.Timeout("timed out")):
                    result = client.fetch_arrivals(dt.datetime(2026, 12, 13, 15, 30, tzinfo=ROME_TZ))
            finally:
                client.close()
            self.assertEqual(result, [])
            log_text = log_path.read_text(encoding="utf-8")
            self.assertIn("timed out", log_text)

    def test_handles_empty_and_invalid_json(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            log_path = Path(tmpdir) / "test.log"
            client = ViaggiaTrenoClient(station_code="S02043", log_path=log_path)
            try:
                empty_resp = MagicMock()
                empty_resp.status_code = 200
                empty_resp.text = ""
                empty_resp.raise_for_status.return_value = None

                with patch("verona_coincidenze.client.requests.Session.get", return_value=empty_resp):
                    self.assertEqual(client.fetch_departures(dt.datetime(2026, 12, 13, 15, 30, tzinfo=ROME_TZ)), [])

                bad_json_resp = MagicMock()
                bad_json_resp.status_code = 200
                bad_json_resp.text = "<html>502 Bad Gateway</html>"
                bad_json_resp.json.side_effect = ValueError("No JSON")
                bad_json_resp.raise_for_status.return_value = None

                with patch("verona_coincidenze.client.requests.Session.get", return_value=bad_json_resp):
                    self.assertEqual(client.fetch_arrivals(dt.datetime(2026, 12, 13, 15, 30, tzinfo=ROME_TZ)), [])

                dict_resp = MagicMock()
                dict_resp.status_code = 200
                dict_resp.text = '{"error": "unexpected"}'
                dict_resp.json.return_value = {"error": "unexpected"}
                dict_resp.raise_for_status.return_value = None

                with patch("verona_coincidenze.client.requests.Session.get", return_value=dict_resp):
                    self.assertEqual(client.fetch_arrivals(dt.datetime(2026, 12, 13, 15, 30, tzinfo=ROME_TZ)), [])
            finally:
                client.close()


class TestParserFiltering(unittest.TestCase):
    def test_filters_bidirectional_reg_and_rv_only(self) -> None:
        raw_arrivals = [
            {
                "numeroTreno": 2627,
                "categoria": "REG",
                "origine": "MILANO CENTRALE",
                "dataPartenzaTrenoAsDate": "2026-12-13",
                "orarioArrivo": _epoch_ms(2026, 12, 13, 15, 15),
                "ritardo": 5,
                "binarioProgrammatoArrivoDescrizione": "4",
                "binarioEffettivoArrivoDescrizione": "5",
            },
            {
                "numeroTreno": 9727,
                "categoria": "FR",  # Frecciarossa: must be ignored
                "origine": "MILANO CENTRALE",
                "dataPartenzaTrenoAsDate": "2026-12-13",
                "orarioArrivo": _epoch_ms(2026, 12, 13, 15, 20),
                "ritardo": 0,
            },
            {
                "numeroTreno": 2722,
                "categoria": "RV",
                "origine": "VENEZIA SANTA LUCIA",
                "dataPartenzaTrenoAsDate": "2026-12-13",
                "orarioArrivo": _epoch_ms(2026, 12, 13, 15, 30),
                "ritardo": 2,
                "binarioProgrammatoArrivoDescrizione": "6",
                "binarioEffettivoArrivoDescrizione": "6",
            },
            {
                "numeroTreno": 3844,
                "categoria": "REG",
                "origine": "BOLOGNA CENTRALE",  # Wrong origin: must be ignored
                "dataPartenzaTrenoAsDate": "2026-12-13",
                "orarioArrivo": _epoch_ms(2026, 12, 13, 15, 35),
                "ritardo": 0,
            },
        ]
        raw_departures = [
            {
                "numeroTreno": 2725,
                "categoria": "RV",
                "destinazione": "VENEZIA SANTA LUCIA",
                "dataPartenzaTrenoAsDate": "2026-12-13",
                "orarioPartenza": _epoch_ms(2026, 12, 13, 15, 25),
                "ritardo": 0,
                "binarioProgrammatoPartenzaDescrizione": "7",
                "binarioEffettivoPartenzaDescrizione": "7",
            },
            {
                "numeroTreno": 2636,
                "categoria": "REG",
                "destinazione": "MILANO CENTRALE",
                "dataPartenzaTrenoAsDate": "2026-12-13",
                "orarioPartenza": _epoch_ms(2026, 12, 13, 15, 43),
                "ritardo": 4,
                "binarioProgrammatoPartenzaDescrizione": "3",
                "binarioEffettivoPartenzaDescrizione": "3",
            },
        ]

        arrivals = filter_and_parse_trains(raw_arrivals, "ARRIVO")
        departures = filter_and_parse_trains(raw_departures, "PARTENZA")

        self.assertEqual(len(arrivals), 2)
        self.assertEqual(arrivals[0].direzione, "MI->VE")
        self.assertEqual(arrivals[0].numero_treno, 2627)
        self.assertEqual(arrivals[1].direzione, "VE->MI")
        self.assertEqual(arrivals[1].numero_treno, 2722)

        self.assertEqual(len(departures), 2)
        self.assertEqual(departures[0].direzione, "MI->VE")
        self.assertEqual(departures[1].direzione, "VE->MI")

    def test_accepts_venezia_s_lucia_alias(self) -> None:
        raw_arrivals = [
            {
                "numeroTreno": 3632,
                "categoria": "REG",
                "origine": "VENEZIA S.LUCIA",
                "dataPartenzaTrenoAsDate": "2026-12-14",
                "orarioArrivo": _epoch_ms(2026, 12, 14, 11, 20),
                "ritardo": 1,
            }
        ]
        raw_departures = [
            {
                "numeroTreno": 3513,
                "categoria": "REG",
                "destinazione": "VENEZIA S.LUCIA",
                "dataPartenzaTrenoAsDate": "2026-12-14",
                "orarioPartenza": _epoch_ms(2026, 12, 14, 11, 30),
                "ritardo": 0,
            }
        ]
        arrivals = filter_and_parse_trains(raw_arrivals, "ARRIVO")
        departures = filter_and_parse_trains(raw_departures, "PARTENZA")
        self.assertEqual(len(arrivals), 1)
        self.assertEqual(arrivals[0].direzione, "VE->MI")
        self.assertEqual(len(departures), 1)
        self.assertEqual(departures[0].direzione, "MI->VE")


class TestConnectionMatching(unittest.TestCase):
    def test_matches_first_departure_within_15_min_and_flags_persa(self) -> None:
        raw_arrivals = [
            # MI->VE arrives 15:15 + 8 min = 15:23
            {
                "numeroTreno": 2627,
                "categoria": "REG",
                "origine": "MILANO CENTRALE",
                "dataPartenzaTrenoAsDate": "2026-12-13",
                "orarioArrivo": _epoch_ms(2026, 12, 13, 15, 15),
                "ritardo": 8,
                "binarioProgrammatoArrivoDescrizione": "4",
                "binarioEffettivoArrivoDescrizione": "5",
            },
            # VE->MI arrives 15:30 + 2 min = 15:32
            {
                "numeroTreno": 2722,
                "categoria": "RV",
                "origine": "VENEZIA SANTA LUCIA",
                "dataPartenzaTrenoAsDate": "2026-12-13",
                "orarioArrivo": _epoch_ms(2026, 12, 13, 15, 30),
                "ritardo": 2,
                "binarioProgrammatoArrivoDescrizione": "1 OVEST",
                "binarioEffettivoArrivoDescrizione": "1 OVEST",
            },
        ]
        raw_departures = [
            # MI->VE departs 15:25 + 0 min = 15:25 -> real margin = 2 min (< 3 -> PERSA), track diff |5-8| = 3
            {
                "numeroTreno": 2725,
                "categoria": "RV",
                "destinazione": "VENEZIA SANTA LUCIA",
                "dataPartenzaTrenoAsDate": "2026-12-13",
                "orarioPartenza": _epoch_ms(2026, 12, 13, 15, 25),
                "ritardo": 0,
                "binarioProgrammatoPartenzaDescrizione": "8",
                "binarioEffettivoPartenzaDescrizione": "8",
            },
            # Later MI->VE departure at 15:29 (still within 15m, must NOT be picked because 15:25 is first)
            {
                "numeroTreno": 2727,
                "categoria": "REG",
                "destinazione": "VENEZIA SANTA LUCIA",
                "dataPartenzaTrenoAsDate": "2026-12-13",
                "orarioPartenza": _epoch_ms(2026, 12, 13, 15, 29),
                "ritardo": 0,
                "binarioProgrammatoPartenzaDescrizione": "9",
                "binarioEffettivoPartenzaDescrizione": "9",
            },
            # VE->MI departs 15:43 + 4 min = 15:47 -> real margin = 15 min (not PERSA), non-numeric arrival track -> None
            {
                "numeroTreno": 2636,
                "categoria": "REG",
                "destinazione": "MILANO CENTRALE",
                "dataPartenzaTrenoAsDate": "2026-12-13",
                "orarioPartenza": _epoch_ms(2026, 12, 13, 15, 43),
                "ritardo": 4,
                "binarioProgrammatoPartenzaDescrizione": "3",
                "binarioEffettivoPartenzaDescrizione": "3",
            },
            # VE->MI departs 16:00 (> 15 min after 15:30)
            {
                "numeroTreno": 2638,
                "categoria": "REG",
                "destinazione": "MILANO CENTRALE",
                "dataPartenzaTrenoAsDate": "2026-12-13",
                "orarioPartenza": _epoch_ms(2026, 12, 13, 16, 0),
                "ritardo": 0,
            },
        ]

        arrivals = filter_and_parse_trains(raw_arrivals, "ARRIVO")
        departures = filter_and_parse_trains(raw_departures, "PARTENZA")
        connections = calculate_connections(arrivals, departures)

        self.assertEqual(len(connections), 2)

        mi_ve = next(c for c in connections if c.direzione == "MI->VE")
        self.assertEqual(mi_ve.treno_arrivo, 2627)
        self.assertEqual(mi_ve.treno_partenza, 2725)
        self.assertEqual(mi_ve.margine_reale_min, 2)
        self.assertTrue(mi_ve.persa)
        self.assertEqual(mi_ve.distanza_binari, 3)

        ve_mi = next(c for c in connections if c.direzione == "VE->MI")
        self.assertEqual(ve_mi.treno_arrivo, 2722)
        self.assertEqual(ve_mi.treno_partenza, 2636)
        self.assertEqual(ve_mi.margine_reale_min, 15)
        self.assertFalse(ve_mi.persa)
        self.assertIsNone(ve_mi.distanza_binari)

    def test_parse_numeric_track(self) -> None:
        self.assertEqual(parse_numeric_track("12"), 12)
        self.assertEqual(parse_numeric_track(" 3 "), 3)
        self.assertIsNone(parse_numeric_track("1 OVEST"))
        self.assertIsNone(parse_numeric_track(None))

    def test_track_distance_falls_back_to_scheduled_track(self) -> None:
        raw_arrivals = [
            {
                "numeroTreno": 2627,
                "categoria": "REG",
                "origine": "MILANO CENTRALE",
                "dataPartenzaTrenoAsDate": "2026-12-13",
                "orarioArrivo": _epoch_ms(2026, 12, 13, 15, 15),
                "ritardo": 0,
                "binarioProgrammatoArrivoDescrizione": "4",
                "binarioEffettivoArrivoDescrizione": None,
            }
        ]
        raw_departures = [
            {
                "numeroTreno": 2725,
                "categoria": "RV",
                "destinazione": "VENEZIA SANTA LUCIA",
                "dataPartenzaTrenoAsDate": "2026-12-13",
                "orarioPartenza": _epoch_ms(2026, 12, 13, 15, 25),
                "ritardo": 0,
                "binarioProgrammatoPartenzaDescrizione": "9",
                "binarioEffettivoPartenzaDescrizione": None,
            }
        ]
        arrivals = filter_and_parse_trains(raw_arrivals, "ARRIVO")
        departures = filter_and_parse_trains(raw_departures, "PARTENZA")
        connections = calculate_connections(arrivals, departures)
        self.assertEqual(len(connections), 1)
        self.assertEqual(connections[0].distanza_binari, 5)


class TestStorageUpsertAndCsv(unittest.TestCase):
    def test_upsert_idempotency_and_csv_export(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = Path(tmpdir) / "verona_coincidenze.db"
            csv_path = Path(tmpdir) / "report_coincidenze.csv"
            storage = StorageManager(db_path=db_path, csv_path=csv_path)

            raw_arr_1 = [
                {
                    "numeroTreno": 2627,
                    "categoria": "REG",
                    "origine": "MILANO CENTRALE",
                    "dataPartenzaTrenoAsDate": "2026-12-13",
                    "orarioArrivo": _epoch_ms(2026, 12, 13, 15, 15),
                    "ritardo": 2,
                    "binarioProgrammatoArrivoDescrizione": "4",
                    "binarioEffettivoArrivoDescrizione": "4",
                }
            ]
            raw_dep_1 = [
                {
                    "numeroTreno": 2725,
                    "categoria": "RV",
                    "destinazione": "VENEZIA SANTA LUCIA",
                    "dataPartenzaTrenoAsDate": "2026-12-13",
                    "orarioPartenza": _epoch_ms(2026, 12, 13, 15, 25),
                    "ritardo": 0,
                    "binarioProgrammatoPartenzaDescrizione": "8",
                    "binarioEffettivoPartenzaDescrizione": "8",
                }
            ]

            arr1 = filter_and_parse_trains(raw_arr_1, "ARRIVO")
            dep1 = filter_and_parse_trains(raw_dep_1, "PARTENZA")
            conn1 = calculate_connections(arr1, dep1)
            storage.save_all(arr1 + dep1, conn1)
            storage.export_csv()

            # Second run same day: arrival delay worsens to 9 min and track changes to 6
            raw_arr_2 = [
                {
                    "numeroTreno": 2627,
                    "categoria": "REG",
                    "origine": "MILANO CENTRALE",
                    "dataPartenzaTrenoAsDate": "2026-12-13",
                    "orarioArrivo": _epoch_ms(2026, 12, 13, 15, 15),
                    "ritardo": 9,
                    "binarioProgrammatoArrivoDescrizione": "4",
                    "binarioEffettivoArrivoDescrizione": "6",
                }
            ]
            arr2 = filter_and_parse_trains(raw_arr_2, "ARRIVO")
            conn2 = calculate_connections(arr2, dep1)
            storage.save_all(arr2 + dep1, conn2)
            storage.export_csv()

            with closing(sqlite3.connect(db_path)) as conn:
                train_count = conn.execute("SELECT COUNT(*) FROM treni").fetchone()[0]
                conn_count = conn.execute("SELECT COUNT(*) FROM coincidenze").fetchone()[0]
                arr_row = conn.execute(
                    "SELECT ritardo_min, binario_effettivo FROM treni WHERE numero_treno = 2627"
                ).fetchone()
                conn_row = conn.execute(
                    "SELECT margine_reale_min, persa, distanza_binari FROM coincidenze"
                ).fetchone()

            self.assertEqual(train_count, 2)
            self.assertEqual(conn_count, 1)
            self.assertEqual(arr_row, (9, "6"))
            self.assertEqual(conn_row, (1, 1, 2))

            with open(csv_path, newline="", encoding="utf-8") as fh:
                rows = list(csv.DictReader(fh))
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["direzione"], "MI->VE")
            self.assertEqual(rows[0]["persa"], "True")
            self.assertEqual(rows[0]["distanza_binari"], "2")

    def test_run_once_matches_across_historical_db_records(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = Path(tmpdir) / "verona_coincidenze.db"
            csv_path = Path(tmpdir) / "report_coincidenze.csv"
            log_path = Path(tmpdir) / "test.log"
            moment = dt.datetime(2026, 12, 13, 15, 45, tzinfo=ROME_TZ)

            # Run 1: departure is on live board, arrival not yet in DB
            dep_only = [
                {
                    "numeroTreno": 2725,
                    "categoria": "RV",
                    "destinazione": "VENEZIA SANTA LUCIA",
                    "dataPartenzaTrenoAsDate": "2026-12-13",
                    "orarioPartenza": _epoch_ms(2026, 12, 13, 15, 25),
                    "ritardo": 0,
                    "binarioProgrammatoPartenzaDescrizione": "8",
                }
            ]
            with (
                patch("verona_coincidenze.main.ViaggiaTrenoClient.fetch_arrivals", return_value=[]),
                patch("verona_coincidenze.main.ViaggiaTrenoClient.fetch_departures", return_value=dep_only),
            ):
                trains_1, conns_1 = run_once(
                    station_code="S02430",
                    db_path=db_path,
                    csv_path=csv_path,
                    log_path=log_path,
                    moment=moment,
                )
            self.assertEqual((trains_1, conns_1), (1, 0))

            # Run 2: departure has disappeared from live board, late arrival now appears
            arr_only = [
                {
                    "numeroTreno": 2627,
                    "categoria": "REG",
                    "origine": "MILANO CENTRALE",
                    "dataPartenzaTrenoAsDate": "2026-12-13",
                    "orarioArrivo": _epoch_ms(2026, 12, 13, 15, 15),
                    "ritardo": 20,
                    "binarioProgrammatoArrivoDescrizione": "4",
                }
            ]
            with (
                patch("verona_coincidenze.main.ViaggiaTrenoClient.fetch_arrivals", return_value=arr_only),
                patch("verona_coincidenze.main.ViaggiaTrenoClient.fetch_departures", return_value=[]),
            ):
                trains_2, conns_2 = run_once(
                    station_code="S02430",
                    db_path=db_path,
                    csv_path=csv_path,
                    log_path=log_path,
                    moment=moment,
                )
            self.assertEqual((trains_2, conns_2), (1, 1))

            with open(csv_path, newline="", encoding="utf-8") as fh:
                rows = list(csv.DictReader(fh))
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["treno_arrivo"], "2627")
            self.assertEqual(rows[0]["treno_partenza"], "2725")
            self.assertEqual(rows[0]["margine_reale_min"], "-10")
            self.assertEqual(rows[0]["persa"], "True")
            self.assertEqual(rows[0]["distanza_binari"], "4")


if __name__ == "__main__":
    unittest.main()

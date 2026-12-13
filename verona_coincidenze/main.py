"""Entrypoint CLI per il monitoraggio delle coincidenze a Verona Porta Nuova."""

import argparse
import datetime as dt
import logging
from pathlib import Path
from typing import Optional

from .client import ViaggiaTrenoClient
from .config import (
    DEFAULT_CSV_PATH,
    DEFAULT_DB_PATH,
    DEFAULT_LOG_PATH,
    ROME_TZ,
    STATION_CODE,
)
from .matcher import calculate_connections
from .parser import filter_and_parse_trains
from .storage import StorageManager


def run_once(
    station_code: str = STATION_CODE,
    db_path: Path = DEFAULT_DB_PATH,
    csv_path: Path = DEFAULT_CSV_PATH,
    log_path: Path = DEFAULT_LOG_PATH,
    moment: Optional[dt.datetime] = None,
) -> tuple[int, int]:
    """Esegue un ciclo completo: fetch -> parse -> match -> persist -> export."""
    client = ViaggiaTrenoClient(station_code=station_code, log_path=log_path)
    try:
        storage = StorageManager(db_path=db_path, csv_path=csv_path)

        raw_arrivals = client.fetch_arrivals(moment)
        raw_departures = client.fetch_departures(moment)

        arrivals = filter_and_parse_trains(raw_arrivals, "ARRIVO")
        departures = filter_and_parse_trains(raw_departures, "PARTENZA")
        all_trains = arrivals + departures

        storage.save_all(all_trains, [])

        ref_dt = moment.astimezone(ROME_TZ) if moment else dt.datetime.now(ROME_TZ)
        target_dates = {t.data for t in all_trains} | {ref_dt.strftime("%Y-%m-%d")}
        db_arrivals, db_departures = storage.load_trains_by_dates(target_dates)

        connections = calculate_connections(db_arrivals, db_departures)
        storage.save_all([], connections)
        storage.export_csv()

        client.logger.info(
            "Ciclo completato (%s): %d treni filtrati, %d coincidenze calcolate.",
            station_code,
            len(all_trains),
            len(connections),
        )
        return len(all_trains), len(connections)
    finally:
        client.close()


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Monitoraggio coincidenze regionali MI<->VE a Verona Porta Nuova."
    )
    parser.add_argument("--station", default=STATION_CODE, help="Codice stazione ViaggiaTreno (default: S02043)")
    parser.add_argument("--db", type=Path, default=DEFAULT_DB_PATH, help="Percorso database SQLite")
    parser.add_argument("--csv", type=Path, default=DEFAULT_CSV_PATH, help="Percorso report CSV")
    parser.add_argument("--log", type=Path, default=DEFAULT_LOG_PATH, help="Percorso file di log")
    parser.add_argument(
        "--timestamp",
        default=None,
        help="Timestamp ISO opzionale per test (es. 2026-12-13T15:30:00)",
    )
    return parser.parse_args()


def main() -> int:
    args = _parse_args()
    moment: Optional[dt.datetime] = None
    if args.timestamp:
        moment = dt.datetime.fromisoformat(args.timestamp)
        if moment.tzinfo is None:
            moment = moment.replace(tzinfo=ROME_TZ)

    try:
        trains_count, conn_count = run_once(
            station_code=args.station,
            db_path=args.db,
            csv_path=args.csv,
            log_path=args.log,
            moment=moment,
        )
        print(f"Completato: {trains_count} treni salvati, {conn_count} coincidenze esportate in {args.csv}")
        return 0
    except Exception as exc:
        logging.exception("Errore inatteso durante l'esecuzione: %s", exc)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())

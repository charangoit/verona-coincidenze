"""Persistenza idempotente su SQLite ed export CSV."""

import csv
import os
import sqlite3
import tempfile
from contextlib import closing
from pathlib import Path

from .config import DEFAULT_CSV_PATH, DEFAULT_DB_PATH
from .models import ConnectionRecord, TrainRecord

_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS treni (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    data TEXT NOT NULL,
    direzione TEXT NOT NULL,
    tipo TEXT NOT NULL,
    numero_treno INTEGER NOT NULL,
    categoria TEXT NOT NULL,
    origine_destinazione TEXT NOT NULL,
    orario_programmato TEXT NOT NULL,
    ritardo_min INTEGER NOT NULL,
    orario_effettivo TEXT NOT NULL,
    binario_programmato TEXT,
    binario_effettivo TEXT,
    updated_at TEXT NOT NULL DEFAULT (datetime('now')),
    UNIQUE(data, numero_treno, tipo)
);

CREATE TABLE IF NOT EXISTS coincidenze (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    data TEXT NOT NULL,
    direzione TEXT NOT NULL,
    treno_arrivo INTEGER NOT NULL,
    categoria_arrivo TEXT NOT NULL,
    orario_arrivo_prog TEXT NOT NULL,
    ritardo_arrivo_min INTEGER NOT NULL,
    orario_arrivo_eff TEXT NOT NULL,
    binario_arrivo_eff TEXT,
    treno_partenza INTEGER NOT NULL,
    categoria_partenza TEXT NOT NULL,
    orario_partenza_prog TEXT NOT NULL,
    ritardo_partenza_min INTEGER NOT NULL,
    orario_partenza_eff TEXT NOT NULL,
    binario_partenza_eff TEXT,
    margine_reale_min INTEGER NOT NULL,
    persa INTEGER NOT NULL,
    distanza_binari INTEGER,
    updated_at TEXT NOT NULL DEFAULT (datetime('now')),
    UNIQUE(data, direzione, treno_arrivo, treno_partenza)
);
"""

_UPSERT_TRAIN_SQL = """
INSERT INTO treni (
    data, direzione, tipo, numero_treno, categoria, origine_destinazione,
    orario_programmato, ritardo_min, orario_effettivo,
    binario_programmato, binario_effettivo, updated_at
) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, datetime('now'))
ON CONFLICT(data, numero_treno, tipo) DO UPDATE SET
    direzione = excluded.direzione,
    categoria = excluded.categoria,
    origine_destinazione = excluded.origine_destinazione,
    orario_programmato = excluded.orario_programmato,
    ritardo_min = excluded.ritardo_min,
    orario_effettivo = excluded.orario_effettivo,
    binario_programmato = excluded.binario_programmato,
    binario_effettivo = excluded.binario_effettivo,
    updated_at = datetime('now');
"""

_UPSERT_CONNECTION_SQL = """
INSERT INTO coincidenze (
    data, direzione,
    treno_arrivo, categoria_arrivo, orario_arrivo_prog, ritardo_arrivo_min, orario_arrivo_eff, binario_arrivo_eff,
    treno_partenza, categoria_partenza, orario_partenza_prog, ritardo_partenza_min, orario_partenza_eff, binario_partenza_eff,
    margine_reale_min, persa, distanza_binari, updated_at
) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, datetime('now'))
ON CONFLICT(data, direzione, treno_arrivo, treno_partenza) DO UPDATE SET
    categoria_arrivo = excluded.categoria_arrivo,
    orario_arrivo_prog = excluded.orario_arrivo_prog,
    ritardo_arrivo_min = excluded.ritardo_arrivo_min,
    orario_arrivo_eff = excluded.orario_arrivo_eff,
    binario_arrivo_eff = excluded.binario_arrivo_eff,
    categoria_partenza = excluded.categoria_partenza,
    orario_partenza_prog = excluded.orario_partenza_prog,
    ritardo_partenza_min = excluded.ritardo_partenza_min,
    orario_partenza_eff = excluded.orario_partenza_eff,
    binario_partenza_eff = excluded.binario_partenza_eff,
    margine_reale_min = excluded.margine_reale_min,
    persa = excluded.persa,
    distanza_binari = excluded.distanza_binari,
    updated_at = datetime('now');
"""

_CSV_COLUMNS = [
    "data",
    "direzione",
    "treno_arrivo",
    "categoria_arrivo",
    "orario_arrivo_prog",
    "ritardo_arrivo_min",
    "orario_arrivo_eff",
    "binario_arrivo_eff",
    "treno_partenza",
    "categoria_partenza",
    "orario_partenza_prog",
    "ritardo_partenza_min",
    "orario_partenza_eff",
    "binario_partenza_eff",
    "margine_reale_min",
    "persa",
    "distanza_binari",
]


class StorageManager:
    """Gestisce il database SQLite e l'export atomico in CSV."""

    def __init__(
        self,
        db_path: Path = DEFAULT_DB_PATH,
        csv_path: Path = DEFAULT_CSV_PATH,
    ) -> None:
        self.db_path = Path(db_path)
        self.csv_path = Path(csv_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.csv_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, timeout=10.0)
        conn.execute("PRAGMA journal_mode=WAL;")
        return conn

    def _init_db(self) -> None:
        with closing(self._connect()) as conn:
            with conn:
                conn.executescript(_SCHEMA_SQL)

    def save_all(self, trains: list[TrainRecord], connections: list[ConnectionRecord]) -> None:
        """Esegue l'UPSERT di treni e coincidenze in una singola transazione."""
        with closing(self._connect()) as conn:
            with conn:
                if trains:
                    conn.executemany(
                        _UPSERT_TRAIN_SQL,
                        [
                            (
                                t.data,
                                t.direzione,
                                t.tipo,
                                t.numero_treno,
                                t.categoria,
                                t.origine_destinazione,
                                t.orario_programmato,
                                t.ritardo_min,
                                t.orario_effettivo,
                                t.binario_programmato,
                                t.binario_effettivo,
                            )
                            for t in trains
                        ],
                    )
                if connections:
                    conn.executemany(
                        _UPSERT_CONNECTION_SQL,
                        [
                            (
                                c.data,
                                c.direzione,
                                c.treno_arrivo,
                                c.categoria_arrivo,
                                c.orario_arrivo_prog,
                                c.ritardo_arrivo_min,
                                c.orario_arrivo_eff,
                                c.binario_arrivo_eff,
                                c.treno_partenza,
                                c.categoria_partenza,
                                c.orario_partenza_prog,
                                c.ritardo_partenza_min,
                                c.orario_partenza_eff,
                                c.binario_partenza_eff,
                                c.margine_reale_min,
                                1 if c.persa else 0,
                                c.distanza_binari,
                            )
                            for c in connections
                        ],
                    )

    def load_trains_by_dates(self, dates: set[str]) -> tuple[list[TrainRecord], list[TrainRecord]]:
        """Carica dal DB tutti gli arrivi e le partenze per le date indicate."""
        if not dates:
            return [], []

        placeholders = ", ".join("?" for _ in dates)
        query = (
            "SELECT data, direzione, tipo, numero_treno, categoria, origine_destinazione, "
            "orario_programmato, ritardo_min, orario_effettivo, binario_programmato, binario_effettivo "
            f"FROM treni WHERE data IN ({placeholders}) ORDER BY orario_programmato ASC"
        )
        with closing(self._connect()) as conn:
            rows = conn.execute(query, tuple(sorted(dates))).fetchall()

        arrivals: list[TrainRecord] = []
        departures: list[TrainRecord] = []
        for row in rows:
            record = TrainRecord(
                data=row[0],
                direzione=row[1],
                tipo=row[2],
                numero_treno=row[3],
                categoria=row[4],
                origine_destinazione=row[5],
                orario_programmato=row[6],
                ritardo_min=row[7],
                orario_effettivo=row[8],
                binario_programmato=row[9],
                binario_effettivo=row[10],
            )
            if record.tipo == "ARRIVO":
                arrivals.append(record)
            elif record.tipo == "PARTENZA":
                departures.append(record)
        return arrivals, departures

    def export_csv(self) -> Path:
        """Esporta la tabella coincidenze in un file CSV pulito in modo atomico."""
        query = (
            "SELECT "
            + ", ".join(_CSV_COLUMNS)
            + " FROM coincidenze ORDER BY data DESC, orario_arrivo_prog ASC, direzione ASC"
        )
        with closing(self._connect()) as conn:
            rows = conn.execute(query).fetchall()

        fd, tmp_name = tempfile.mkstemp(
            dir=str(self.csv_path.parent),
            prefix=".tmp_coincidenze_",
            suffix=".csv",
        )
        try:
            with os.fdopen(fd, "w", newline="", encoding="utf-8") as fh:
                writer = csv.writer(fh)
                writer.writerow(_CSV_COLUMNS)
                for row in rows:
                    row_list = list(row)
                    persa_idx = _CSV_COLUMNS.index("persa")
                    row_list[persa_idx] = "True" if row_list[persa_idx] else "False"
                    writer.writerow(["" if v is None else v for v in row_list])
            os.replace(tmp_name, self.csv_path)
        except Exception:
            if os.path.exists(tmp_name):
                os.remove(tmp_name)
            raise

        return self.csv_path

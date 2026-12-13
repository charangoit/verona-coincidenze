"""Calcolo delle coincidenze bidirezionali e valutazione criticita'."""

import datetime as dt
from typing import Optional

from .config import MAX_CONNECTION_WINDOW_MIN, MISSED_MARGIN_MIN
from .models import ConnectionRecord, TrainRecord


def parse_numeric_track(track: Optional[str]) -> Optional[int]:
    """Converte il binario in intero solo se puramente numerico."""
    if track is None:
        return None
    cleaned = track.strip()
    if cleaned.isdigit():
        return int(cleaned)
    return None


def _compute_track_distance(arr_track: Optional[str], dep_track: Optional[str]) -> Optional[int]:
    arr_num = parse_numeric_track(arr_track)
    dep_num = parse_numeric_track(dep_track)
    if arr_num is None or dep_num is None:
        return None
    return abs(arr_num - dep_num)


def calculate_connections(
    arrivals: list[TrainRecord],
    departures: list[TrainRecord],
    max_window_min: int = MAX_CONNECTION_WINDOW_MIN,
    missed_margin_min: int = MISSED_MARGIN_MIN,
) -> list[ConnectionRecord]:
    """Accoppia ogni arrivo con la prima partenza utile entro max_window_min nella stessa direzione."""
    connections: list[ConnectionRecord] = []

    sorted_departures = sorted(
        departures,
        key=lambda d: dt.datetime.fromisoformat(d.orario_programmato),
    )

    for arr in arrivals:
        arr_sched = dt.datetime.fromisoformat(arr.orario_programmato)
        arr_eff = dt.datetime.fromisoformat(arr.orario_effettivo)

        matched_dep: Optional[TrainRecord] = None
        for dep in sorted_departures:
            if dep.direzione != arr.direzione:
                continue
            dep_sched = dt.datetime.fromisoformat(dep.orario_programmato)
            sched_diff_min = (dep_sched - arr_sched).total_seconds() / 60.0
            if 0.0 <= sched_diff_min <= max_window_min:
                matched_dep = dep
                break

        if matched_dep is None:
            continue

        dep_eff = dt.datetime.fromisoformat(matched_dep.orario_effettivo)
        margine_reale_min = int(round((dep_eff - arr_eff).total_seconds() / 60.0))
        persa = margine_reale_min < missed_margin_min
        distanza_binari = _compute_track_distance(
            arr.binario_effettivo or arr.binario_programmato,
            matched_dep.binario_effettivo or matched_dep.binario_programmato,
        )

        connections.append(
            ConnectionRecord(
                data=arr.data,
                direzione=arr.direzione,
                treno_arrivo=arr.numero_treno,
                categoria_arrivo=arr.categoria,
                orario_arrivo_prog=arr.orario_programmato,
                ritardo_arrivo_min=arr.ritardo_min,
                orario_arrivo_eff=arr.orario_effettivo,
                binario_arrivo_eff=arr.binario_effettivo,
                treno_partenza=matched_dep.numero_treno,
                categoria_partenza=matched_dep.categoria,
                orario_partenza_prog=matched_dep.orario_programmato,
                ritardo_partenza_min=matched_dep.ritardo_min,
                orario_partenza_eff=matched_dep.orario_effettivo,
                binario_partenza_eff=matched_dep.binario_effettivo,
                margine_reale_min=margine_reale_min,
                persa=persa,
                distanza_binari=distanza_binari,
            )
        )

    return connections

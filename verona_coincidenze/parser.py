"""Parsing e filtraggio bidirezionale dei treni regionali."""

import datetime as dt
import logging
from typing import Any, Optional

from .config import (
    ALLOWED_CATEGORIES,
    ROME_TZ,
    STATION_MILANO_ALIASES,
    STATION_VENEZIA_ALIASES,
)
from .models import TrainRecord

logger = logging.getLogger("verona_coincidenze.parser")


def _clean_text(value: Any) -> str:
    if value is None:
        return ""
    return str(value).strip()


def _clean_optional(value: Any) -> Optional[str]:
    text = _clean_text(value)
    return text if text else None


def _resolve_direction(tipo: str, origine: str, destinazione: str) -> Optional[tuple[str, str]]:
    """Restituisce (direzione, origine_destinazione) se il treno appartiene alle tratte monitorate."""
    if tipo == "ARRIVO":
        if origine in STATION_MILANO_ALIASES:
            return "MI->VE", origine
        if origine in STATION_VENEZIA_ALIASES:
            return "VE->MI", origine
        return None

    if tipo == "PARTENZA":
        if destinazione in STATION_VENEZIA_ALIASES:
            return "MI->VE", destinazione
        if destinazione in STATION_MILANO_ALIASES:
            return "VE->MI", destinazione
        return None

    return None


def _parse_scheduled_datetime(item: dict[str, Any], tipo: str) -> Optional[dt.datetime]:
    epoch_key = "orarioArrivo" if tipo == "ARRIVO" else "orarioPartenza"
    epoch_ms = item.get(epoch_key)
    if isinstance(epoch_ms, (int, float)):
        return dt.datetime.fromtimestamp(epoch_ms / 1000.0, tz=ROME_TZ)

    comp_key = "compOrarioArrivo" if tipo == "ARRIVO" else "compOrarioPartenza"
    comp_time = _clean_text(item.get(comp_key))
    date_str = _clean_text(item.get("dataPartenzaTrenoAsDate"))
    if comp_time and date_str:
        try:
            naive = dt.datetime.strptime(f"{date_str} {comp_time}", "%Y-%m-%d %H:%M")
            return naive.replace(tzinfo=ROME_TZ)
        except ValueError:
            return None
    return None


def _parse_single_train(item: dict[str, Any], tipo: str) -> Optional[TrainRecord]:
    categoria = _clean_text(item.get("categoria") or item.get("categoriaDescrizione")).upper()
    if categoria not in ALLOWED_CATEGORIES:
        return None

    origine = _clean_text(item.get("origine")).upper()
    destinazione = _clean_text(item.get("destinazione")).upper()
    direction_info = _resolve_direction(tipo, origine, destinazione)
    if direction_info is None:
        return None
    direzione, origine_destinazione = direction_info

    numero_raw = item.get("numeroTreno")
    try:
        numero_treno = int(numero_raw)
    except (TypeError, ValueError):
        logger.warning("Record scartato per numeroTreno non valido: %r", numero_raw)
        return None

    sched_dt = _parse_scheduled_datetime(item, tipo)
    if sched_dt is None:
        logger.warning("Record %s scartato: orario programmato mancante", numero_treno)
        return None

    ritardo_raw = item.get("ritardo")
    try:
        ritardo_min = int(ritardo_raw) if ritardo_raw is not None else 0
    except (TypeError, ValueError):
        ritardo_min = 0

    eff_dt = sched_dt + dt.timedelta(minutes=ritardo_min)

    if tipo == "ARRIVO":
        bin_prog = _clean_optional(item.get("binarioProgrammatoArrivoDescrizione"))
        bin_eff = _clean_optional(item.get("binarioEffettivoArrivoDescrizione"))
    else:
        bin_prog = _clean_optional(item.get("binarioProgrammatoPartenzaDescrizione"))
        bin_eff = _clean_optional(item.get("binarioEffettivoPartenzaDescrizione"))

    data_str = _clean_text(item.get("dataPartenzaTrenoAsDate")) or sched_dt.strftime("%Y-%m-%d")

    return TrainRecord(
        data=data_str,
        direzione=direzione,
        tipo=tipo,
        numero_treno=numero_treno,
        categoria=categoria,
        origine_destinazione=origine_destinazione,
        orario_programmato=sched_dt.isoformat(),
        ritardo_min=ritardo_min,
        orario_effettivo=eff_dt.isoformat(),
        binario_programmato=bin_prog,
        binario_effettivo=bin_eff,
    )


def filter_and_parse_trains(raw_items: list[dict[str, Any]], tipo: str) -> list[TrainRecord]:
    """Filtra i treni REG/RV nelle direzioni MI->VE e VE->MI e li normalizza."""
    results: list[TrainRecord] = []
    for item in raw_items:
        parsed = _parse_single_train(item, tipo)
        if parsed is not None:
            results.append(parsed)
    return results

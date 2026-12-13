"""Client HTTP per le API REST pubbliche di ViaggiaTreno."""

import datetime as dt
import logging
from pathlib import Path
from typing import Any, Optional
from urllib.parse import quote

import requests

from .config import (
    BASE_URL,
    DEFAULT_LOG_PATH,
    DEFAULT_USER_AGENT,
    REQUEST_TIMEOUT_SEC,
    ROME_TZ,
    STATION_CODE,
)

_WEEKDAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
_MONTHS = (
    "",
    "Jan",
    "Feb",
    "Mar",
    "Apr",
    "May",
    "Jun",
    "Jul",
    "Aug",
    "Sep",
    "Oct",
    "Nov",
    "Dec",
)


def format_viaggiatreno_timestamp(moment: Optional[dt.datetime] = None) -> str:
    """Formatta un datetime nel formato JS atteso da ViaggiaTreno (indipendente dal locale)."""
    if moment is None:
        aware = dt.datetime.now(ROME_TZ)
    elif moment.tzinfo is None:
        aware = moment.replace(tzinfo=ROME_TZ)
    else:
        aware = moment.astimezone(ROME_TZ)

    offset = aware.utcoffset() or dt.timedelta(hours=1)
    total_minutes = int(offset.total_seconds() // 60)
    sign = "+" if total_minutes >= 0 else "-"
    abs_minutes = abs(total_minutes)
    hh, mm = divmod(abs_minutes, 60)

    is_dst = bool(aware.dst() and aware.dst() != dt.timedelta(0))
    tz_label = (
        "Central European Summer Time" if is_dst else "Central European Standard Time"
    )

    weekday = _WEEKDAYS[aware.weekday()]
    month = _MONTHS[aware.month]
    return (
        f"{weekday} {month} {aware.day:02d} {aware.year} "
        f"{aware.hour:02d}:{aware.minute:02d}:{aware.second:02d} "
        f"GMT{sign}{hh:02d}{mm:02d} ({tz_label})"
    )


def _build_logger(log_path: Path) -> logging.Logger:
    log_path.parent.mkdir(parents=True, exist_ok=True)
    logger = logging.getLogger(f"verona_coincidenze.client.{log_path}")
    logger.setLevel(logging.INFO)
    if not logger.handlers:
        handler = logging.FileHandler(log_path, encoding="utf-8")
        formatter = logging.Formatter("%(asctime)s [%(levelname)s] %(message)s")
        handler.setFormatter(formatter)
        logger.addHandler(handler)
    return logger


class ViaggiaTrenoClient:
    """Client resiliente per interrogare arrivi e partenze da ViaggiaTreno."""

    def __init__(
        self,
        station_code: str = STATION_CODE,
        timeout: int = REQUEST_TIMEOUT_SEC,
        user_agent: str = DEFAULT_USER_AGENT,
        log_path: Path = DEFAULT_LOG_PATH,
    ) -> None:
        self.station_code = station_code
        self.timeout = timeout
        self.session = requests.Session()
        self.session.headers.update({"User-Agent": user_agent, "Accept": "application/json"})
        self.logger = _build_logger(log_path)

    def _fetch_endpoint(self, endpoint: str, moment: Optional[dt.datetime] = None) -> list[dict[str, Any]]:
        formatted_ts = format_viaggiatreno_timestamp(moment)
        encoded_ts = quote(formatted_ts, safe="")
        url = f"{BASE_URL}/{endpoint}/{self.station_code}/{encoded_ts}"

        try:
            response = self.session.get(url, timeout=self.timeout)
            response.raise_for_status()
        except requests.RequestException as exc:
            self.logger.error("Errore di rete su %s: %s", endpoint, exc)
            return []

        if not response.text or not response.text.strip():
            self.logger.warning("Risposta vuota da ViaggiaTreno su %s (%s)", endpoint, self.station_code)
            return []

        try:
            payload = response.json()
        except ValueError as exc:
            self.logger.error("JSON non valido su %s: %s", endpoint, exc)
            return []

        if not isinstance(payload, list):
            self.logger.error("Formato JSON inatteso su %s: atteso list, ricevuto %s", endpoint, type(payload).__name__)
            return []

        return [item for item in payload if isinstance(item, dict)]

    def fetch_arrivals(self, moment: Optional[dt.datetime] = None) -> list[dict[str, Any]]:
        """Scarica la lista grezza degli arrivi per la stazione configurata."""
        return self._fetch_endpoint("arrivi", moment)

    def fetch_departures(self, moment: Optional[dt.datetime] = None) -> list[dict[str, Any]]:
        """Scarica la lista grezza delle partenze per la stazione configurata."""
        return self._fetch_endpoint("partenze", moment)

    def close(self) -> None:
        """Chiude la sessione HTTP e i file handler del logger."""
        self.session.close()
        for handler in list(self.logger.handlers):
            handler.close()
            self.logger.removeHandler(handler)

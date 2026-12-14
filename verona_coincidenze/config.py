"""Configurazione e costanti per il monitoraggio ViaggiaTreno."""

from pathlib import Path
from zoneinfo import ZoneInfo

BASE_DIR = Path(__file__).resolve().parent

STATION_CODE = "S02043"
BASE_URL = "http://www.viaggiatreno.it/infomobilita/resteasy/viaggiatreno"

DEFAULT_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/131.0.0.0 Safari/537.36"
)
REQUEST_TIMEOUT_SEC = 15

ROME_TZ = ZoneInfo("Europe/Rome")

ALLOWED_CATEGORIES = frozenset({"REG", "RV"})

STATION_MILANO = "MILANO CENTRALE"
STATION_VENEZIA = "VENEZIA SANTA LUCIA"

STATION_MILANO_ALIASES = frozenset({STATION_MILANO})
STATION_VENEZIA_ALIASES = frozenset({
    STATION_VENEZIA,
    "VENEZIA S.LUCIA",
    "VENEZIA S. LUCIA",
})

MAX_CONNECTION_WINDOW_MIN = 15
MISSED_MARGIN_MIN = 3

DEFAULT_DB_PATH = BASE_DIR / "verona_coincidenze.db"
DEFAULT_CSV_PATH = BASE_DIR / "report_coincidenze.csv"
DEFAULT_LOG_PATH = BASE_DIR / "verona_coincidenze.log"

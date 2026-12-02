"""Stała konfiguracja pipeline'u (adresy BIP, ID kategorii Liferay, modele, ścieżki)."""
import os
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = REPO_ROOT / "data"
GEO_DIR = DATA_DIR / "geo"
SITE_DIR = REPO_ROOT / "docs"
MAP_DIR = SITE_DIR            # mapa jest stroną główną serwisu
TEMPLATES_DIR = REPO_ROOT / "templates"
STATIC_DIR = REPO_ROOT / "static"
TAXONOMY_PATH = REPO_ROOT / "config" / "taxonomy.yml"
KLUBY_PATH = REPO_ROOT / "config" / "kluby.yml"
RADNI_PATH = REPO_ROOT / "config" / "radni.yml"
MIEJSCA_PATH = REPO_ROOT / "config" / "miejsca.yml"
ZAKRES_PATH = REPO_ROOT / "config" / "zakres.yml"
STRONA_PATH = REPO_ROOT / "config" / "strona.yml"
OVERRIDES_PATH = REPO_ROOT / "overrides.yml"
SECRETS_PATH = REPO_ROOT / "secrets.env"

BIP_BASE = "https://bip.warszawa.pl"
SEARCH_URL = BIP_BASE + "/web/rada-warszawy/interpelacje-zapytania-rada-warszawy"
DETAIL_PREFIX = "/web/rada-warszawy/-/"

# Kategorie w portalu Liferay (stan na XII 2026)
KADENCJA_ID = 1046979          # 2024-2029

HTTP_UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
           "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36")
REQUEST_DELAY_S = 1.5
REQUEST_TIMEOUT_S = 30
MAX_RETRIES = 4

MISTRAL_API_BASE = "https://api.mistral.ai/v1"
OCR_MODEL = "mistral-ocr-latest"
SUMMARY_MODEL = "mistral-small-latest"

# Overpass (OpenStreetMap) - źródło granicy miasta, dzielnic, ulic, adresów i obiektów
OVERPASS_URL = "https://overpass-api.de/api/interpreter"
# serwery zapasowe (główny bywa przeciążony); próbowane po kolei
OVERPASS_MIRRORS = [
    "https://overpass.kumi.systems/api/interpreter",
    "https://z.overpass-api.de/api/interpreter",
    "https://lz4.overpass-api.de/api/interpreter",
    "https://maps.mail.ru/osm/tools/overpass/api/interpreter",
    OVERPASS_URL,
]

# Ulice, które mogą leżeć tuż za granicą miasta, a pisma ich dotyczą (np. drogi wylotowe).
# Punkty na nich przyjmujemy, jeśli są nie dalej niż BORDER_TOLERANCE_M od granicy.
STREETS_OUTSIDE_OK = []
BORDER_TOLERANCE_M = 400
CROSSING_TOLERANCE_M = 1000
MSI_HINT_M = 150   # punkt tak blisko granicy dzielnicy wymienionej w piśmie trafia do niej
MSI_CROSSINGS = []

# Dzielnice m.st. Warszawy (pole "msi" w danych = dzielnica; kolejność w filtrach alfabetyczna).
MSI_ORDER = ["Bemowo", "Białołęka", "Bielany", "Mokotów", "Ochota", "Praga-Południe", "Praga-Północ",
             "Rembertów", "Śródmieście", "Targówek", "Ursus", "Ursynów", "Wawer", "Wesoła", "Wilanów",
             "Włochy", "Wola", "Żoliborz"]
# Ulica bez numeru należy do dzielnic, w których leży co najmniej tyle jej długości
# (i zawsze do dzielnicy z największym udziałem).
MSI_STREET_SHARE = 0.25

# Siedziba Rady m.st. Warszawy (pl. Bankowy 3/5) - tu stoi znacznik pism bez miejsca
URZAD_LATLON = (52.24333, 21.00051)


def load_scope() -> dict:
    """config/zakres.yml: od której daty pisma trafiają do bazy (i do płatnego OCR)."""
    import yaml  # lokalnie: config importują też moduły bez zależności
    if not ZAKRES_PATH.exists():
        return {}
    with open(ZAKRES_PATH, encoding="utf-8") as handle:
        return yaml.safe_load(handle) or {}


def load_site() -> dict:
    """config/strona.yml: adres publiczny serwisu i własna domena (docs/CNAME)."""
    import yaml
    if not STRONA_PATH.exists():
        return {}
    with open(STRONA_PATH, encoding="utf-8") as handle:
        return yaml.safe_load(handle) or {}


def date_from() -> str:
    return str(load_scope().get("od") or "2024-01-01")


def load_secrets() -> None:
    """Wczytuje secrets.env (KLUCZ=wartość) do zmiennych środowiskowych.

    Nie nadpisuje zmiennych już ustawionych w środowisku (np. przez systemd).
    """
    if not SECRETS_PATH.exists():
        return
    for raw in SECRETS_PATH.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value

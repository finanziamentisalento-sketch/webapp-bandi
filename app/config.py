"""Configurazione da variabili d'ambiente (impostate su Coolify)."""
import logging
import os
from dataclasses import dataclass, field


@dataclass(frozen=True)
class Settings:
    database_url: str = field(default_factory=lambda: os.environ.get("DATABASE_URL", ""))
    wp_base_url: str = field(
        default_factory=lambda: os.environ.get("WP_BASE_URL", "https://finanziamentisalento.com").rstrip("/")
    )
    admin_user: str = field(default_factory=lambda: os.environ.get("ADMIN_USER", "admin"))
    admin_password: str = field(default_factory=lambda: os.environ.get("ADMIN_PASSWORD", ""))
    # Pagina di richiesta della verifica di fattibilita' (da confermare; in fase 4 diventa il form interno)
    cta_url: str = field(
        default_factory=lambda: os.environ.get("CTA_URL", "https://finanziamentisalento.com/contatti/")
    )
    log_level: str = field(default_factory=lambda: os.environ.get("LOG_LEVEL", "INFO"))
    http_timeout: float = 30.0


# Tassonomie WordPress lette dalla webapp (nome REST)
TASSONOMIE = (
    "stato_incentivo",
    "regione",
    "dimensione_impresa",
    "tipo_beneficiari",
    "macro-settori",
    "tipo_agevolazione",
    "esigenza_finanziaria",
    "tipo_richiedente",
    "obiettivo",
)


def get_settings() -> Settings:
    return Settings()


def setup_logging(level: str) -> None:
    logging.basicConfig(
        level=getattr(logging, level.upper(), logging.INFO),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )

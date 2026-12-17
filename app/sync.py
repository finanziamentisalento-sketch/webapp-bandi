"""Sincronizzazione WordPress -> Postgres.

Uso da riga di comando (task pianificato su Coolify, ogni 6 ore):
    python -m app.sync
"""
from __future__ import annotations

import logging
import sys
from datetime import date

from . import db
from .config import TASSONOMIE, get_settings, setup_logging
from .normalize import StrumentoNormalizzato, Termine, applica_override, normalizza
from .wp_client import WPClient

log = logging.getLogger(__name__)


def elabora(schede: list[dict], termini: dict[str, dict[int, Termine]],
            override: dict[int, dict], oggi: date) -> list[StrumentoNormalizzato]:
    """Parte pura della sincronizzazione: normalizza e applica gli override."""
    risultato = []
    for post in schede:
        try:
            s = normalizza(post, termini, oggi)
        except Exception:  # una scheda malformata non deve bloccare le altre
            log.exception("scheda %s non normalizzabile, saltata", post.get("id"))
            continue
        risultato.append(applica_override(s, override.get(s.wp_id, {})))
    return risultato


def esegui_sync(database_url: str, wp: WPClient, oggi: date | None = None) -> int:
    oggi = oggi or date.today()
    with db.connessione(database_url) as conn:
        log_id = db.apri_sync_log(conn)
        try:
            termini = {tax: wp.leggi_termini(tax) for tax in TASSONOMIE}
            schede = wp.leggi_strumenti()
            override = db.leggi_override(conn)
            log.info("override attivi: %d su %d schede", sum(len(v) for v in override.values()), len(override))
            strumenti = elabora(schede, termini, override, oggi)
            if not strumenti:
                raise RuntimeError("nessuna scheda letta: sincronizzazione annullata per non svuotare il catalogo")
            for tax, t in termini.items():
                db.salva_termini(conn, tax, t)
            db.salva_strumenti(conn, strumenti)
            conn.commit()
            n_anomalie = sum(len(s.anomalie) for s in strumenti)
            db.chiudi_sync_log(conn, log_id, "ok", len(schede), len(strumenti), n_anomalie)
            log.info("sync %d completata: %d schede, %d anomalie", log_id, len(strumenti), n_anomalie)
            return log_id
        except Exception as exc:
            conn.rollback()
            log.exception("sync %d fallita", log_id)
            db.chiudi_sync_log(conn, log_id, "errore", errore=str(exc)[:2000])
            raise


def main() -> int:
    settings = get_settings()
    setup_logging(settings.log_level)
    if not settings.database_url:
        log.error("DATABASE_URL non impostata")
        return 2
    wp = WPClient(settings.wp_base_url, settings.http_timeout)
    try:
        esegui_sync(settings.database_url, wp)
    except Exception:
        return 1
    finally:
        wp.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())

"""Accesso a Postgres. Le tabelle sono create dagli script in db/ (eseguiti in DBeaver)."""
from __future__ import annotations

import json
import logging
from contextlib import contextmanager
from typing import Any, Iterator

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from .normalize import StrumentoNormalizzato, Termine

log = logging.getLogger(__name__)


@contextmanager
def connessione(database_url: str) -> Iterator[psycopg.Connection]:
    with psycopg.connect(database_url, row_factory=dict_row) as conn:
        yield conn


def leggi_override(conn: psycopg.Connection) -> dict[int, dict[str, Any]]:
    risultato: dict[int, dict[str, Any]] = {}
    for riga in conn.execute("SELECT wp_id, campo, valore FROM override WHERE attivo ORDER BY id"):
        risultato.setdefault(riga["wp_id"], {})[riga["campo"]] = riga["valore"]
    return risultato


def apri_sync_log(conn: psycopg.Connection) -> int:
    riga = conn.execute("INSERT INTO sync_log DEFAULT VALUES RETURNING id").fetchone()
    conn.commit()
    return riga["id"]


def chiudi_sync_log(conn: psycopg.Connection, log_id: int, esito: str, lette: int = 0,
                    scritte: int = 0, anomalie: int = 0, errore: str | None = None) -> None:
    conn.execute(
        """UPDATE sync_log SET concluso_at = now(), esito = %s, schede_lette = %s,
               schede_scritte = %s, anomalie = %s, errore = %s WHERE id = %s""",
        (esito, lette, scritte, anomalie, errore, log_id),
    )
    conn.commit()


def salva_termini(conn: psycopg.Connection, tassonomia: str, termini: dict[int, Termine]) -> None:
    conn.execute("DELETE FROM termine WHERE tassonomia = %s", (tassonomia,))
    with conn.cursor() as cur:
        cur.executemany(
            "INSERT INTO termine (tassonomia, term_id, slug, nome, parent_id) VALUES (%s, %s, %s, %s, %s)",
            [(tassonomia, t.term_id, t.slug, t.nome, t.parent_id) for t in termini.values()],
        )


_COLONNE = (
    "wp_id", "slug", "titolo", "titolo_breve", "url", "descrizione_breve", "wp_status", "wp_modified",
    "stato_wp", "stato", "data_apertura", "data_scadenza", "scadenza_attendibile", "ambito", "regioni",
    "province", "dimensioni", "importo_min", "importo_max", "progetto_min", "progetto_max",
    "fondo_perduto_perc", "de_minimis", "eta_min", "eta_max", "genere", "giudizio", "matchabile",
)


def salva_strumenti(conn: psycopg.Connection, strumenti: list[StrumentoNormalizzato]) -> None:
    """Scrive schede, termini assegnati e anomalie in un'unica transazione (chiamante fa commit)."""
    colonne = ", ".join(_COLONNE) + ", override_applicati, raw, presente_su_wp, synced_at"
    segnaposto = ", ".join(["%s"] * len(_COLONNE)) + ", %s, %s, true, now()"
    aggiorna = ", ".join(f"{c} = EXCLUDED.{c}" for c in _COLONNE[1:])
    sql = (f"INSERT INTO strumento ({colonne}) VALUES ({segnaposto}) "
           f"ON CONFLICT (wp_id) DO UPDATE SET {aggiorna}, override_applicati = EXCLUDED.override_applicati, "
           f"raw = EXCLUDED.raw, presente_su_wp = true, synced_at = now()")

    ids = [s.wp_id for s in strumenti]
    with conn.cursor() as cur:
        for s in strumenti:
            valori = [getattr(s, c) for c in _COLONNE]
            cur.execute(sql, valori + [Jsonb(_jsonabile(s.override_applicati)), Jsonb(s.raw)])
            cur.execute("DELETE FROM strumento_termine WHERE wp_id = %s", (s.wp_id,))
            cur.executemany(
                "INSERT INTO strumento_termine (wp_id, tassonomia, term_id) VALUES (%s, %s, %s) "
                "ON CONFLICT DO NOTHING",
                [(s.wp_id, tax, tid) for tax, tids in s.termini.items() for tid in tids],
            )
        # schede non piu' pubblicate su WordPress: restano nel DB ma escluse
        cur.execute(
            "UPDATE strumento SET presente_su_wp = false WHERE NOT (wp_id = ANY(%s)) AND presente_su_wp",
            (ids,),
        )
        if cur.rowcount:
            log.info("%d schede non piu' presenti su WordPress marcate come rimosse", cur.rowcount)
        cur.execute("DELETE FROM anomalia")
        cur.executemany(
            "INSERT INTO anomalia (wp_id, codice, gravita, campo, messaggio, coperta_da_override) "
            "VALUES (%s, %s, %s, %s, %s, %s)",
            [(s.wp_id, a.codice, a.gravita, a.campo, a.messaggio, a.coperta_da_override)
             for s in strumenti for a in s.anomalie],
        )


def _jsonabile(valore: Any) -> Any:
    return json.loads(json.dumps(valore, default=str))


def ultimo_sync(conn: psycopg.Connection) -> dict[str, Any] | None:
    return conn.execute("SELECT * FROM sync_log ORDER BY id DESC LIMIT 1").fetchone()


def elenco_anomalie(conn: psycopg.Connection) -> list[dict[str, Any]]:
    return conn.execute(
        """SELECT a.wp_id, s.titolo, s.url, s.stato, s.matchabile, a.codice, a.gravita, a.campo,
                  a.messaggio, a.coperta_da_override
             FROM anomalia a LEFT JOIN strumento s ON s.wp_id = a.wp_id
            ORDER BY a.gravita, s.titolo, a.codice"""
    ).fetchall()

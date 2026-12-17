"""Catalogo pubblico: lettura degli strumenti visibili con i filtri della pagina elenco."""
from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any

import psycopg

log = logging.getLogger(__name__)

GRUPPI_STATO = {
    "attivi": ("aperto", "in_scadenza"),
    "in_arrivo": ("prossima_apertura", "sospeso", "non_definito"),
    "chiusi": ("chiuso",),
}
ETICHETTE_STATO = {
    "aperto": "Aperto",
    "in_scadenza": "In scadenza",
    "prossima_apertura": "Prossima apertura",
    "sospeso": "Sospeso",
    "chiuso": "Chiuso",
    "non_definito": "Da definire",
}
AMBITI = ("puglia", "nazionale", "tutti")
DIMENSIONI = ("micro", "piccola", "media", "grande")
SLUG_TUTTI_I_SETTORI = "tutti-i-settori"


@dataclass(frozen=True)
class Filtri:
    stato: str = "attivi"
    ambito: str = "puglia"
    dimensione: str | None = None
    esigenza: int | None = None
    settore: int | None = None

    @classmethod
    def da_query(cls, params: dict[str, Any]) -> "Filtri":
        """Valori non validi vengono ignorati (si torna al default), mai un errore 500."""
        def intero(v: Any) -> int | None:
            try:
                return int(v) if v not in (None, "") else None
            except (TypeError, ValueError):
                return None

        stato = params.get("stato") if params.get("stato") in GRUPPI_STATO else "attivi"
        ambito = params.get("ambito") if params.get("ambito") in AMBITI else "puglia"
        dimensione = params.get("dimensione") if params.get("dimensione") in DIMENSIONI else None
        return cls(stato, ambito, dimensione, intero(params.get("esigenza")), intero(params.get("settore")))


BASE_VISIBILI = "s.matchabile AND s.presente_su_wp AND s.wp_status = 'publish'"


def cerca(conn: psycopg.Connection, f: Filtri) -> list[dict[str, Any]]:
    where = [BASE_VISIBILI, "s.stato = ANY(%(stati)s)"]
    params: dict[str, Any] = {"stati": list(GRUPPI_STATO[f.stato])}

    if f.ambito == "puglia":
        where.append("(s.ambito = 'nazionale' OR 'Puglia' = ANY(s.regioni))")
    elif f.ambito == "nazionale":
        where.append("s.ambito = 'nazionale'")

    if f.dimensione:
        # dimensione non indicata sulla scheda: lo strumento resta visibile
        where.append("(cardinality(s.dimensioni) = 0 OR %(dimensione)s = ANY(s.dimensioni))")
        params["dimensione"] = f.dimensione

    if f.esigenza:
        where.append("""EXISTS (SELECT 1 FROM strumento_termine st
                         WHERE st.wp_id = s.wp_id AND st.tassonomia = 'esigenza_finanziaria'
                           AND st.term_id = %(esigenza)s)""")
        params["esigenza"] = f.esigenza

    if f.settore:
        # settore richiesto, oppure "Tutti i settori", oppure settori non indicati
        where.append("""(EXISTS (SELECT 1 FROM strumento_termine st
                          LEFT JOIN termine t ON t.tassonomia = st.tassonomia AND t.term_id = st.term_id
                         WHERE st.wp_id = s.wp_id AND st.tassonomia = 'macro-settori'
                           AND (st.term_id = %(settore)s OR t.slug = %(slug_tutti)s))
                     OR NOT EXISTS (SELECT 1 FROM strumento_termine st
                         WHERE st.wp_id = s.wp_id AND st.tassonomia = 'macro-settori'))""")
        params.update(settore=f.settore, slug_tutti=SLUG_TUTTI_I_SETTORI)

    sql = f"""
        SELECT s.wp_id, s.slug, COALESCE(s.titolo_breve, s.titolo) AS titolo, s.descrizione_breve,
               s.stato, s.ambito, s.regioni, s.dimensioni, s.data_scadenza, s.scadenza_attendibile,
               s.importo_min, s.importo_max, s.fondo_perduto_perc, s.giudizio
          FROM strumento s
         WHERE {' AND '.join(where)}
         ORDER BY CASE s.stato WHEN 'in_scadenza' THEN 0 WHEN 'aperto' THEN 1 ELSE 2 END,
                  s.giudizio DESC NULLS LAST, titolo"""
    righe = conn.execute(sql, params).fetchall()
    log.debug("catalogo filtri=%s risultati=%d", f, len(righe))
    return righe


def opzioni_filtro(conn: psycopg.Connection, tassonomia: str) -> list[dict[str, Any]]:
    """Termini usati da almeno uno strumento visibile e non chiuso."""
    return conn.execute(
        f"""SELECT t.term_id, t.nome, count(DISTINCT s.wp_id) AS n
              FROM termine t
              JOIN strumento_termine st ON st.tassonomia = t.tassonomia AND st.term_id = t.term_id
              JOIN strumento s ON s.wp_id = st.wp_id
             WHERE t.tassonomia = %s AND {BASE_VISIBILI} AND s.stato <> 'chiuso'
               AND t.slug <> %s
             GROUP BY t.term_id, t.nome
             ORDER BY t.nome""",
        (tassonomia, SLUG_TUTTI_I_SETTORI),
    ).fetchall()


def scheda(conn: psycopg.Connection, slug: str) -> dict[str, Any] | None:
    riga = conn.execute(
        f"""SELECT s.*, COALESCE(s.titolo_breve, s.titolo) AS titolo_visibile
              FROM strumento s WHERE s.slug = %s AND {BASE_VISIBILI}""",
        (slug,),
    ).fetchone()
    if not riga:
        return None
    riga["termini"] = conn.execute(
        """SELECT st.tassonomia, t.nome FROM strumento_termine st
             JOIN termine t ON t.tassonomia = st.tassonomia AND t.term_id = st.term_id
            WHERE st.wp_id = %s ORDER BY st.tassonomia, t.nome""",
        (riga["wp_id"],),
    ).fetchall()
    return riga

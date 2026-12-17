"""Normalizzazione delle schede strumenti lette dalla REST API di WordPress.

Funzioni pure, senza accesso a rete o DB: ricevono il JSON di una scheda e la mappa dei termini,
restituiscono i campi normalizzati e l'elenco delle anomalie trovate.
"""
from __future__ import annotations

import html
import logging
import re
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any

from .config import TASSONOMIE

log = logging.getLogger(__name__)

STATI = ("aperto", "in_scadenza", "prossima_apertura", "sospeso", "chiuso", "non_definito")
# Ordine di prudenza: se la scheda ha piu' stati si tiene il piu' cautelativo
PRIORITA_STATO = ("chiuso", "sospeso", "non_definito", "prossima_apertura", "in_scadenza", "aperto")
STATI_ATTIVI = ("aperto", "in_scadenza")

# Scadenze usate come segnaposto su misure a sportello (audit 17/12/2026)
SCADENZE_SEGNAPOSTO = {date(2027, 12, 31)}

PROVINCE_PUGLIA = {"bari", "barletta-andria-trani", "bat", "brindisi", "foggia", "lecce", "taranto"}
NOMI_NAZIONALE = {"nazionale", "italia", "tutta italia", "tutte le regioni"}

PATTERN_SEGNAPOSTO = re.compile(
    r"descrizione\s*(breve|lunga)\s*\d|domanda\d+_|font-600|text-2xl|lorem ipsum|oxygenbuilder",
    re.IGNORECASE,
)

GRAVITA_ALTA, GRAVITA_MEDIA, GRAVITA_BASSA = 1, 2, 3

CAMPI_OVERRIDE = {
    "stato", "data_scadenza", "scadenza_attendibile", "ambito", "regioni", "dimensioni",
    "importo_min", "importo_max", "fondo_perduto_perc", "de_minimis", "eta_min", "eta_max", "matchabile",
}


@dataclass(frozen=True)
class Termine:
    term_id: int
    slug: str
    nome: str
    parent_id: int | None = None


@dataclass
class Anomalia:
    codice: str
    gravita: int
    campo: str | None
    messaggio: str
    coperta_da_override: bool = False


@dataclass
class StrumentoNormalizzato:
    wp_id: int
    slug: str
    titolo: str
    titolo_breve: str | None
    url: str
    descrizione_breve: str | None
    wp_status: str
    wp_modified: datetime | None
    stato_wp: str | None
    stato: str
    data_apertura: date | None
    data_scadenza: date | None
    scadenza_attendibile: bool
    ambito: str
    regioni: list[str]
    province: list[str]
    dimensioni: list[str]
    importo_min: float | None
    importo_max: float | None
    progetto_min: float | None
    progetto_max: float | None
    fondo_perduto_perc: float | None
    de_minimis: bool | None
    eta_min: int | None
    eta_max: int | None
    genere: str | None
    giudizio: float | None
    matchabile: bool
    termini: dict[str, list[int]]
    raw: dict[str, Any]
    anomalie: list[Anomalia] = field(default_factory=list)
    override_applicati: dict[str, Any] = field(default_factory=dict)

    def segnala(self, codice: str, gravita: int, campo: str | None, messaggio: str) -> None:
        self.anomalie.append(Anomalia(codice, gravita, campo, messaggio))


# ---------------------------------------------------------------- helper di parsing

def vuoto(v: Any) -> bool:
    """WordPress restituisce i campi vuoti come None, '', False, [] o {}. Lo zero NON e' vuoto."""
    return v is None or v is False or v == "" or v == [] or v == {}


def a_numero(v: Any) -> tuple[float | None, bool]:
    """Converte un valore ACF in numero. Restituisce (valore, valido)."""
    if vuoto(v):
        return None, True
    if isinstance(v, bool):
        return None, False
    if isinstance(v, (int, float)):
        return float(v), True
    s = str(v).strip().replace("€", "").replace(" ", "")
    if re.fullmatch(r"\d+\.\d{3}", s) and not re.fullmatch(r"\d{1,3}\.\d{3}", s):
        # "1400.000": raggruppamento delle migliaia irregolare, valore ambiguo
        return None, False
    if re.fullmatch(r"-?\d+([.,]\d+)?", s) and not re.fullmatch(r"\d{1,3}\.\d{3}", s):
        # "1.5" o "1,5": separatore decimale singolo
        return float(s.replace(",", ".")), True
    if re.fullmatch(r"\d{1,3}(\.\d{3})+(,\d+)?", s):
        # formato italiano con separatore delle migliaia
        return float(s.replace(".", "").replace(",", ".")), True
    return None, False


def a_data(v: Any) -> date | None:
    if vuoto(v):
        return None
    s = str(v).strip()
    for fmt in ("%Y%m%d", "%Y-%m-%d", "%d/%m/%Y", "%Y-%m-%dT%H:%M:%S"):
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            continue
    return None


def a_datetime(v: Any) -> datetime | None:
    if vuoto(v):
        return None
    try:
        return datetime.fromisoformat(str(v))
    except ValueError:
        return None


def stato_da_testo(testo: str) -> str:
    t = testo.strip().lower()
    if "chius" in t:
        return "chiuso"
    if "sospes" in t:
        return "sospeso"
    if "scadenza" in t:
        return "in_scadenza"
    if "riapertura" in t or "prossim" in t:
        return "prossima_apertura"
    if "apert" in t:
        return "aperto"
    return "non_definito"


def dimensione_da_testo(testo: str) -> str | None:
    t = testo.strip().lower()
    if t.startswith("micro"):
        return "micro"
    if t.startswith("piccol"):
        return "piccola"
    if t.startswith("medi"):
        return "media"
    if t.startswith("grand"):
        return "grande"
    return None


def _ordina_dimensioni(valori: set[str]) -> list[str]:
    ordine = ["micro", "piccola", "media", "grande"]
    return [d for d in ordine if d in valori]


def _testo(v: Any) -> str:
    return html.unescape(str(v)) if not vuoto(v) else ""


# ---------------------------------------------------------------- normalizzazione

def normalizza(
    post: dict[str, Any],
    termini: dict[str, dict[int, Termine]],
    oggi: date,
) -> StrumentoNormalizzato:
    acf = post.get("acf") or {}
    if not isinstance(acf, dict):
        acf = {}
    wp_id = int(post["id"])
    titolo_obj = post.get("title") or {}
    titolo = _testo(titolo_obj.get("raw") or titolo_obj.get("rendered") or "")

    termini_scheda: dict[str, list[int]] = {}
    for tax in TASSONOMIE:
        ids = post.get(tax) or []
        termini_scheda[tax] = [int(i) for i in ids if isinstance(i, (int, str)) and str(i).isdigit()]

    def nomi(tax: str) -> list[str]:
        mappa = termini.get(tax, {})
        return [mappa[i].nome for i in termini_scheda.get(tax, []) if i in mappa]

    s = StrumentoNormalizzato(
        wp_id=wp_id,
        slug=str(post.get("slug") or ""),
        titolo=titolo,
        titolo_breve=_testo(acf.get("nome_strumento_breve")) or None,
        url=str(post.get("link") or ""),
        descrizione_breve=_testo(acf.get("descrizione_breve")) or None,
        wp_status=str(post.get("status") or "publish"),
        wp_modified=a_datetime(post.get("modified")),
        stato_wp=None,
        stato="non_definito",
        data_apertura=a_data(acf.get("data_inzio")),  # sic: nome del campo ACF
        data_scadenza=a_data(acf.get("data_scadenza")),
        scadenza_attendibile=True,
        ambito="non_definito",
        regioni=[],
        province=[],
        dimensioni=[],
        importo_min=None,
        importo_max=None,
        progetto_min=None,
        progetto_max=None,
        fondo_perduto_perc=None,
        de_minimis=None,
        eta_min=None,
        eta_max=None,
        genere=None,
        giudizio=None,
        matchabile=str(post.get("status") or "publish") == "publish",
        termini=termini_scheda,
        raw=post,
    )

    # termini assegnati ma sconosciuti (cancellati o non letti)
    for tax, ids in termini_scheda.items():
        mancanti = [i for i in ids if i not in termini.get(tax, {})]
        if mancanti:
            s.segnala("termine_sconosciuto", GRAVITA_BASSA, tax,
                      f"Termini {mancanti} della tassonomia {tax} non trovati tra quelli letti")

    _normalizza_stato(s, nomi("stato_incentivo"), _testo(acf.get("stato_incentivo")), acf, oggi)
    _normalizza_ambito(s, nomi("regione"), acf)
    _normalizza_dimensioni(s, nomi("dimensione_impresa"), acf)
    _normalizza_importi(s, acf)
    _normalizza_requisiti(s, acf)
    _normalizza_valutazioni(s, acf)
    _controlla_default_e_testi(s, acf)

    log.debug("normalizzata scheda %s stato=%s ambito=%s anomalie=%d",
              wp_id, s.stato, s.ambito, len(s.anomalie))
    return s


def _normalizza_stato(s: StrumentoNormalizzato, nomi_tax: list[str], stato_acf: str,
                      acf: dict, oggi: date) -> None:
    stati_tax = [stato_da_testo(n) for n in nomi_tax]
    stato_acf_norm = stato_da_testo(stato_acf) if stato_acf else None

    if len(set(stati_tax)) > 1 or len(nomi_tax) > 1:
        s.segnala("stato_multiplo", GRAVITA_ALTA, "stato",
                  f"Tassonomia stato con piu' termini: {', '.join(nomi_tax)}")
    if stati_tax:
        stato = min(stati_tax, key=PRIORITA_STATO.index)
        s.stato_wp = ", ".join(nomi_tax)
        if stato_acf_norm and stato_acf_norm not in stati_tax:
            s.segnala("stato_incoerente", GRAVITA_MEDIA, "stato",
                      f"Tassonomia stato '{s.stato_wp}' diversa dal campo ACF '{stato_acf}'")
    elif stato_acf_norm:
        stato = stato_acf_norm
        s.stato_wp = stato_acf
        s.segnala("stato_tassonomia_vuota", GRAVITA_ALTA, "stato",
                  f"Tassonomia stato vuota, usato il campo ACF '{stato_acf}'")
    else:
        stato = "non_definito"
        s.segnala("stato_mancante", GRAVITA_ALTA, "stato", "Stato non indicato ne' in tassonomia ne' in ACF")

    if s.data_scadenza in SCADENZE_SEGNAPOSTO:
        s.scadenza_attendibile = False
        s.segnala("scadenza_segnaposto", GRAVITA_MEDIA, "data_scadenza",
                  f"Scadenza {s.data_scadenza:%d/%m/%Y} usata come segnaposto: trattata come non attendibile")

    if (stato in STATI_ATTIVI and s.data_scadenza and s.scadenza_attendibile
            and s.data_scadenza < oggi):
        s.segnala("scaduto_ma_aperto", GRAVITA_ALTA, "stato",
                  f"Stato '{s.stato_wp}' ma scadenza passata ({s.data_scadenza:%d/%m/%Y}): considerato chiuso")
        stato = "chiuso"

    if s.data_apertura and s.data_scadenza and s.data_apertura > s.data_scadenza:
        s.segnala("date_invertite", GRAVITA_MEDIA, "data_scadenza",
                  "Data di apertura successiva alla scadenza")

    if stato in STATI_ATTIVI and _testo(acf.get("attiva")).strip().lower() == "no":
        s.segnala("attiva_no", GRAVITA_MEDIA, "stato", "Stato aperto ma campo 'attiva' = No")

    s.stato = stato


def _normalizza_ambito(s: StrumentoNormalizzato, nomi_regioni: list[str], acf: dict) -> None:
    regioni = sorted({n.strip() for n in nomi_regioni if n.strip()})
    province_acf = acf.get("provincia") or []
    if isinstance(province_acf, str):
        province_acf = [province_acf] if province_acf else []
    s.province = [str(p).strip() for p in province_acf if str(p).strip()]

    if any(r.lower() in NOMI_NAZIONALE for r in regioni):
        s.ambito = "nazionale"
        s.regioni = []
    elif len(regioni) >= 19:
        s.ambito = "nazionale"
        s.regioni = []
        s.segnala("nazionale_come_regioni", GRAVITA_BASSA, "ambito",
                  f"Misura nazionale indicata con {len(regioni)} regioni")
    elif regioni:
        s.regioni = regioni
        province_puglia = {p.lower() for p in s.province} & PROVINCE_PUGLIA
        if regioni == ["Puglia"] and province_puglia and len(province_puglia) < 5:
            s.ambito = "locale"
        else:
            s.ambito = "regionale"
    else:
        s.ambito = "non_definito"
        s.segnala("ambito_mancante", GRAVITA_ALTA, "ambito",
                  "Tassonomia regione vuota: non si capisce se la misura e' nazionale o locale")


def _normalizza_dimensioni(s: StrumentoNormalizzato, nomi_dim: list[str], acf: dict) -> None:
    da_tax = {d for d in (dimensione_da_testo(n) for n in nomi_dim) if d}
    acf_dim = acf.get("dimensione_impresa") or []
    if isinstance(acf_dim, str):
        acf_dim = [acf_dim] if acf_dim else []
    da_acf = {d for d in (dimensione_da_testo(str(n)) for n in acf_dim) if d}

    if da_tax:
        s.dimensioni = _ordina_dimensioni(da_tax)
        if da_acf and da_acf != da_tax:
            s.segnala("dimensioni_incoerenti", GRAVITA_BASSA, "dimensioni",
                      f"Tassonomia {sorted(da_tax)} diversa da ACF {sorted(da_acf)}")
    elif da_acf:
        s.dimensioni = _ordina_dimensioni(da_acf)
        s.segnala("dimensioni_tassonomia_vuota", GRAVITA_MEDIA, "dimensioni",
                  "Tassonomia dimensione vuota, usato il campo ACF")
    else:
        s.segnala("dimensioni_mancanti", GRAVITA_MEDIA, "dimensioni", "Dimensione d'impresa non indicata")


def _numero_acf(s: StrumentoNormalizzato, acf: dict, chiave: str, campo: str) -> float | None:
    valore, valido = a_numero(acf.get(chiave))
    if not valido:
        s.segnala("numero_non_valido", GRAVITA_MEDIA, campo, f"Valore '{acf.get(chiave)}' di {chiave} non leggibile")
    return valore


def _normalizza_importi(s: StrumentoNormalizzato, acf: dict) -> None:
    s.importo_min = _numero_acf(s, acf, "richiesta_minima", "importo_min")
    s.importo_max = _numero_acf(s, acf, "richiesta_max", "importo_max")
    s.progetto_min = _numero_acf(s, acf, "progetto_min", "importo_min")
    s.progetto_max = _numero_acf(s, acf, "progetto_max", "importo_max")

    for etichetta, minimo, massimo in (("richiesta", s.importo_min, s.importo_max),
                                        ("progetto", s.progetto_min, s.progetto_max)):
        if minimo is not None and massimo is not None and minimo > massimo:
            s.segnala("importi_invertiti", GRAVITA_MEDIA, "importo_min",
                      f"Importo minimo {etichetta} maggiore del massimo")
    for etichetta, valore in (("progetto_min", s.progetto_min), ("richiesta_minima", s.importo_min)):
        if valore is not None and 0 < valore < 100:
            s.segnala("importo_unita_sospetta", GRAVITA_MEDIA, "importo_min",
                      f"{etichetta} = {valore:g}: sembra espresso in milioni o migliaia")

    fp = _numero_acf(s, acf, "fondo_perduto_%", "fondo_perduto_perc")
    if fp is not None and not 0 <= fp <= 100:
        s.segnala("percentuale_fuori_scala", GRAVITA_MEDIA, "fondo_perduto_perc",
                  f"Fondo perduto {fp:g}% fuori scala")
        fp = None
    s.fondo_perduto_perc = fp

    fondi, _ = a_numero(acf.get("fondi_stanziati"))
    if fondi is not None and fondi > 100_000:
        s.segnala("fondi_unita", GRAVITA_BASSA, None,
                  f"fondi_stanziati = {fondi:g}: sembra in euro, atteso in milioni")


def _normalizza_requisiti(s: StrumentoNormalizzato, acf: dict) -> None:
    dm = _testo(acf.get("de_minimis")).strip().lower()
    s.de_minimis = True if dm in ("sì", "si") else False if dm == "no" else None

    req = acf.get("requisiti_soggettivi") or {}
    if not isinstance(req, dict):
        req = {}
    for chiave, attr in (("eta_minima", "eta_min"), ("eta_massima", "eta_max")):
        valore, valido = a_numero(req.get(chiave))
        if not valido or (valore is not None and not 0 < valore < 100):
            s.segnala("eta_non_valida", GRAVITA_MEDIA, attr, f"{chiave} = '{req.get(chiave)}' non valida")
            valore = None
        setattr(s, attr, int(valore) if valore is not None else None)

    genere = _testo(req.get("genere")).strip()
    s.genere = None if genere.lower() in ("", "qualsiasi") else genere


def _normalizza_valutazioni(s: StrumentoNormalizzato, acf: dict) -> None:
    giudizio, _ = a_numero(acf.get("giudizio_numerico"))
    fuori_scala = [k for k in ("valutazione_fondi_numero", "valutazione_agevolazioni_numero",
                               "valutazione_procedura_numero", "valutazione_modulistica_numero")
                   if (a_numero(acf.get(k))[0] or 0) > 4]
    if fuori_scala or (giudizio is not None and giudizio > 4):
        s.segnala("valutazione_fuori_scala", GRAVITA_MEDIA, None,
                  "Valutazioni oltre la scala 1-4" + (f" ({', '.join(fuori_scala)})" if fuori_scala else ""))
        giudizio = None if giudizio is not None and giudizio > 4 else giudizio
    if giudizio is None and not fuori_scala:
        s.segnala("valutazione_mancante", GRAVITA_BASSA, None, "Giudizio numerico non compilato")
    s.giudizio = giudizio


def _controlla_default_e_testi(s: StrumentoNormalizzato, acf: dict) -> None:
    a_chi = _testo(acf.get("a_chi_chiederlo")).strip()
    autorita = _testo(acf.get("autorita")).strip()
    if a_chi == "Puglia Sviluppo" and autorita != "Regione Puglia":
        s.segnala("default_a_chi_chiederlo", GRAVITA_BASSA, None,
                  f"'A chi chiederlo' = Puglia Sviluppo con autorita' '{autorita or '-'}': probabile valore di default")
    if _testo(acf.get("numero_bilanci")).strip().lower() == "numero bilanci depositati":
        s.segnala("default_numero_bilanci", GRAVITA_BASSA, None, "Campo numero_bilanci con testo segnaposto")

    testi = [acf.get("descrizione_breve"), acf.get("descrizione_lunga"), acf.get("sintesi_del_bando"),
             acf.get("faq_istituzionale")]
    for faq in acf.get("faq_repeater") or []:
        if isinstance(faq, dict):
            testi += [faq.get("domanda"), faq.get("risposta")]
    trovati = {m.group(0).lower() for t in testi if not vuoto(t) for m in [PATTERN_SEGNAPOSTO.search(str(t))] if m}
    if trovati:
        s.segnala("testo_segnaposto", GRAVITA_ALTA, None,
                  f"Testo segnaposto o incollato visibile al pubblico: {', '.join(sorted(trovati))}")


# ---------------------------------------------------------------- override

def _converti_override(campo: str, valore: Any) -> Any:
    if campo == "stato":
        if valore not in STATI:
            raise ValueError(f"stato '{valore}' non ammesso")
        return valore
    if campo == "ambito":
        if valore not in ("nazionale", "regionale", "locale", "non_definito"):
            raise ValueError(f"ambito '{valore}' non ammesso")
        return valore
    if campo == "data_scadenza":
        if valore is None:
            return None
        d = a_data(valore)
        if d is None:
            raise ValueError(f"data '{valore}' non valida")
        return d
    if campo in ("scadenza_attendibile", "matchabile"):
        if not isinstance(valore, bool):
            raise ValueError(f"{campo} deve essere true/false")
        return valore
    if campo == "de_minimis":
        if valore is not None and not isinstance(valore, bool):
            raise ValueError("de_minimis deve essere true/false/null")
        return valore
    if campo in ("regioni", "dimensioni"):
        if not isinstance(valore, list) or not all(isinstance(v, str) for v in valore):
            raise ValueError(f"{campo} deve essere una lista di testi")
        return valore
    if campo in ("eta_min", "eta_max"):
        return None if valore is None else int(valore)
    # importi e percentuali
    numero, valido = a_numero(valore)
    if not valido:
        raise ValueError(f"{campo}: valore '{valore}' non numerico")
    return numero


def applica_override(s: StrumentoNormalizzato, override: dict[str, Any]) -> StrumentoNormalizzato:
    """Applica le correzioni manuali (campo -> valore JSON). Le anomalie sullo stesso campo restano
    visibili ma vengono marcate come coperte."""
    for campo, valore in override.items():
        if campo not in CAMPI_OVERRIDE:
            log.warning("override ignorato su %s: campo '%s' non ammesso", s.wp_id, campo)
            continue
        try:
            convertito = _converti_override(campo, valore)
        except (ValueError, TypeError) as exc:
            log.warning("override ignorato su %s.%s: %s", s.wp_id, campo, exc)
            continue
        setattr(s, campo, convertito)
        if campo == "ambito" and convertito == "nazionale":
            s.regioni = []
        s.override_applicati[campo] = valore
        for a in s.anomalie:
            if a.campo == campo:
                a.coperta_da_override = True
        log.debug("override applicato su %s: %s=%r", s.wp_id, campo, valore)
    return s

"""Applicazione web. Fase 2: solo stato di salute e pagina interna delle anomalie."""
from __future__ import annotations

import logging
import secrets
from collections import OrderedDict
from pathlib import Path

from fastapi import BackgroundTasks, Depends, FastAPI, HTTPException, Request, status
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.security import HTTPBasic, HTTPBasicCredentials
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from . import catalog, db
from .config import get_settings, setup_logging
from .sync import esegui_sync
from .wp_client import WPClient

settings = get_settings()
setup_logging(settings.log_level)
log = logging.getLogger(__name__)

app = FastAPI(title="Webapp bandi", docs_url=None, redoc_url=None, openapi_url=None)
templates = Jinja2Templates(directory=str(Path(__file__).parent / "templates"))
app.mount("/static", StaticFiles(directory=str(Path(__file__).parent / "static")), name="static")
basic = HTTPBasic()

SITO_PRINCIPALE = "https://finanziamentisalento.com"


def _euro(valore) -> str:
    if valore is None:
        return ""
    v = float(valore)
    if v >= 1_000_000:
        testo = f"{v / 1_000_000:,.1f}".replace(",", "X").replace(".", ",").replace("X", ".")
        return f"{testo.removesuffix(',0')} mln €"
    return f"{v:,.0f} €".replace(",", ".")


def _data(valore) -> str:
    return valore.strftime("%d/%m/%Y") if valore else ""


templates.env.filters["euro"] = _euro
templates.env.filters["data"] = _data
templates.env.globals["etichette_stato"] = catalog.ETICHETTE_STATO
templates.env.globals["sito_principale"] = SITO_PRINCIPALE
templates.env.globals["cta_url"] = settings.cta_url

GRAVITA = {1: "Alta", 2: "Media", 3: "Bassa"}


def verifica_admin(credenziali: HTTPBasicCredentials = Depends(basic)) -> str:
    if not settings.admin_password:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "ADMIN_PASSWORD non impostata")
    utente_ok = secrets.compare_digest(credenziali.username.encode(), settings.admin_user.encode())
    password_ok = secrets.compare_digest(credenziali.password.encode(), settings.admin_password.encode())
    if not (utente_ok and password_ok):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Credenziali non valide",
                            headers={"WWW-Authenticate": "Basic"})
    return credenziali.username


@app.get("/", response_class=HTMLResponse)
def pagina_catalogo(request: Request):
    filtri = catalog.Filtri.da_query(dict(request.query_params))
    with db.connessione(settings.database_url) as conn:
        risultati = catalog.cerca(conn, filtri)
        esigenze = catalog.opzioni_filtro(conn, "esigenza_finanziaria")
        settori = catalog.opzioni_filtro(conn, "macro-settori")
    contesto = {"filtri": filtri, "risultati": risultati, "esigenze": esigenze, "settori": settori,
                "dimensioni": catalog.DIMENSIONI}
    # richiesta HTMX: si aggiorna solo l'elenco dei risultati
    nome = "_risultati.html" if request.headers.get("HX-Request") else "catalogo.html"
    return templates.TemplateResponse(request, nome, contesto)


@app.get("/strumenti/{slug}", response_class=HTMLResponse)
def pagina_scheda(request: Request, slug: str):
    with db.connessione(settings.database_url) as conn:
        s = catalog.scheda(conn, slug)
    if not s:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Strumento non trovato")
    termini: dict[str, list[str]] = {}
    for t in s["termini"]:
        termini.setdefault(t["tassonomia"], []).append(t["nome"])
    return templates.TemplateResponse(request, "scheda.html", {"s": s, "termini": termini})


@app.get("/health")
def health() -> dict:
    return {"ok": True}


@app.get("/admin/anomalie", response_class=HTMLResponse)
def pagina_anomalie(request: Request, _: str = Depends(verifica_admin)):
    with db.connessione(settings.database_url) as conn:
        righe = db.elenco_anomalie(conn)
        sync = db.ultimo_sync(conn)
    per_scheda: OrderedDict[int, dict] = OrderedDict()
    for r in sorted(righe, key=lambda r: (r["titolo"] or "", r["gravita"])):
        scheda = per_scheda.setdefault(r["wp_id"], {"titolo": r["titolo"], "url": r["url"], "stato": r["stato"],
                                                    "matchabile": r["matchabile"], "anomalie": []})
        scheda["anomalie"].append(r)
    conteggi = {g: sum(1 for r in righe if r["gravita"] == g and not r["coperta_da_override"]) for g in GRAVITA}
    return templates.TemplateResponse(request, "admin_anomalie.html", {
        "schede": per_scheda, "sync": sync, "conteggi": conteggi, "gravita": GRAVITA,
    })


def _sync_in_background() -> None:
    wp = WPClient(settings.wp_base_url, settings.http_timeout)
    try:
        esegui_sync(settings.database_url, wp)
    except Exception:
        log.exception("sync avviata da /admin fallita")
    finally:
        wp.close()


@app.post("/admin/sync")
def avvia_sync(background: BackgroundTasks, utente: str = Depends(verifica_admin)):
    log.info("sync avviata manualmente da %s", utente)
    background.add_task(_sync_in_background)
    return RedirectResponse("/admin/anomalie", status_code=status.HTTP_303_SEE_OTHER)

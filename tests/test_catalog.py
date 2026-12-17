"""Catalogo pubblico. I test su DB si eseguono solo con TEST_DATABASE_URL."""
import copy
import importlib
from datetime import date

import pytest

from app.catalog import Filtri
from tests.test_sync_db import DB_URL, _wp_finto


def test_filtri_da_query_ignora_valori_non_validi():
    f = Filtri.da_query({"stato": "xx", "ambito": "marte", "dimensione": "enorme", "esigenza": "abc", "settore": "12"})
    assert f == Filtri(stato="attivi", ambito="puglia", dimensione=None, esigenza=None, settore=12)
    assert Filtri.da_query({}) == Filtri()


def _variante(base, wp_id, slug, **campi):
    acf = campi.pop("acf", {})
    v = copy.deepcopy(base)
    v.update(id=wp_id, slug=slug, link=f"https://wp.test/{slug}", **campi)
    v["acf"].update(acf)
    v["acf"]["nome_strumento_breve"] = slug
    return v


@pytest.fixture
def catalogo(step):
    if not DB_URL:
        pytest.skip("TEST_DATABASE_URL non impostata")
    import psycopg
    from psycopg.rows import dict_row

    from app.sync import esegui_sync

    schede = [
        step,
        _variante(step, 19339, "sicurezza", esigenza_finanziaria=[], acf={"data_scadenza": "20260930"}),
        _variante(step, 19615, "sabatini", regione=[], dimensione_impresa=[1697, 1698], esigenza_finanziaria=[],
                  **{"macro-settori": [2544]}, acf={"dimensione_impresa": []}),
        _variante(step, 4838, "minipia", stato_incentivo=[2373], esigenza_finanziaria=[]),
        _variante(step, 4905, "maestro", esigenza_finanziaria=[]),
        _variante(step, 7001, "lombardia", regione=[30], esigenza_finanziaria=[]),
        _variante(step, 4873, "tecnonidi", dimensione_impresa=[], esigenza_finanziaria=[],
                  **{"macro-settori": []}, acf={"dimensione_impresa": []}),
    ]
    with psycopg.connect(DB_URL, row_factory=dict_row, autocommit=True) as conn:
        conn.execute("TRUNCATE strumento, strumento_termine, termine, anomalia, sync_log CASCADE")
        esegui_sync(DB_URL, _wp_finto(schede), oggi=date(2026, 12, 17))
        yield conn


def _ids(conn, **filtri):
    from app.catalog import cerca
    return {r["wp_id"] for r in cerca(conn, Filtri(**filtri))}


def test_default_solo_attivi_puglia_e_nazionali(catalogo):
    # chiusi (19339), sospesi (4838), esclusi (4905) e altre regioni (7001) non compaiono
    assert _ids(catalogo) == {19562, 19615, 4873}


def test_filtri_stato_e_ambito(catalogo):
    assert _ids(catalogo, ambito="nazionale") == {19615}
    assert 7001 in _ids(catalogo, ambito="tutti")
    assert _ids(catalogo, stato="in_arrivo") == {4838}
    assert _ids(catalogo, stato="chiusi") == {19339}


def test_filtro_dimensione_tiene_le_schede_senza_dimensione(catalogo):
    assert _ids(catalogo, dimensione="media") == {19562, 4873}
    assert _ids(catalogo, dimensione="micro") == {19562, 19615, 4873}


def test_filtro_settore_ed_esigenza(catalogo):
    assert _ids(catalogo, settore=1603) == {19562, 19615, 4873}
    assert _ids(catalogo, settore=999999) == {19615, 4873}
    assert _ids(catalogo, esigenza=47) == {19562}


def test_opzioni_settore_senza_tutti_i_settori(catalogo):
    from app.catalog import opzioni_filtro
    nomi = {o["nome"] for o in opzioni_filtro(catalogo, "macro-settori")}
    assert nomi == {"Manifattura", "ICT"}


@pytest.fixture
def client(catalogo, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", DB_URL)
    import app.main
    importlib.reload(app.main)
    from fastapi.testclient import TestClient
    return TestClient(app.main.app)


def test_pagine_http(client):
    resp = client.get("/")
    assert resp.status_code == 200
    assert "Bando STEP Puglia" in resp.text and "<html" in resp.text
    assert "/strumenti/sicurezza" not in resp.text

    parziale = client.get("/?ambito=nazionale", headers={"HX-Request": "true"})
    assert parziale.status_code == 200 and "<html" not in parziale.text
    assert "/strumenti/sabatini" in parziale.text and "/strumenti/bando-step" not in parziale.text

    assert client.get("/?stato=xx&esigenza=abc").status_code == 200

    scheda = client.get("/strumenti/bando-step-puglia-tecnologie-innovative")
    assert scheda.status_code == 200
    assert 'rel="canonical" href="https://finanziamentisalento.com/strumenti/bando-step-puglia' in scheda.text
    assert "110 mln €" in scheda.text
    assert client.get("/strumenti/maestro").status_code == 404
    assert client.get("/strumenti/non-esiste").status_code == 404
    assert client.get("/static/htmx.min.js").status_code == 200

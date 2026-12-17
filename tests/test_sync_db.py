"""Test di integrazione con Postgres: si eseguono solo se TEST_DATABASE_URL e' impostata
(database di prova, con db/001_schema.sql e db/002_override_iniziali.sql gia' applicati)."""
import base64
import copy
import json
import os
from datetime import date

import httpx
import pytest

from app.wp_client import WPClient
from tests.conftest import FIXTURES

DB_URL = os.environ.get("TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not DB_URL, reason="TEST_DATABASE_URL non impostata")


def _wp_finto(schede):
    termini = json.loads((FIXTURES / "termini.json").read_text(encoding="utf-8"))

    def handler(request: httpx.Request) -> httpx.Response:
        risorsa = request.url.path.rsplit("/", 1)[-1]
        if risorsa == "strumenti":
            return httpx.Response(200, json=schede, headers={"X-WP-TotalPages": "1"})
        return httpx.Response(200, json=termini.get(risorsa, []), headers={"X-WP-TotalPages": "1"})

    return WPClient("https://wp.test", client=httpx.Client(transport=httpx.MockTransport(handler)))


@pytest.fixture
def conn():
    import psycopg
    from psycopg.rows import dict_row
    with psycopg.connect(DB_URL, row_factory=dict_row, autocommit=True) as c:
        c.execute("TRUNCATE strumento, strumento_termine, termine, anomalia, sync_log CASCADE")
        yield c


def test_sync_completa_con_override(conn, step):
    from app.sync import esegui_sync

    mini_pia = copy.deepcopy(step)
    mini_pia.update(id=4838, slug="minipia", link="https://wp.test/minipia", stato_incentivo=[2373])
    sabatini = copy.deepcopy(step)
    sabatini.update(id=19615, slug="sabatini", link="https://wp.test/sabatini", regione=[])

    log_id = esegui_sync(DB_URL, _wp_finto([step, mini_pia, sabatini]), oggi=date(2026, 12, 17))

    log = conn.execute("SELECT * FROM sync_log WHERE id = %s", (log_id,)).fetchone()
    assert log["esito"] == "ok" and log["schede_scritte"] == 3

    righe = {r["wp_id"]: r for r in conn.execute("SELECT * FROM strumento")}
    assert righe[19562]["stato"] == "aperto" and righe[19562]["ambito"] == "regionale"
    assert righe[4838]["stato"] == "sospeso"                     # override 002
    assert righe[4838]["stato_wp"] == "Prossima Apertura"
    assert righe[19615]["ambito"] == "nazionale"                 # override 002
    assert righe[19615]["override_applicati"] == {"ambito": "nazionale"}

    coperta = conn.execute(
        "SELECT coperta_da_override FROM anomalia WHERE wp_id = 19615 AND codice = 'ambito_mancante'"
    ).fetchone()
    assert coperta["coperta_da_override"] is True
    n_termini = conn.execute("SELECT count(*) AS n FROM strumento_termine WHERE wp_id = 19562").fetchone()["n"]
    assert n_termini > 0

    # seconda sync senza MiniPIA: la scheda resta ma viene marcata come rimossa
    esegui_sync(DB_URL, _wp_finto([step, sabatini]), oggi=date(2026, 12, 17))
    assert conn.execute("SELECT presente_su_wp FROM strumento WHERE wp_id = 4838").fetchone()["presente_su_wp"] is False


def test_sync_vuota_non_svuota_il_catalogo(conn, step):
    from app.sync import esegui_sync

    esegui_sync(DB_URL, _wp_finto([step]), oggi=date(2026, 12, 17))
    with pytest.raises(RuntimeError):
        esegui_sync(DB_URL, _wp_finto([]), oggi=date(2026, 12, 17))
    assert conn.execute("SELECT presente_su_wp FROM strumento WHERE wp_id = 19562").fetchone()["presente_su_wp"]
    assert conn.execute("SELECT esito FROM sync_log ORDER BY id DESC LIMIT 1").fetchone()["esito"] == "errore"


def test_pagina_anomalie(conn, step, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", DB_URL)
    monkeypatch.setenv("ADMIN_PASSWORD", "prova")
    import importlib

    import app.main
    importlib.reload(app.main)
    from fastapi.testclient import TestClient
    from app.sync import esegui_sync

    esegui_sync(DB_URL, _wp_finto([step]), oggi=date(2026, 12, 17))
    client = TestClient(app.main.app)
    assert client.get("/admin/anomalie").status_code == 401
    auth = {"Authorization": "Basic " + base64.b64encode(b"admin:prova").decode()}
    resp = client.get("/admin/anomalie", headers=auth)
    assert resp.status_code == 200
    assert "Bando STEP Puglia" in resp.text
    assert client.get("/health").json() == {"ok": True}

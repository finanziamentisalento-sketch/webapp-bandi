"""Fixture comuni.

strumento_19562_step.json e' una scheda reale letta il 17/12/2026 (campi non usati rimossi).
termini.json: gli id e i nomi di stato_incentivo e regione sono reali; per le altre tassonomie
i nomi sono indicativi (servono solo a risolvere gli id).
"""
import copy
import json
from datetime import date
from pathlib import Path

import pytest

from app.normalize import Termine

FIXTURES = Path(__file__).parent / "fixtures"
OGGI = date(2026, 12, 17)


@pytest.fixture
def oggi():
    return OGGI


@pytest.fixture(scope="session")
def _step():
    return json.loads((FIXTURES / "strumento_19562_step.json").read_text(encoding="utf-8"))


@pytest.fixture
def step(_step):
    return copy.deepcopy(_step)


@pytest.fixture(scope="session")
def termini():
    dati = json.loads((FIXTURES / "termini.json").read_text(encoding="utf-8"))
    return {
        tax: {t["id"]: Termine(t["id"], t["slug"], t["name"], t["parent"] or None) for t in elenco}
        for tax, elenco in dati.items()
    }


def codici(strumento):
    return {a.codice for a in strumento.anomalie}

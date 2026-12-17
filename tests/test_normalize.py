from datetime import date

import pytest

from app.normalize import a_numero, applica_override, normalizza
from app.sync import elabora
from tests.conftest import codici

TUTTE_LE_REGIONI = [21, 22, 23, 24, 25, 26, 27, 28, 29, 30, 31, 32, 33, 34, 35, 36, 37, 38, 40, 41]


def test_scheda_step_reale(step, termini, oggi):
    s = normalizza(step, termini, oggi)
    assert s.wp_id == 19562
    assert s.titolo.startswith("Bando STEP Puglia")
    assert s.stato == "aperto"
    assert s.stato_wp == "Aperto"
    assert s.ambito == "regionale"
    assert s.regioni == ["Puglia"]
    assert s.dimensioni == ["micro", "piccola", "media", "grande"]
    assert s.data_apertura == date(2025, 8, 5)
    assert s.data_scadenza is None
    assert (s.importo_min, s.importo_max) == (1_000_000, 110_000_000)
    assert s.fondo_perduto_perc == 80
    assert s.de_minimis is False
    assert s.giudizio == 3.4
    assert s.genere is None and s.eta_min is None and s.eta_max is None
    assert s.matchabile is True
    assert s.termini["regione"] == [27]
    # unica anomalia: il testo segnaposto di numero_bilanci (default ACF)
    assert codici(s) == {"default_numero_bilanci"}


def test_stato_da_acf_se_tassonomia_vuota_e_scadenza_segnaposto(step, termini, oggi):
    # caso CDP 2021-27
    step["stato_incentivo"] = []
    step["acf"]["data_scadenza"] = "20271231"
    step["acf"]["valutazione_fondi_numero"] = 5
    step["acf"]["giudizio_numerico"] = 4.7
    s = normalizza(step, termini, oggi)
    assert s.stato == "aperto"
    assert s.scadenza_attendibile is False
    assert s.giudizio is None
    assert {"stato_tassonomia_vuota", "scadenza_segnaposto", "valutazione_fuori_scala"} <= codici(s)


def test_scadenza_passata_chiude_la_scheda(step, termini, oggi):
    # caso Sicurezza CCIAA Lecce: Aperto su WP, scadenza 30/09/2026
    step["acf"]["data_scadenza"] = "20260930"
    s = normalizza(step, termini, oggi)
    assert s.stato == "chiuso"
    assert "scaduto_ma_aperto" in codici(s)


def test_due_stati_tiene_il_piu_prudente(step, termini, oggi):
    # caso Trasformazioni: Prossima Apertura + Si prevede riapertura
    step["stato_incentivo"] = [2368, 2373]
    s = normalizza(step, termini, oggi)
    assert s.stato == "prossima_apertura"
    assert "stato_multiplo" in codici(s)


def test_stato_mancante(step, termini, oggi):
    step["stato_incentivo"] = []
    step["acf"]["stato_incentivo"] = ""
    s = normalizza(step, termini, oggi)
    assert s.stato == "non_definito"
    assert "stato_mancante" in codici(s)


def test_venti_regioni_diventa_nazionale(step, termini, oggi):
    # caso Microcredito / ON (con Trentino e VdA duplicati)
    step["regione"] = TUTTE_LE_REGIONI + [1647, 1648]
    s = normalizza(step, termini, oggi)
    assert s.ambito == "nazionale"
    assert s.regioni == []
    assert "nazionale_come_regioni" in codici(s)


def test_regione_vuota_e_override_nazionale(step, termini, oggi):
    # caso Nuova Sabatini: regione vuota, corretta con override
    step["regione"] = []
    s = normalizza(step, termini, oggi)
    assert s.ambito == "non_definito"
    applica_override(s, {"ambito": "nazionale"})
    assert s.ambito == "nazionale"
    assert s.override_applicati == {"ambito": "nazionale"}
    anomalia = next(a for a in s.anomalie if a.codice == "ambito_mancante")
    assert anomalia.coperta_da_override is True


def test_misura_locale(step, termini, oggi):
    step["acf"]["provincia"] = ["Lecce"]
    s = normalizza(step, termini, oggi)
    assert s.ambito == "locale"
    assert s.province == ["Lecce"]


def test_testo_segnaposto_e_percentuale_fuori_scala(step, termini, oggi):
    # caso #Innovati
    step["acf"]["descrizione_lunga"] = "descrizione lunga2 testo"
    step["acf"]["faq_repeater"] = [{"domanda": "domanda1_innovati", "risposta": "x"}]
    step["acf"]["fondo_perduto_%"] = 5000
    s = normalizza(step, termini, oggi)
    assert "testo_segnaposto" in codici(s)
    assert "percentuale_fuori_scala" in codici(s)
    assert s.fondo_perduto_perc is None


def test_importi_e_eta_non_validi(step, termini, oggi):
    # caso Resto al Sud classico / NIDI
    step["acf"]["richiesta_max"] = "1400.000"
    step["acf"]["requisiti_soggettivi"] = {"eta_minima": 18, "eta_massima": -1, "genere": "Donna"}
    s = normalizza(step, termini, oggi)
    assert s.importo_max is None
    assert s.eta_min == 18 and s.eta_max is None
    assert s.genere == "Donna"
    assert {"numero_non_valido", "eta_non_valida"} <= codici(s)


def test_dimensioni_da_acf_se_tassonomia_vuota(step, termini, oggi):
    step["dimensione_impresa"] = []
    step["acf"]["dimensione_impresa"] = ["media", "grande"]
    s = normalizza(step, termini, oggi)
    assert s.dimensioni == ["media", "grande"]
    assert "dimensioni_tassonomia_vuota" in codici(s)


def test_default_a_chi_chiederlo_e_attiva_no(step, termini, oggi):
    step["acf"]["autorita"] = "MIMIT"
    step["acf"]["attiva"] = "No"
    s = normalizza(step, termini, oggi)
    assert {"default_a_chi_chiederlo", "attiva_no"} <= codici(s)


def test_termine_sconosciuto(step, termini, oggi):
    step["regione"] = [27, 99999]
    s = normalizza(step, termini, oggi)
    assert s.regioni == ["Puglia"]
    assert "termine_sconosciuto" in codici(s)


def test_override_non_valido_ignorato(step, termini, oggi):
    s = normalizza(step, termini, oggi)
    applica_override(s, {"stato": "riaperto", "campo_inventato": 1, "matchabile": False,
                         "data_scadenza": "2027-01-20"})
    assert s.stato == "aperto"
    assert s.matchabile is False
    assert s.data_scadenza == date(2027, 1, 20)
    assert set(s.override_applicati) == {"matchabile", "data_scadenza"}


def test_elabora_salta_scheda_malformata(step, termini, oggi):
    risultato = elabora([{"senza_id": True}, step], termini, {19562: {"stato": "sospeso"}}, oggi)
    assert [s.wp_id for s in risultato] == [19562]
    assert risultato[0].stato == "sospeso"


@pytest.mark.parametrize("valore,atteso", [
    (None, (None, True)), ("", (None, True)), (False, (None, True)), (0, (0.0, True)),
    (1.5, (1.5, True)), ("1,5", (1.5, True)), ("1.000.000", (1_000_000.0, True)),
    ("€ 50.000", (50_000.0, True)), ("1400.000", (None, False)), ("abc", (None, False)),
])
def test_a_numero(valore, atteso):
    assert a_numero(valore) == atteso

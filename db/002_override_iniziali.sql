-- Webapp bandi - correzioni iniziali dall'audit del 17/12/2026
-- Valgono finche' la scheda non viene corretta su WordPress: a quel punto si possono disattivare
-- (UPDATE override SET attivo = false WHERE id = ...).
-- Eseguire in DBeaver DOPO 001_schema.sql. Idempotente.

BEGIN;

INSERT INTO override (wp_id, campo, valore, nota) VALUES
    -- Stato
    (19339, 'stato', '"chiuso"',  'Sicurezza CCIAA Lecce: proroga terminata il 31/07/2026, su WP risulta Aperto'),
    (4838,  'stato', '"sospeso"', 'MiniPIA ordinario: sospeso dal 03/03/2026 (DGR 176/2026), su WP Prossima apertura'),
    (4852,  'stato', '"sospeso"', 'MiniPIA Turismo: sospeso dal 03/03/2026 (DGR 176/2026), su WP Prossima apertura'),
    (4917,  'stato', '"sospeso"', 'CDP 2021-27: probabile sospensione (DGR 176/2026), da verificare; tassonomia stato vuota su WP'),
    -- Schede escluse dal matching
    (4905,  'matchabile', 'false', 'Maestro Artigiano: riconoscimento, non incentivo finanziario'),
    (2782,  'matchabile', 'false', 'PoC UTT 2022: beneficiari universita'', scheda segnaposto'),
    (2780,  'matchabile', 'false', 'Buono fiere 2022: misura chiusa, scheda segnaposto pubblicata'),
    (2783,  'matchabile', 'false', 'KDT JU 2022: misura chiusa, scheda segnaposto pubblicata'),
    (2779,  'matchabile', 'false', 'Marchi+ 2022: misura chiusa, scheda segnaposto pubblicata'),
    (4784,  'matchabile', 'false', 'Resto al Sud classico: verificare se sostituito da Resto al Sud 2.0 (19614), evita doppioni'),
    -- Ambito nazionale (su WP regione vuota)
    (19615, 'ambito', '"nazionale"', 'Nuova Sabatini: misura nazionale'),
    (19724, 'ambito', '"nazionale"', 'Conto Termico 3.0: misura nazionale'),
    (19605, 'ambito', '"nazionale"', 'Iperammortamento: misura nazionale'),
    (19323, 'ambito', '"nazionale"', 'Fondo 394 SIMEST: misura nazionale'),
    (19604, 'ambito', '"nazionale"', 'Voucher Cloud/Cyber MIMIT: misura nazionale'),
    -- Regime di aiuto
    (19724, 'de_minimis', 'false', 'Conto Termico 3.0: regime GBER, su WP de minimis = Si'' (valore di default)'),
    (19605, 'de_minimis', 'false', 'Iperammortamento: misura fiscale generale, su WP de minimis = Si'' (valore di default)')
ON CONFLICT (wp_id, campo) WHERE attivo DO NOTHING;

INSERT INTO schema_migrazione (nome) VALUES ('002_override_iniziali') ON CONFLICT (nome) DO NOTHING;

COMMIT;

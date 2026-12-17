-- Webapp bandi - schema fase 2 (catalogo strumenti, override, anomalie, log sincronizzazione)
-- Eseguire in DBeaver sul database della webapp, come utente proprietario.
-- Idempotente: si puo' rilanciare senza errori.

BEGIN;

CREATE TABLE IF NOT EXISTS schema_migrazione (
    nome        text PRIMARY KEY,
    eseguita_at timestamptz NOT NULL DEFAULT now()
);

-- Termini delle tassonomie WordPress usate per filtri e matching
CREATE TABLE IF NOT EXISTS termine (
    tassonomia text    NOT NULL,
    term_id    integer NOT NULL,
    slug       text    NOT NULL,
    nome       text    NOT NULL,
    parent_id  integer,
    PRIMARY KEY (tassonomia, term_id)
);

-- Una riga per scheda strumento letta da WordPress, con i campi normalizzati
-- (override gia' applicati) e il JSON originale
CREATE TABLE IF NOT EXISTS strumento (
    wp_id                integer     PRIMARY KEY,
    slug                 text        NOT NULL,
    titolo               text        NOT NULL,
    titolo_breve         text,
    url                  text        NOT NULL,
    descrizione_breve    text,
    wp_status            text        NOT NULL,
    wp_modified          timestamptz,
    presente_su_wp       boolean     NOT NULL DEFAULT true,
    stato_wp             text,
    stato                text        NOT NULL,
    data_apertura        date,
    data_scadenza        date,
    scadenza_attendibile boolean     NOT NULL DEFAULT true,
    ambito               text        NOT NULL,
    regioni              text[]      NOT NULL DEFAULT '{}',
    province             text[]      NOT NULL DEFAULT '{}',
    dimensioni           text[]      NOT NULL DEFAULT '{}',
    importo_min          numeric(14,2),
    importo_max          numeric(14,2),
    progetto_min         numeric(14,2),
    progetto_max         numeric(14,2),
    fondo_perduto_perc   numeric(5,2),
    de_minimis           boolean,
    eta_min              smallint,
    eta_max              smallint,
    genere               text,
    giudizio             numeric(3,2),
    matchabile           boolean     NOT NULL DEFAULT true,
    override_applicati   jsonb       NOT NULL DEFAULT '{}'::jsonb,
    raw                  jsonb       NOT NULL,
    synced_at            timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT strumento_stato_chk CHECK (stato IN
        ('aperto','in_scadenza','prossima_apertura','sospeso','chiuso','non_definito')),
    CONSTRAINT strumento_ambito_chk CHECK (ambito IN
        ('nazionale','regionale','locale','non_definito'))
);

CREATE INDEX IF NOT EXISTS strumento_stato_idx ON strumento (stato) WHERE matchabile AND presente_su_wp;

-- Termini assegnati a ciascuna scheda
CREATE TABLE IF NOT EXISTS strumento_termine (
    wp_id      integer NOT NULL REFERENCES strumento (wp_id) ON DELETE CASCADE,
    tassonomia text    NOT NULL,
    term_id    integer NOT NULL,
    PRIMARY KEY (wp_id, tassonomia, term_id)
);

CREATE INDEX IF NOT EXISTS strumento_termine_term_idx ON strumento_termine (tassonomia, term_id);

-- Correzioni manuali: prevalgono sul dato letto da WordPress
-- campo ammessi: stato, data_scadenza, scadenza_attendibile, ambito, regioni, dimensioni,
-- importo_min, importo_max, fondo_perduto_perc, de_minimis, eta_min, eta_max, matchabile
CREATE TABLE IF NOT EXISTS override (
    id         serial      PRIMARY KEY,
    wp_id      integer     NOT NULL,
    campo      text        NOT NULL,
    valore     jsonb       NOT NULL,
    nota       text        NOT NULL,
    autore     text        NOT NULL DEFAULT 'andrea',
    attivo     boolean     NOT NULL DEFAULT true,
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE UNIQUE INDEX IF NOT EXISTS override_attivo_uq ON override (wp_id, campo) WHERE attivo;

-- Anomalie rilevate all'ultima sincronizzazione (la tabella viene riscritta a ogni sync)
CREATE TABLE IF NOT EXISTS anomalia (
    id                  serial      PRIMARY KEY,
    wp_id               integer     NOT NULL,
    codice              text        NOT NULL,
    gravita             smallint    NOT NULL,
    campo               text,
    messaggio           text        NOT NULL,
    coperta_da_override boolean     NOT NULL DEFAULT false,
    rilevata_at         timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT anomalia_gravita_chk CHECK (gravita IN (1, 2, 3))
);

CREATE INDEX IF NOT EXISTS anomalia_wp_id_idx ON anomalia (wp_id);

CREATE TABLE IF NOT EXISTS sync_log (
    id             serial      PRIMARY KEY,
    avviato_at     timestamptz NOT NULL DEFAULT now(),
    concluso_at    timestamptz,
    esito          text        NOT NULL DEFAULT 'in_corso',
    schede_lette   integer     NOT NULL DEFAULT 0,
    schede_scritte integer     NOT NULL DEFAULT 0,
    anomalie       integer     NOT NULL DEFAULT 0,
    errore         text,
    CONSTRAINT sync_log_esito_chk CHECK (esito IN ('in_corso','ok','errore'))
);

INSERT INTO schema_migrazione (nome) VALUES ('001_schema') ON CONFLICT (nome) DO NOTHING;

COMMIT;

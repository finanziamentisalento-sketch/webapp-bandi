"""Lettura della REST API di WordPress (schede strumenti pubblicate e termini delle tassonomie)."""
from __future__ import annotations

import logging
from typing import Any, Iterator

import httpx

from .normalize import Termine

log = logging.getLogger(__name__)

USER_AGENT = "webapp-bandi-sync/1.0"


class WPClient:
    def __init__(self, base_url: str, timeout: float = 30.0, client: httpx.Client | None = None):
        self.base_url = base_url.rstrip("/")
        self._client = client or httpx.Client(timeout=timeout, headers={"User-Agent": USER_AGENT},
                                              follow_redirects=True)

    def close(self) -> None:
        self._client.close()

    def _pagine(self, path: str, params: dict[str, Any]) -> Iterator[list[dict[str, Any]]]:
        pagina = 1
        while True:
            url = f"{self.base_url}/wp-json/wp/v2/{path}"
            resp = self._client.get(url, params={**params, "page": pagina})
            # WordPress risponde 400 quando si chiede una pagina oltre l'ultima
            if resp.status_code == 400 and pagina > 1:
                return
            resp.raise_for_status()
            dati = resp.json()
            totale_pagine = int(resp.headers.get("X-WP-TotalPages", "1") or 1)
            log.debug("letto %s pagina %d/%d (%d elementi)", path, pagina, totale_pagine, len(dati))
            yield dati
            if pagina >= totale_pagine or not dati:
                return
            pagina += 1

    def leggi_strumenti(self) -> list[dict[str, Any]]:
        schede: list[dict[str, Any]] = []
        for blocco in self._pagine("strumenti", {"per_page": 50, "status": "publish", "acf_format": "standard"}):
            schede.extend(blocco)
        log.info("lette %d schede strumenti da WordPress", len(schede))
        return schede

    def leggi_termini(self, tassonomia: str) -> dict[int, Termine]:
        termini: dict[int, Termine] = {}
        for blocco in self._pagine(tassonomia, {"per_page": 100, "_fields": "id,name,slug,parent",
                                               "hide_empty": "false"}):
            for t in blocco:
                termini[int(t["id"])] = Termine(
                    term_id=int(t["id"]),
                    slug=str(t.get("slug") or ""),
                    nome=str(t.get("name") or "").replace("&amp;", "&"),
                    parent_id=int(t["parent"]) if t.get("parent") else None,
                )
        log.debug("tassonomia %s: %d termini", tassonomia, len(termini))
        return termini

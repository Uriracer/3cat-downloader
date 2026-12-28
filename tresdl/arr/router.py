"""HTTP endpoints for Sonarr/Radarr (see README.md next to this file).

* ``/arr/newznab/api``        Newznab indexer (``t=caps|search|tvsearch|movie``)
* ``/arr/nzb/<token>.nzb``    pseudo-NZB of one release
* ``/sabnzbd/api`` and ``/api``  SABnzbd download-client API (``mode=...``)
* ``/api/arr/mappings``, ``/api/arr/lookup``  manual correspondences (web page)

Every Sonarr/Radarr request needs the API key (``apikey`` parameter or
``X-Api-Key`` header), in desktop and server mode alike. Errors use each
protocol's format. The ``/api/arr/*`` endpoints are for the web page and use
its login, like the rest of ``/api``.
"""
from __future__ import annotations

import hmac
import logging
from typing import Any, Callable, Optional

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse, Response

from . import releases as rl
from .indexer import Indexer
from .mappings import KINDS, Mapping, MappingStore
from .numbering import parse_tvdb_number, tvdb_episodes
from .sabnzbd import SAB_VERSION, SabError, SabnzbdService

log = logging.getLogger(__name__)

MAX_NZB_BYTES = 1_000_000


def _key_ok(request: Request, expected: str) -> bool:
    given = request.query_params.get("apikey") or request.headers.get("x-api-key") or ""
    return bool(expected) and hmac.compare_digest(given.encode("utf-8"), expected.encode("utf-8"))


def _xml(text: str, status: int = 200) -> Response:
    return Response(text, status_code=status, media_type="application/xml; charset=utf-8")


def _int(value: Optional[str], default: int = 0) -> int:
    try:
        return max(0, int(value or default))
    except ValueError:
        return default


def create_arr_router(client: Any, manager: Any, settings_getter: Callable[[], Any],
                      *, data_dir: Any = None, lookup: Any = None) -> APIRouter:
    from pathlib import Path

    router = APIRouter(include_in_schema=False)
    if data_dir is None:
        from ..config import app_data_dir
        data_dir = app_data_dir()
    if lookup is None:
        from .lookup import SeriesLookup
        lookup = SeriesLookup(cache_dir=Path(data_dir))
    indexer = Indexer(client, lookup, MappingStore(Path(data_dir)))
    router.indexer = indexer  # type: ignore[attr-defined]  # for tests
    sab = SabnzbdService(client, manager, settings_getter, data_dir=data_dir)
    router.sab = sab  # type: ignore[attr-defined]  # for tests

    def api_key() -> str:
        return str(getattr(settings_getter(), "api_key", "") or "")

    # ------------------------------------------------------------ newznab
    @router.get("/arr/newznab/api")
    @router.get("/arr/newznab/api/")
    async def newznab(request: Request) -> Response:
        params = request.query_params
        if not _key_ok(request, api_key()):
            return _xml(rl.error_xml(100, "Incorrect user credentials"))
        t = (params.get("t") or "").lower()
        if t == "caps":
            return _xml(rl.caps_xml())
        cats = {int(c) for c in (params.get("cat") or "").replace(" ", "").split(",") if c.isdigit()}
        wants_movies = (t == "movie") or (bool(cats) and all(2000 <= c < 3000 for c in cats))
        q = (params.get("q") or "").strip()
        tvdb_id, tvmaze_id = _int(params.get("tvdbid")) or None, _int(params.get("tvmazeid")) or None
        tmdb_id = _int(params.get("tmdbid")) or None
        imdb_id = (params.get("imdbid") or "").strip().lower().removeprefix("tt") or None
        if imdb_id and not imdb_id.isdigit():
            imdb_id = None
        offset, limit = _int(params.get("offset")), _int(params.get("limit"), 100) or 100
        try:
            if t not in ("search", "tvsearch", "movie"):
                return _xml(rl.error_xml(202, f"No such function ({t})"))
            if t == "tvsearch" and (tvdb_id or tvmaze_id):
                found = await run_in_threadpool(indexer.tv_search, q, params.get("season"), params.get("ep"),
                                                tvdb_id, tvmaze_id)
            elif t in ("movie", "search") and (tmdb_id or imdb_id):
                found = await run_in_threadpool(indexer.movie_search, q, tmdb_id, imdb_id)
            elif not q:
                found = await run_in_threadpool(indexer.rss, wants_movies)
            elif wants_movies:
                found = await run_in_threadpool(indexer.movie_search, q)
            else:
                found = await run_in_threadpool(indexer.tv_search, q, params.get("season"), params.get("ep"))
        except Exception as exc:
            log.warning("Newznab search failed (%s): %s", q, exc)
            return _xml(rl.error_xml(900, f"Error de 3cat: {exc}"))
        ids = " ".join(f"{k}={v}" for k, v in (("tvdbid", tvdb_id), ("tvmazeid", tvmaze_id),
                                                ("tmdbid", tmdb_id), ("imdbid", imdb_id)) if v)
        log.info("Newznab t=%s q=%r %sseason=%s ep=%s -> %d resultats", t, q, ids + " " if ids else "",
                 params.get("season"), params.get("ep"), len(found))
        page = found[offset:offset + limit]
        return _xml(rl.rss_feed(page, base_url=str(request.base_url), api_key=api_key(),
                                offset=offset, total=len(found)))

    @router.get("/arr/nzb/{token}.nzb")
    async def nzb(token: str, request: Request) -> Response:
        if not _key_ok(request, api_key()):
            return _xml(rl.error_xml(100, "Incorrect user credentials"), status=401)
        try:
            tok = rl.Token.decode(token)
        except ValueError as exc:
            return _xml(rl.error_xml(300, str(exc)), status=404)
        filename = f"{tok.title}.nzb".replace('"', "")
        return Response(rl.build_nzb(tok), media_type="application/x-nzb",
                        headers={"Content-Disposition": f'attachment; filename="{filename}"'})

    # ------------------------------------------------------------ sabnzbd
    async def sabnzbd(request: Request) -> Response:
        params = request.query_params
        mode = (params.get("mode") or "").lower()
        if mode == "version":   # SABnzbd answers this without a key too
            return JSONResponse({"version": SAB_VERSION})
        if not (params.get("apikey") or request.headers.get("x-api-key")):
            return JSONResponse({"status": False, "error": "API Key Required"})
        if not _key_ok(request, api_key()):
            return JSONResponse({"status": False, "error": "API Key Incorrect"})
        try:
            return JSONResponse(await _sab_mode(mode, request))
        except SabError as exc:
            return JSONResponse({"status": False, "error": str(exc)})

    async def _sab_mode(mode: str, request: Request) -> dict:
        params = request.query_params
        category = params.get("category") or None
        start, limit = _int(params.get("start")), _int(params.get("limit"))
        name = (params.get("name") or "").lower()
        values = [v for v in (params.get("value") or "").split(",") if v]
        delete_files = params.get("del_files") in ("1", "true", "True")
        if mode == "get_config":
            return sab.config()
        if mode == "fullstatus":
            return {"status": {"completedir": sab.complete_dir(), "paused": False}}
        if mode == "queue":
            if name == "delete":
                return {"status": await run_in_threadpool(sab.delete, values, delete_files), "nzo_ids": values}
            if name in ("pause", "resume", "priority", "change_cat"):
                return {"status": True}
            return await run_in_threadpool(sab.queue, category, start, limit)
        if mode == "history":
            if name == "delete":
                return {"status": await run_in_threadpool(sab.delete, values, delete_files)}
            return await run_in_threadpool(sab.history, category, start, limit)
        if mode in ("addfile", "addlocalfile", "addurl"):
            data = await _nzb_bytes(mode, request)
            try:
                token = rl.token_from_nzb(data)
            except ValueError as exc:
                raise SabError(str(exc)) from exc
            nzo_id = await run_in_threadpool(sab.add, token, params.get("cat"))
            return {"status": True, "nzo_ids": [nzo_id]}
        if mode == "retry":
            nzo_id = await run_in_threadpool(sab.retry, params.get("value") or "")
            return {"status": nzo_id is not None, "nzo_id": nzo_id}
        if mode in ("pause", "resume", "warnings", "server_stats", "status", "shutdown", "restart"):
            return {"status": True, "warnings": []} if mode == "warnings" else {"status": True}
        raise SabError(f"Mode no suportat: {mode or '(cap)'}")

    async def _nzb_bytes(mode: str, request: Request) -> bytes:
        if mode == "addurl":
            url = request.query_params.get("name") or ""
            marker = "/arr/nzb/"
            if marker not in url:
                raise SabError("Només s'accepten enllaços de 3Cat Downloader.")
            token = url.split(marker, 1)[1].split(".nzb", 1)[0]
            try:
                return rl.build_nzb(rl.Token.decode(token))
            except ValueError as exc:
                raise SabError(str(exc)) from exc
        form = await request.form()
        upload = form.get("name") or form.get("nzbfile")
        if upload is None or isinstance(upload, str):
            raise SabError("No s'ha rebut cap fitxer NZB.")
        data = await upload.read(MAX_NZB_BYTES + 1)
        if len(data) > MAX_NZB_BYTES:
            raise SabError("El fitxer NZB és massa gran.")
        return data

    for path in ("/sabnzbd/api", "/api"):
        router.add_api_route(path, sabnzbd, methods=["GET", "POST"])

    # ------------------------------------------------- manual correspondences
    mappings = indexer.mappings

    def check_kind(kind: str) -> None:
        if kind not in KINDS:
            raise HTTPException(status_code=422, detail="El tipus ha de ser «series» o «movie».")

    @router.get("/api/arr/mappings")
    async def list_mappings() -> dict:
        return {"mappings": [m.to_dict() for m in mappings.all()]}

    @router.post("/api/arr/mappings")
    async def add_mapping(body: dict) -> dict:
        kind = str(body.get("kind") or "")
        check_kind(kind)
        title = str(body.get("title") or "").strip()[:200]
        try:
            remote_id = int(body.get("remote_id") or 0)
        except (TypeError, ValueError):
            remote_id = 0
        if not title or remote_id <= 0:
            raise HTTPException(status_code=422, detail="Cal el nom a 3cat i l'identificador.")
        anchor = _anchor(kind, body.get("anchor_3cat"), body.get("anchor_tvdb"))
        mapping = await run_in_threadpool(_checked_mapping, kind, title, remote_id, anchor)
        mappings.add(mapping)
        log.info("Correspondència: «%s» (3cat) = %s %s «%s»%s", mapping.title,
                 "TheTVDB" if kind == "series" else "TMDB", remote_id, mapping.remote_title,
                 f", capítol {anchor[0]} = S{anchor[1]:02d}E{anchor[2]:02d}" if anchor else "")
        return mapping.to_dict()

    def _anchor(kind: str, number: Any, tvdb: Any) -> Optional[list[int]]:
        """[3cat capítol, season, episode] from the form, None when both are empty."""
        number_text, tvdb_text = str(number or "").strip(), str(tvdb or "").strip()
        if not number_text and not tvdb_text:
            return None
        if kind != "series":
            raise HTTPException(status_code=422, detail="Només les sèries poden tenir un punt de numeració.")
        se = parse_tvdb_number(tvdb_text)
        if not number_text.isdigit() or int(number_text) <= 0 or se is None or se[0] <= 0:
            raise HTTPException(status_code=422, detail="Per a la numeració cal el número del capítol a 3cat "
                                                        "(p. ex. 1098) i el de TheTVDB (p. ex. S30E09).")
        return [int(number_text), se[0], se[1]]

    def _checked_mapping(kind: str, title: str, remote_id: int, anchor: Optional[list[int]] = None) -> Mapping:
        """The mapping with 3cat's exact name and Sonarr/Radarr's title; 404 if either is unknown."""
        if kind == "series":
            found = [p.title for p in indexer.programmes(title)]
            if not found:
                similar = [p.title for p in client.search(title, limit=3)]
                hint = f" Potser és «{'», «'.join(similar)}»?" if similar else ""
                raise HTTPException(status_code=404,
                                    detail=f"No hi ha cap programa de 3cat que es digui «{title}».{hint}")
            info = lookup.find(tvdb_id=remote_id)
            remote = info.sonarr_title if info else ""
            service = "TheTVDB"
            if anchor and remote and not any((t.season, t.number) == (anchor[1], anchor[2])
                                             for t in tvdb_episodes(info.episodes if info else [])):
                raise HTTPException(status_code=422, detail=f"{remote} no té cap capítol "
                                                            f"S{anchor[1]:02d}E{anchor[2]:02d} a TheTVDB.")
        else:
            found = [f.program_title or f.title for f in indexer.films_named([title])]
            if not found:
                raise HTTPException(status_code=404, detail=f"No hi ha cap pel·lícula de 3cat que es digui «{title}».")
            info = lookup.movie(tmdb_id=remote_id)
            remote = f"{info.title} ({info.year})" if info and info.year else (info.title if info else "")
            service = "TMDB"
        if not remote:
            raise HTTPException(status_code=404, detail=f"No s'ha trobat l'identificador {remote_id} a {service} "
                                                        "(o el servei no respon).")
        return Mapping(kind, found[0], remote_id, remote, anchor)

    @router.delete("/api/arr/mappings")
    async def delete_mapping(kind: str = Query(...), title: str = Query(..., max_length=200)) -> dict:
        check_kind(kind)
        if not mappings.remove(kind, title):
            raise HTTPException(status_code=404, detail="Aquesta correspondència no existeix.")
        return {"ok": True}

    @router.get("/api/arr/mappings/numbering")
    async def mapping_numbering(title: str = Query(..., max_length=200)) -> dict:
        """The last episodes of a series numbered from its fixed point, to check it."""
        try:
            return await run_in_threadpool(indexer.numbering_report, title)
        except Exception as exc:
            log.warning("Numbering report failed (%s): %s", title, exc)
            raise HTTPException(status_code=502, detail=f"No s'ha pogut consultar 3cat: {exc}") from exc

    @router.get("/api/arr/lookup")
    async def remote_lookup(kind: str = Query(...), q: str = Query("", max_length=200)) -> dict:
        """TheTVDB series (as Sonarr finds them) or TMDB films (as Radarr finds them) called ``q``."""
        check_kind(kind)
        query = q.strip()
        if not query:
            return {"results": []}
        if kind == "series":
            hits = await run_in_threadpool(lookup.search, query)
            results = [{"id": h.tvdb_id, "title": h.title, "year": (h.first_aired or "")[:4]} for h in hits]
        else:
            hits = await run_in_threadpool(lookup.movie_search, query)
            results = [{"id": h.tmdb_id, "title": h.title, "year": str(h.year or "")} for h in hits]
        wanted = rl.normalize(query)
        results.sort(key=lambda r: rl.normalize(r["title"]) != wanted)   # exact titles first, stable otherwise
        return {"results": results[:20]}

    return router

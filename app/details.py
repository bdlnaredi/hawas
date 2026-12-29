"""Looks up series details on TMDB (needs the owner's free API key)."""
import http.client
import json
import os
import re
import socket
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request

import parser as names

API = os.environ.get("HAWAS_TMDB_API", "https://api.themoviedb.org/3")
IMG = os.environ.get("HAWAS_TMDB_IMG", "https://image.tmdb.org/t/p")


class LookupFailed(Exception):
    pass


def clean_key(text):
    """Accepts either TMDB key, even when pasted with spaces, quotes, a label or 'Bearer'."""
    t = re.sub(r"[\s\"'\u200b-\u200f\u2060\ufeff\u2018-\u201d]", "", text)
    t = re.sub(r"^(authorization:)?bearer", "", t, flags=re.I)
    if re.fullmatch(r"[0-9a-fA-F]{32}", t) or re.fullmatch(r"eyJ[\w-]+\.[\w-]+\.[\w-]+", t, re.ASCII):
        return t
    raise LookupFailed(f"That doesn't look like a TMDB key ({len(t)} characters). Copy the 32-character "
                       "API Key, or the long API Read Access Token that starts with eyJ.")


def why(e):
    e = getattr(e, "reason", e)
    if isinstance(e, socket.gaierror):
        return "its address couldn't be looked up (DNS)"
    if isinstance(e, TimeoutError):
        return "it took too long to answer"
    if isinstance(e, ssl.SSLError):
        return f"the secure connection failed: {e}"
    if isinstance(e, (ConnectionError, http.client.HTTPException)):
        return "the connection was cut"
    return str(e) or type(e).__name__


def _open(url, headers=None, limit=8_000_000):
    for attempt in range(3):
        try:
            return _once(url, headers, limit)
        except (OSError, http.client.HTTPException) as e:
            if attempt == 2:
                print("tmdb:", type(e).__name__, why(e), flush=True)
                raise LookupFailed(f"Couldn't reach {urllib.parse.urlparse(url).hostname}: {why(e)}")
            time.sleep(1 + attempt)


def _once(url, headers, limit):
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers=headers or {}), timeout=20) as r:
            return r.read(limit)
    except urllib.error.HTTPError as e:
        if e.code in (401, 403):
            raise LookupFailed("TMDB didn't accept the key. Check it in Settings.")
        if e.code == 404:
            raise LookupFailed("TMDB no longer has that entry")
        raise LookupFailed(f"TMDB answered with error {e.code}. Try again later.")


def call(key, path, **params):
    headers = {"Accept": "application/json"}
    if len(key) > 60:  # the long "read access token"
        headers["Authorization"] = "Bearer " + key
    else:
        params["api_key"] = key
    try:
        return json.loads(_open(f"{API}{path}?{urllib.parse.urlencode(params)}", headers))
    except ValueError:
        raise LookupFailed("TMDB sent an answer Hawas couldn't read")


def search(key, title):
    out = []
    for r in call(key, "/search/tv", query=title, include_adult="true").get("results", [])[:12]:
        out.append({"tmdb_id": r["id"], "title": r.get("name") or "", "original": r.get("original_name") or "",
                    "year": (r.get("first_air_date") or "")[:4], "plot": r.get("overview") or "",
                    "poster": r.get("poster_path") or "",
                    "indian": "IN" in (r.get("origin_country") or []) or r.get("original_language") == "hi"})
    return out


def sure_match(results, title, year):
    """Only an Indian show with the same name, the same year when known, and no rival."""
    k = names.key(title)
    hits = [r for r in results if r["indian"] and k in (names.key(r["title"]), names.key(r["original"]))]
    if year:
        hits = [r for r in hits if r["year"] == year[:4]]
    return hits[0] if len(hits) == 1 else None


def fetch(key, tmdb_id):
    d = call(key, f"/tv/{int(tmdb_id)}", append_to_response="aggregate_credits")
    cast = d.get("aggregate_credits", {}).get("cast", [])
    return {"tmdb_id": d["id"], "year": (d.get("first_air_date") or "")[:4], "plot": d.get("overview") or "",
            "platform": ((d.get("networks") or [{}])[0]).get("name") or "",
            "actors": ", ".join(c["name"] for c in cast[:8] if c.get("name")),
            "director": ", ".join(c["name"] for c in d.get("created_by", []) if c.get("name")),
            "genres": ", ".join(g["name"] for g in d.get("genres", [])),
            "season_eps": {str(s["season_number"]): s["episode_count"] for s in d.get("seasons", [])
                           if s.get("season_number") and s.get("episode_count")},
            "poster": d.get("poster_path") or ""}


def poster(path):
    data = _open(f"{IMG}/w500{urllib.parse.quote(path)}")
    if data[:3] != b"\xff\xd8\xff" and data[:8] != b"\x89PNG\r\n\x1a\n":
        raise LookupFailed("The poster wasn't an image")
    return data

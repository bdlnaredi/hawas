"""Looks up series details on TMDB (needs the owner's free API key)."""
import json
import os
import urllib.error
import urllib.parse
import urllib.request

import parser as names

API = os.environ.get("HAWAS_TMDB_API", "https://api.themoviedb.org/3")
IMG = os.environ.get("HAWAS_TMDB_IMG", "https://image.tmdb.org/t/p")


class LookupFailed(Exception):
    pass


def _open(url, headers=None, limit=8_000_000):
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers=headers or {}), timeout=20) as r:
            return r.read(limit)
    except urllib.error.HTTPError as e:
        if e.code in (401, 403):
            raise LookupFailed("TMDB didn't accept the key. Check it in Settings.")
        if e.code == 404:
            raise LookupFailed("TMDB no longer has that entry")
        raise LookupFailed(f"TMDB answered with error {e.code}. Try again later.")
    except (OSError, ValueError):
        raise LookupFailed("Couldn't reach TMDB. Some Indian internet providers block it.")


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

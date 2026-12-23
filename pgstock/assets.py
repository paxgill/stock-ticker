"""Sends the page and its files so the browser rarely has to ask twice.

Every file gets an address with a hash of its contents, so browsers can keep it for good and
still see a change right away. There's no build step: an import map in the page points the plain
names in the code at those addresses. Browsers without import maps use the plain names.
"""
import base64
import gzip
import hashlib
import json
import mimetypes
import os
import posixpath
import re
import threading

from flask import Response, abort, request
from werkzeug.utils import safe_join

YEAR = "public, max-age=31536000, immutable"
IMPORT = re.compile(r"""^(?:import|export)\s(?:[^'"]*\sfrom\s)?['"](\.[^'"]+)['"]""", re.M)
TEXT = ("text/", "application/json", "application/manifest", "image/svg")


def compressible(kind: str) -> bool:
    return kind.startswith(TEXT)


class File:
    def __init__(self, path, stamp):
        with open(path, "rb") as f:
            self.body = f.read()
        self.stamp, self.hash = stamp, hashlib.sha256(self.body).hexdigest()[:12]
        kind = "application/manifest+json" if path.endswith(".webmanifest") else mimetypes.guess_type(path)[0]
        # Windows can have the wrong type for .js in its registry, and then modules don't run
        kind = "text/javascript" if path.endswith(".js") else kind or "application/octet-stream"
        self.kind = f"{kind}; charset=utf-8" if kind.startswith("text/") else kind
        self._small = None

    @property
    def small(self):
        """The compressed body, or None if it isn't worth it"""
        if self._small is None and compressible(self.kind) and len(self.body) > 500:
            self._small = gzip.compress(self.body, 9, mtime=0)
        return self._small


class Assets:
    def __init__(self, root):
        self.root, self.files, self.page, self.lock = root, {}, None, threading.Lock()

    def get(self, name: str) -> File | None:
        path = safe_join(self.root, name)
        try:
            s = os.stat(path)
        except (OSError, TypeError, ValueError):
            return None
        stamp, have = (s.st_mtime_ns, s.st_size), self.files.get(name)
        if have is None or have.stamp != stamp:
            if not os.path.isfile(path):
                return None
            have = self.files[name] = File(path, stamp)
        return have

    def url(self, name):
        return f"/{name}?v={self.get(name).hash}"

    def needed(self, start) -> list:
        """The modules start imports, and the ones they import"""
        seen, todo = [], [start]
        while todo:
            name = todo.pop(0)
            if name in seen or self.get(name) is None:
                continue
            seen.append(name)
            code = self.get(name).body.decode()
            todo += [posixpath.normpath(posixpath.join(posixpath.dirname(name), x)) for x in IMPORT.findall(code)]
        return seen

    def index(self):
        """(the page with hashed addresses, hash of the import map for the security policy)"""
        names = sorted(posixpath.join(os.path.relpath(d, self.root).replace(os.sep, "/"), f).removeprefix("./")
                       for d, _, files in os.walk(self.root) for f in files if f.endswith((".js", ".css", ".html")) and f != "sw.js")
        stamp = [(n, self.get(n).hash) for n in names]
        with self.lock:
            if self.page is None or self.page[0] != stamp:
                self.page = (stamp, *self._build([n for n in names if n.endswith(".js")]))
            return self.page[1:]

    def _build(self, scripts):
        html = self.get("index.html").body.decode()
        table = json.dumps({"imports": {f"/{n}": self.url(n) for n in scripts}}, separators=(",", ":"))
        for name in ("css/app.css", "js/theme.js", "js/main.js"):
            html = html.replace(f'"/{name}"', f'"{self.url(name)}"')
        html = html.replace("<html ", f'<html data-plotly="{self.url("vendor/plotly/plotly-finance.min.js")}" ', 1)
        early = "".join(f'<link rel="modulepreload" href="{self.url(n)}">\n' for n in self.needed("js/main.js"))
        first = html.index("<script")               # an import map has to come before any module
        html = f'{html[:first]}<script type="importmap">{table}</script>\n{early}{html[first:]}'
        digest = base64.b64encode(hashlib.sha256(table.encode()).digest()).decode()
        return html, f"'sha256-{digest}'"

    def send(self, filename):
        """Stands in for Flask's own static file view"""
        f = self.get(filename)
        if f is None:
            abort(404)
        zipped = f.small if request.accept_encodings["gzip"] > 0 else None
        resp = Response(zipped or f.body, content_type=f.kind)
        if zipped:
            resp.headers["Content-Encoding"] = "gzip"
        if f.small:
            resp.headers["Vary"] = "Accept-Encoding"
        # Fonts never change, a new one would get a new name
        keep = request.args.get("v") == f.hash or filename.startswith("vendor/fonts/")
        resp.headers["Cache-Control"] = YEAR if keep else "no-cache"
        resp.set_etag(f.hash + ("-gz" if zipped else ""))
        return resp.make_conditional(request)


def shrink(resp):
    """Compresses an API answer if the browser can take it"""
    if (resp.direct_passthrough or resp.is_streamed or "Content-Encoding" in resp.headers or resp.status_code in (204, 304)
            or not compressible(resp.mimetype) or request.accept_encodings["gzip"] <= 0):
        return resp
    body = resp.get_data()
    if len(body) > 1000:
        resp.set_data(gzip.compress(body, 4, mtime=0))
        resp.headers["Content-Encoding"] = "gzip"
        resp.vary.add("Accept-Encoding")
    return resp

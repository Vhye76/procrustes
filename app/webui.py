import hashlib
import json
import logging
import os
import re
import sys
import threading
import time
import urllib.error
import urllib.request
from http.cookies import CookieError, SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse

from . import VERSION
from . import auth as authmod, provider as providermod, report as reportmod, rules, state
from . import tls as tlsmod
from .settings import SettingsError

log = logging.getLogger("webui")

STATIC = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static")

POSTER_TIMEOUT = 20
POSTER_TYPES = {
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".webp": "image/webp",
}
POSTER_CACHE_CONTROL = "public, max-age=604800, immutable"


#----- the key is also the cache file name, so nothing but hex may reach the path join.
POSTER_KEY = re.compile(r"^[0-9a-f]{64}$")


def poster_key(url):
    return hashlib.sha256(url.encode()).hexdigest()


def fetch_poster_bytes(url):
    request = urllib.request.Request(
        url, headers={"User-Agent": providermod.USER_AGENT}
    )
    try:
        with urllib.request.urlopen(request, timeout=POSTER_TIMEOUT) as response:
            if response.getcode() != 200:
                return None
            return response.read()
    except (urllib.error.URLError, OSError) as exc:
        log.info("poster fetch failed for %s: %s", url, exc)
        return None


#----- Request handling
#----- each page serves the login form in its place without a session.
PUBLIC_PAGES = {
    "/": "index.html",
    "/settings": "settings.html",
    "/standards": "settings.html",
    "/report": "report.html",
    "/account": "account.html",
}
HTML = "text/html; charset=utf-8"
#----- the script and stylesheet the signed-in pages share, served to anyone as the login form is.
SHARED_ASSETS = {
    "/static/common.js": ("common.js", "text/javascript; charset=utf-8"),
    "/static/common.css": ("common.css", "text/css; charset=utf-8"),
}
#----- the caller while authentication is off:  every gate passes, no account endpoint applies.
OPERATOR = {"id": None, "username": None}


HANDSHAKE_TIMEOUT = 10
REQUEST_TIMEOUT = 60
MAX_BODY_BYTES = 1024 * 1024
LOG_TAIL_BYTES = 256 * 1024


#----- The listener
class Server(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, address, handler, context):
        self.context = context
        super().__init__(address, handler)

    #----- wrapped without a handshake, so a silent client cannot stall the accept loop.
    def get_request(self):
        connection, address = self.socket.accept()
        wrapped = self.context.wrap_socket(connection, server_side=True, do_handshake_on_connect=False)
        return wrapped, address

    #----- a dropped connection is a debug line, not a traceback on stderr.
    def handle_error(self, request, client_address):
        log.debug("connection from %s dropped: %s", client_address[0], sys.exc_info()[1])


class Handler(BaseHTTPRequestHandler):
    server_version = "procrustes"
    timeout = REQUEST_TIMEOUT

    #----- the handshake runs here, in the request thread, under its own timeout.
    def setup(self):
        self.request.settimeout(HANDSHAKE_TIMEOUT)
        self.request.do_handshake()
        super().setup()

    @property
    def app(self):
        return self.server.app

    def log_message(self, fmt, *args):
        log.debug("%s %s", self.address_string(), fmt % args)

    def _send(self, status, body, content_type="application/json", cache="no-store", headers=None):
        payload = body if isinstance(body, bytes) else body.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Cache-Control", cache)
        for name, value in (headers or ()):
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(payload)

    def _json(self, status, data, headers=None):
        self._send(status, json.dumps(data, default=str, separators=(",", ":")), headers=headers)

    #----- The session gate
    def _cookie_token(self):
        raw = self.headers.get("Cookie")
        if not raw:
            return None
        jar = SimpleCookie()
        try:
            jar.load(raw)
        except CookieError:
            return None
        morsel = jar.get(authmod.COOKIE)
        return morsel.value if morsel else None

    def _user(self):
        auth = self.app.auth
        if not auth.enabled:
            return OPERATOR
        return auth.session_user(self._cookie_token())

    def _address(self):
        return self.client_address[0] if self.client_address else ""

    def _set_cookie(self, token):
        return [("Set-Cookie", "%s=%s; Path=/; Secure; HttpOnly; SameSite=Strict; Max-Age=%d"
                 % (authmod.COOKIE, token, self.app.auth.session_hours() * 3600))]

    def _clear_cookie(self):
        return [("Set-Cookie", "%s=; Path=/; Secure; HttpOnly; SameSite=Strict; Max-Age=0" % authmod.COOKIE)]

    def _login_required(self):
        return self._json(401, {"error": "login required"})

    #----- Routes
    def do_GET(self):
        path = urlparse(self.path).path.rstrip("/") or "/"
        try:
            #----- health, the favicon and the login state are the only reads open without a session.
            if path == "/api/health":
                return self._json(200, {"ok": True, "version": VERSION})
            if path == "/favicon.ico":
                return self._static("procrustes.png", "image/png", cache="max-age=86400")
            if path in SHARED_ASSETS:
                return self._static(*SHARED_ASSETS[path])
            if path == "/api/login":
                return self._json(200, self.app.login_state())
            user = self._user()
            if path in PUBLIC_PAGES:
                if user is None:
                    return self._static("login.html", HTML)
                return self._static(PUBLIC_PAGES[path], HTML)
            if user is None:
                return self._login_required()
            if path == "/api/settings":
                return self._json(200, self.app.settings_view())
            if path == "/api/account":
                return self._json(200, self.app.auth.account_view(user))
            if path == "/api/status":
                return self._json(200, self.app.status(user))
            if path == "/api/titles":
                queue = self.app.orchestrator.queue_view()
                progress = self.app.orchestrator.progress()
                return self._json(
                    200, [self.app.annotate(r, queue, progress) for r in self.app.store.all(light=True)]
                )
            if path == "/api/held":
                return self._json(200, self.app.store.needs_decision())
            if path == "/api/logs":
                return self._send(200, self.app.log_tail(), "text/plain; charset=utf-8")
            if path == "/api/report":
                return self._json(200, self.app.report())
            if path.startswith("/api/poster/"):
                found = self.app.poster(path.rsplit("/", 1)[1])
                if found is None:
                    return self._json(404, {"error": "no poster"})
                data, content_type = found
                return self._send(200, data, content_type, POSTER_CACHE_CONTROL)
            if path.startswith("/api/titles/"):
                title_id = int(path.rsplit("/", 1)[1])
                row = self.app.store.get(title_id)
                if row is None:
                    return self._json(404, {"error": "no such title"})
                row["history"] = self.app.store.history(title_id)
                return self._json(200, self.app.annotate(row))
        except ValueError:
            return self._json(400, {"error": "bad request"})
        except Exception as exc:
            log.exception("GET %s failed", path)
            return self._json(500, {"error": str(exc)})
        return self._json(404, {"error": "not found"})

    def do_POST(self):
        path = urlparse(self.path).path.rstrip("/")
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except (TypeError, ValueError):
            return self._json(400, {"error": "body must be a JSON object"})
        #----- refused unread, since the body is read before the session gate.
        if length < 0 or length > MAX_BODY_BYTES:
            return self._json(413, {"error": "body is larger than %d bytes" % MAX_BODY_BYTES})
        try:
            body = json.loads(self.rfile.read(length) or b"{}")
            if not isinstance(body, dict):
                raise ValueError("not an object")
        except (TypeError, ValueError):
            return self._json(400, {"error": "body must be a JSON object"})

        try:
            return self._post(path, body)
        except authmod.AuthRefused as exc:
            return self._json(exc.status, {"error": str(exc)})
        except Exception as exc:
            log.exception("POST %s failed", path)
            return self._json(500, {"error": str(exc)})

    def _post(self, path, body):
        #----- setup and login are the way in;  everything after the gate needs a session.
        if path.startswith("/api/setup") or path == "/api/login":
            return self._entry(path, body)
        user = self._user()
        if user is None:
            return self._login_required()
        if path == "/api/logout":
            self.app.auth.logout(self._cookie_token())
            return self._json(200, {"ok": True}, headers=self._clear_cookie())
        if path.startswith("/api/account") or path.startswith("/api/users"):
            return self._account(path, body, user)

        m = path.split("/")
        if path == "/api/settings":
            try:
                return self._json(200, self.app.change_settings(body, user))
            except SettingsError as exc:
                return self._json(400, {"errors": exc.errors})
            except ValueError as exc:
                return self._json(400, {"error": str(exc)})
        if path == "/api/audit":
            return self._json(200, self.app.sweep(bool(body.get("rescan"))))
        if path == "/api/queue":
            try:
                ordered = self.app.orchestrator.reorder(body.get("order"))
            except ValueError as exc:
                return self._json(400, {"error": str(exc)})
            return self._json(200, {"ok": True, "order": ordered})
        if len(m) == 5 and m[1] == "api" and m[2] == "audit" and m[4] == "import":
            try:
                finding_id = int(m[3])
            except ValueError:
                return self._json(400, {"error": "bad finding id"})
            if not self.app.settings.tmdb_key_set():
                return self._json(409, {"error": KEY_WAIT})
            try:
                result = self.app.orchestrator.repairs.start(finding_id)
            except ValueError as exc:
                return self._json(400, {"error": str(exc)})
            return self._json(200, result)
        if len(m) == 5 and m[1] == "api" and m[2] == "held" and m[4] == "decision":
            try:
                title_id = int(m[3])
            except ValueError:
                return self._json(400, {"error": "bad title id"})
            if not self.app.settings.tmdb_key_set():
                return self._json(409, {"error": KEY_WAIT})
            action = (body.get("action") or "").lower()
            try:
                result = self.app.decide(title_id, action, body)
            except ValueError as exc:
                return self._json(400, {"error": str(exc)})
            return self._json(200, result)
        return self._json(404, {"error": "not found"})

    #----- First run and login
    def _entry(self, path, body):
        auth = self.app.auth
        address = self._address()
        if path == "/api/setup/totp":
            if not auth.first_run():
                raise authmod.AuthRefused("the first account already exists", 409)
            username = authmod.check_username(body.get("username"))
            return self._json(200, authmod.enrolment(username))
        if path == "/api/setup":
            token = auth.setup(body, address)
            if token is None:
                return self._json(200, {"ok": True, "enabled": False})
            return self._json(200, {"ok": True, "enabled": True}, headers=self._set_cookie(token))
        if path == "/api/login":
            if not auth.enabled:
                return self._json(409, {"error": "authentication is disabled"})
            try:
                token = auth.login(body.get("username"), body.get("password"), body.get("code"), address)
            except authmod.LockedOut as exc:
                return self._json(429, {"error": str(exc), "retry_after": exc.retry_after},
                                  headers=[("Retry-After", str(exc.retry_after))])
            except authmod.AuthError as exc:
                return self._json(401, {"error": str(exc)})
            return self._json(200, {"ok": True}, headers=self._set_cookie(token))
        return self._json(404, {"error": "not found"})

    #----- Account and user management
    def _account(self, path, body, user):
        auth = self.app.auth
        #----- the switch is reachable while authentication is off, since turning it on happens from there.
        if path == "/api/account/auth":
            changed = auth.set_enabled(user, body.get("enabled"), body.get("password"), body.get("code"),
                                       self._address())
            return self._json(200, {"ok": True, "changed": changed, "enabled": auth.enabled})
        if not auth.enabled or user.get("id") is None:
            return self._json(409, {"error": "authentication is disabled"})
        if path == "/api/account/password":
            auth.change_password(user, body.get("current"), body.get("new"), body.get("code"))
            return self._json(200, {"ok": True, "action": "password changed, other sessions signed out"})
        if path == "/api/account/totp/enrol":
            return self._json(200, auth.enrol_totp(user))
        if path == "/api/account/totp/confirm":
            auth.confirm_totp(user, body.get("code"))
            return self._json(200, {"ok": True, "action": "authenticator confirmed"})
        if path == "/api/account/totp/disable":
            auth.disable_totp(user, body.get("password"), body.get("code"))
            return self._json(200, {"ok": True, "action": "authenticator removed"})
        if path == "/api/account/mode":
            changed = auth.set_mode(user, body.get("mode"), body.get("password"), body.get("code"))
            return self._json(200, {"ok": True, "changed": changed})
        if path == "/api/users":
            auth.add_user(user, body.get("username"), body.get("password"))
            return self._json(200, {"ok": True, "action": "user added"})
        m = path.split("/")
        if len(m) == 5 and m[1] == "api" and m[2] == "users" and m[4] == "delete":
            auth.remove_user(user, m[3])
            return self._json(200, {"ok": True, "action": "user removed"})
        return self._json(404, {"error": "not found"})

    def _static(self, name, content_type, cache="no-store"):
        target = os.path.join(STATIC, name)
        if not os.path.isfile(target):
            return self._json(404, {"error": "missing static asset"})
        with open(target, "rb") as fh:
            return self._send(200, fh.read(), content_type, cache=cache)


KEY_WAIT = "the pipeline waits for a TMDb API key"

ID_SHAPES = {
    "match": re.compile(r"^\d+$"),
    "tvdb": re.compile(r"^\d+$"),
    "tmdb": re.compile(r"^\d+$"),
    "imdb": re.compile(r"^tt\d+$"),
    "year": re.compile(r"^(19|20)\d{2}$"),
}
ID_FIELDS = {"movie": ("match", "tmdb", "imdb", "year"), "tv": ("match", "tvdb", "tmdb", "year")}


def _chosen_identity(kind, body):
    if kind not in ID_FIELDS:
        raise ValueError("the title has no kind yet, retry it first")
    chosen = {}
    for field in ID_FIELDS[kind]:
        value = str(body.get(field) or "").strip()
        if not value:
            continue
        if not ID_SHAPES[field].match(value):
            raise ValueError("%s %r is not a valid %s id" % (field, value, field))
        chosen[field] = value
    name = str(body.get("name") or "").strip()
    if name:
        chosen["name"] = name
    if chosen.get("match"):
        return chosen
    #----- With no entity the operator supplies the whole identity.
    missing = [] if name else ["title" if kind == "movie" else "show"]
    if not chosen.get("year"):
        missing.append("year")
    if kind == "tv":
        for field in ("season", "episode"):
            value = str(body.get(field) if body.get(field) is not None else "").strip()
            if not value:
                missing.append(field)
            elif not value.isdigit():
                raise ValueError("%s %r is not a whole number" % (field, value))
            else:
                chosen[field] = int(value)
        episode_title = str(body.get("episode_title") or "").strip()
        if episode_title:
            chosen["episode_title"] = episode_title
        else:
            missing.append("episode title")
    if missing:
        raise ValueError("a manual identity needs %s" % ", ".join(missing))
    return chosen


#----- The server

class WebUI:
    def __init__(self, cfg, orchestrator, store, settings, auth, tls_pair, log_path=None):
        self.cfg = cfg
        self.orchestrator = orchestrator
        self.store = store
        self.settings = settings
        self.auth = auth
        self.tls_pair = tls_pair
        self.log_path = log_path
        self.httpd = None
        self.thread = None

    def status(self, user=None):
        out = self.orchestrator.status()
        out["auth"] = {
            "enabled": self.auth.enabled,
            "user": (user or {}).get("username"),
        }
        return out

    def login_state(self):
        return {"enabled": self.auth.enabled, "setup": self.auth.first_run()}

    #----- Application settings
    def settings_view(self):
        view = self.settings.describe()
        view["pools"] = self.orchestrator.pools.snapshot()
        view["rules"] = reportmod.describe_rules(self.settings)
        view["columns"] = {c.key: c.as_dict() for c in rules.COLUMNS}
        threads, source = self.settings.threads()
        view["threads"] = {"total": threads, "source": source}
        return view

    def change_settings(self, body, user=None):
        body = body or {}
        #----- The synthetic row while authentication is off carries no username.
        actor = (user or {}).get("username") or "operator"
        changed = []
        #----- resets run first, so a set in the same batch on the same key wins.
        if body.get("reset"):
            if not isinstance(body["reset"], list):
                raise ValueError("reset must be a list of keys")
            changed += self.settings.reset(body["reset"])
        if body.get("set"):
            if not isinstance(body["set"], dict):
                raise ValueError("set must be an object of key to value")
            changed += self.settings.update(body["set"])
        if not body.get("reset") and not body.get("set"):
            raise ValueError("nothing to change, pass set or reset")
        for key, old, new in changed:
            log.info("setting %s changed %s -> %s by %s", key,
                     self.settings.display(key, old), self.settings.display(key, new), actor)
        self.orchestrator.apply_settings(changed)
        view = self.settings_view()
        view["changed"] = [k for k, _o, _n in changed]
        return view

    #----- Library audit
    def report(self):
        return reportmod.build(self.store, self.settings, self.orchestrator)

    def sweep(self, rescan=False):
        if rescan:
            self.orchestrator.auditor.rescan()
            return {"ok": True, "action": "findings wiped, full rescan requested"}
        self.orchestrator.auditor.sweep_now()
        return {"ok": True, "action": "sweep requested"}

    def log_tail(self, lines=400):
        if not self.log_path or not os.path.isfile(self.log_path):
            return "no log file configured"
        with open(self.log_path, "rb") as fh:
            size = fh.seek(0, os.SEEK_END)
            start = max(0, size - LOG_TAIL_BYTES)
            fh.seek(start)
            text = fh.read().decode("utf-8", "replace")
        found = text.splitlines(keepends=True)
        #----- a seek into the file lands inside a line, and that partial line is dropped.
        if start and found:
            found = found[1:]
        return "".join(found[-lines:])

    #----- Operator decisions
    def annotate(self, row, queue=None, progress=None):
        if not row:
            return row
        if queue is None:
            queue = self.orchestrator.queue_view()
        if progress is None:
            progress = self.orchestrator.progress()
        place = queue.get(row["id"]) or {}
        row["queue_position"] = place.get("position")
        row["locked"] = bool(place.get("locked"))
        row["slot"] = place.get("slot")
        row["processing_position"] = place.get("processing")
        row["display_stage"] = state.display_name(row.get("stage"))
        decision = row.get("decision") or {}
        if row.get("stage") == state.ROUTED and decision.get("action") == "passthrough":
            row["display_stage"] = "waiting for passthrough"
        live = progress.get(row["id"]) or {}
        if live.get("phase"):
            row["display_stage"] = live["phase"]
            row["phase"] = live["phase"]
            row["copied_bytes"] = live.get("copied_bytes")
            row["total_bytes"] = live.get("total_bytes")
        elif row.get("stage") == state.HELD and (row.get("retry_after") or 0) > time.time():
            wait = int(row["retry_after"] - time.time())
            #----- minutes, rounded up.
            row["display_stage"] = "retrying in %d min" % -(-wait // 60)
        by_device = decision.get("encoder_by_device") or {}
        if not decision.get("device") and len(by_device) > 1:
            row["encoder_label"] = " or ".join(
                "%s on %s" % (by_device[d], d) for d in decision.get("devices") or by_device
            )
        else:
            row["encoder_label"] = row.get("encoder")
        row["complete"] = state.is_complete(row.get("stage"))
        row["poster"] = poster_key(row["poster_url"]) if row.get("poster_url") else None
        row["identification_held"] = state.identification_held(row)
        row["forceable"] = row.get("stage") == state.HELD and not row["identification_held"]
        present = state.files_present(row)
        row["output_present"] = present["output"]
        row["source_present"] = present["source"]
        row["quarantine_present"] = present["quarantine"]
        row["files_gone"] = not any(present.values())
        return row

    def poster(self, key):
        if not POSTER_KEY.match(key or ""):
            return None
        directory = os.path.join(self.cfg.media_config, "cache", "posters")
        for extension, content_type in POSTER_TYPES.items():
            path = os.path.join(directory, key + extension)
            if os.path.isfile(path):
                try:
                    with open(path, "rb") as fh:
                        return fh.read(), content_type
                except OSError:
                    break
        url = next((u for u in self.store.poster_urls() if poster_key(u) == key), None)
        if not url:
            return None
        extension = os.path.splitext(urlparse(url).path)[1].lower()
        if extension not in POSTER_TYPES:
            extension = ".jpg"
        path = os.path.join(directory, key + extension)
        data = fetch_poster_bytes(url)
        if not data:
            return None
        try:
            os.makedirs(directory, exist_ok=True)
            with open(path, "wb") as fh:
                fh.write(data)
            log.debug("cached poster %s at %s", key, path)
        except OSError as exc:
            log.debug("could not cache poster %s: %s", key, exc)
        return data, POSTER_TYPES[extension]

    def decide(self, title_id, action, body=None):
        row = self.store.get(title_id)
        if row is None:
            raise ValueError("no such title")
        body = body or {}

        if action == "forget":
            self.annotate(row)
            if not row["files_gone"]:
                raise ValueError(
                    "title still has files on disk, remove them before forgetting it"
                )
            self.orchestrator.forget(title_id)
            log.info("operator forgot title %s, its files are already gone", title_id)
            return {"ok": True, "action": "forgotten"}

        if row["stage"] not in (state.HELD, state.FAILED):
            raise ValueError(
                "title is not awaiting a decision, it is at %s" % row["stage"]
            )

        if action in ("keep", "retry", "override") and state.identification_held(row):
            raise ValueError(
                "the title is held at identification; confirm an identity or discard it"
            )
        if action in ("keep", "retry"):
            self.orchestrator.refresh_lookup(title_id)
            self.orchestrator.release_from_hold(title_id)
            self.store.advance(
                title_id, state.DETECTED, "operator asked for a retry", attempts=0, retry_after=None,
            )
            self.store.place(title_id)
            return {"ok": True, "action": "requeued"}
        if action == "override":
            if row["stage"] != state.HELD:
                raise ValueError(
                    "force cannot apply to a failed title: no output was produced, "
                    "so there is nothing to carry forward; retry instead"
                )
            self.store.update(title_id, overridden=1)
            self.orchestrator.release_from_hold(title_id)
            self.store.advance(
                title_id, state.DETECTED, "operator overrode the gates", attempts=0, retry_after=None,
            )
            self.store.place(title_id)
            return {"ok": True, "action": "overridden and requeued"}
        if action == "discard":
            outcome = self.orchestrator.discard(title_id, row["source_path"])
            log.info("operator discarded title %s: %s", title_id, outcome)
            return {"ok": True, "action": outcome}
        if action == "identify":
            if row["stage"] != state.HELD:
                raise ValueError("identify applies to a held title only")
            chosen = _chosen_identity(row.get("kind"), body)
            summary = " ".join("%s=%s" % (k, v) for k, v in chosen.items() if v not in (None, ""))
            self.store.update(title_id, pinned=chosen)
            self.orchestrator.release_from_hold(title_id)
            self.store.advance(
                title_id, state.DETECTED,
                "operator identified the title as %s and asked for a retry" % summary,
                attempts=0, retry_after=None,
            )
            self.store.place(title_id)
            log.info("operator identified title %s as %s and asked for a retry", title_id, summary)
            return {"ok": True, "action": "identified and requeued", "titles": [title_id]}
        raise ValueError("action must be one of keep, retry, override, discard, forget, identify")

    def start(self):
        context = tlsmod.load(*self.tls_pair)
        self.httpd = Server(("0.0.0.0", self.cfg.web_port), Handler, context)
        self.httpd.app = self
        self.thread = threading.Thread(
            target=self.httpd.serve_forever, name="webui", daemon=True
        )
        self.thread.start()
        log.info("web UI listening on https://0.0.0.0:%d", self.cfg.web_port)

    def stop(self):
        if self.httpd:
            self.httpd.shutdown()
            self.httpd.server_close()
            self.httpd = None

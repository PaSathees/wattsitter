"""Phase 6 security checks (SECURITY.md, "Findings"): headers, form tokens, escaping,
redirects, the daily write limit across two programs, and the containers' limits.

Some of these passed the first time they ran: they guard what was already safe, so a later
change cannot quietly undo it. SECURITY.md marks which.
"""

import re
import sqlite3
import threading
import time
from dataclasses import replace
from datetime import date
from pathlib import Path

import pytest
from fastapi.dependencies.models import Dependant
from fastapi.routing import APIRoute

from tests.test_actuator import NOW as A_NOW
from tests.test_actuator import home  # noqa: F401 (the fixture)
from tests.test_app import KEY
from tests.test_login import PASSWORD, locked, sign_in  # noqa: F401 (the fixture)
from wattsitter import actuator, hear, notify, store
from wattsitter import app as web
from wattsitter.config import Device
from wattsitter.web import deps, login

ROOT = Path(__file__).parent.parent
TEMPLATES = ROOT / "src" / "wattsitter" / "web" / "templates"
COMPOSE = (ROOT / "compose.yaml").read_text()
ROUTES = [r for r in web.app.routes if isinstance(r, APIRoute)]
# the phone's buttons: a token in the path
PHONE = {"/answer/{question_id}/{choice}/{tok}", "/anyway/{question_id}/{choice}/{tok}",
         "/undo/{write_id}/{tok}", "/ping/{tok}", "/night/{night}/{does}/{tok}"}  # fmt: skip


def params(route: APIRoute) -> dict[str, str]:
    """Every parameter a route takes, its dependencies' too, by name, and where it comes from."""
    found: dict[str, str] = {}

    def walk(d: Dependant) -> None:
        found.update({p.name: "path" for p in d.path_params})
        found.update({p.name: "query" for p in d.query_params})
        found.update({p.name: "body" for p in d.body_params})
        for sub in d.dependencies:
            walk(sub)

    walk(route.dependant)
    return found


# --- headers on every answer


@pytest.mark.parametrize("path", ["/health", "/login", "/", "/static/app.css", "/nothing-here"])
def test_every_answer_carries_the_security_headers(client, path):
    c, _, _ = client
    r = c.get(path)
    assert r.headers["x-frame-options"] == "DENY"  # no page inside another site's frame
    assert r.headers["x-content-type-options"] == "nosniff"
    assert r.headers["referrer-policy"] == "no-referrer"  # tokens in links stay here
    policy = r.headers["content-security-policy"]
    for part in ("default-src 'self'", "script-src 'self'", "frame-ancestors 'none'",
                 "object-src 'none'", "base-uri 'none'", "form-action 'self'"):  # fmt: skip
        assert part in policy
    assert "unsafe-eval" not in policy and "script-src 'self' 'unsafe-inline'" not in policy


def test_even_a_refused_host_gets_the_headers(client):
    c, _, _ = client
    r = c.get("/insights", headers={"host": "evil.example"})
    assert r.status_code == 400 and r.headers["x-frame-options"] == "DENY"


def test_no_page_needs_htmx_to_run_text_as_code():
    """The policy allows no eval, so htmx must not need it: no hx-on, no trigger filters."""
    for page in TEMPLATES.glob("*.html"):
        text = page.read_text()
        assert "hx-on" not in text, page.name
        assert not re.search(r'hx-trigger="[^"]*\[', text), page.name
        assert "js:" not in text and "javascript:" not in text, page.name
    assert '"allowEval": false' in (TEMPLATES / "base.html").read_text()


# --- CSRF: another site cannot make your browser send a form


def test_every_post_but_sign_in_needs_a_signed_token():
    """A guard: each form carries a token only this hub can make; the phone's buttons carry
    theirs in the address."""
    for route in ROUTES:
        if "POST" not in (route.methods or set()) or route.path == "/login":
            continue
        took = params(route)
        if route.path in PHONE:
            assert took.get("tok") == "path", route.path
        else:
            assert took.get("tok") == "body" or took.get("sig") == "body", route.path


def _fill(route: APIRoute) -> tuple[str, dict[str, str]]:
    """The route's address with a made-up value for each part, and a form with a wrong token."""
    path = route.path
    for p in route.dependant.path_params:
        kind = p.field_info.annotation
        value = "2026-11-02" if kind is date else "1" if kind is int else "Plug-1"
        path = path.replace("{" + p.name + "}", value)
    form = {name: "1" for name, where in params(route).items() if where == "body"}
    return path, {**form, "tok": "wrong", "sig": "wrong"}


def test_a_wrong_token_changes_nothing(locked):  # noqa: F811
    """A guard: signed in, every POST with a wrong token is refused, and no history row or
    setting is written."""
    c, db, _ = locked
    sign_in(c)
    before = [db.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
              for t in ("audit", "settings", "groups")]  # fmt: skip
    for route in ROUTES:
        if "POST" not in (route.methods or set()) or route.path == "/login":
            continue
        path, form = _fill(route)
        if route.path in PHONE:
            path = path.rsplit("/", 1)[0] + "/wrong"
        r = c.post(path, data=form, follow_redirects=False)
        assert r.status_code == 403, (route.path, r.status_code)
    after = [db.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
             for t in ("audit", "settings", "groups")]  # fmt: skip
    assert after == before


def test_a_token_for_one_purpose_opens_no_other(client):
    """A guard: every token names its purpose, so an undo token is no answer."""
    c, _, _ = client
    assert c.post(f"/answer/1/1/{notify.token(KEY, 'undo', 1)}").status_code == 403
    assert c.post(f"/undo/1/{notify.token(KEY, 1, 1)}").status_code == 403
    assert c.post(f"/ping/{notify.token(KEY, 'logout')}").status_code == 403


# --- XSS: text from a plug, the owner or the model shows as text, never runs


def test_templates_escape_and_raw_html_comes_only_from_code():
    """A guard: autoescape is on; the one |safe is a fixed separator; Markup only in icons.py,
    promptview.py (F10) and fmt.py (rich), which escape every piece of text they wrap."""
    assert deps.pages.env.autoescape("page.html") is True  # pyright: ignore[reportCallIssue]
    safes = [m for p in TEMPLATES.glob("*.html") for m in re.findall(r"[^\s{(]*\s*\|\s*safe",
                                                                     p.read_text())]  # fmt: skip
    assert safes == ['"<br>"|safe']
    code = ROOT / "src" / "wattsitter"
    raw = sorted(p.name for p in code.rglob("*.py") if "Markup(" in p.read_text())
    assert raw == ["fmt.py", "icons.py", "promptview.py"]


def test_a_plug_timer_joined_with_line_breaks_stays_text():
    """A guard: the plug's own timer text (anyone on the home network can set it)."""
    shown = deps.pages.env.from_string('{{ t | join("<br>"|safe) }}').render(
        t=["<script>x()</script>", "08:00"]
    )
    assert shown == "&lt;script&gt;x()&lt;/script&gt;<br>08:00"


def test_a_device_name_with_a_script_shows_as_text(client):
    """A guard: device names come from config.toml and the setup chat (the model)."""
    c, _, _ = client
    cfg = web.app.dependency_overrides[web.settings]()
    bad = "<script>alert(1)</script>"
    web.app.dependency_overrides[web.settings] = lambda: replace(
        cfg, devices={**cfg.devices, "Plug-1": Device(bad)}
    )
    page = c.get("/timeline").text
    assert bad not in page and "&lt;script&gt;alert(1)&lt;/script&gt;" in page


# --- redirects and addresses


@pytest.mark.parametrize("bad", ["//evil.example", "/\\evil.example", "/\t/evil.example",
                                 "/\n/evil.example", "https://evil.example", "evil.example",
                                 "/\r\n/evil.example"])  # fmt: skip
def test_sign_in_never_sends_you_off_the_hub(locked, bad):  # noqa: F811
    """A guard: browsers drop tabs and new lines in an address, so "/\\t/x" would be "//x"."""
    c, _, _ = locked
    where = re.sub(r"[\t\n\r]", "", sign_in(c, next=bad).headers["location"])
    assert where.startswith("/") and not where.startswith(("//", "/\\"))


def test_no_route_takes_an_address_to_call():
    """A guard against SSRF: the hub calls only addresses from config.toml and .env."""
    for route in ROUTES:
        assert not set(params(route)) & {"ip", "url", "host", "address", "addr", "hub", "to"}


# --- the daily write limit, with two taps at once


class SlowPlug:
    """A plug that takes a moment to switch, so two taps overlap."""

    def __init__(self) -> None:
        self.sent: list[bool] = []
        self.on = True

    def switch(self, on: bool) -> None:
        self.sent.append(on)
        time.sleep(0.3)
        self.on = on

    def power(self) -> bool:
        return self.on


def test_two_taps_at_once_cannot_pass_the_daily_limit(home):  # noqa: F811
    app, cfg, _ = home
    for _ in range(actuator.WRITES_A_DAY - 1):
        store.add_audit(app, site_id=1, at=A_NOW, actor="code", action="write",
                        ref="plug:Plug-6", detail={})  # fmt: skip
    path = app.execute("PRAGMA database_list").fetchone()[2]
    slow, said = SlowPlug(), []

    def tap() -> None:  # each program has its own connection
        db = store.open_app(path)
        try:
            said.append(actuator.switch(db, cfg, site_id=1, plug="Plug-6", on=False,
                                        why="question:1", now=A_NOW,
                                        connect=lambda _ip: slow))  # fmt: skip  # pyright: ignore[reportArgumentType]
        finally:
            db.close()

    taps = [threading.Thread(target=tap) for _ in range(2)]
    for t in taps:
        t.start()
    for t in taps:
        t.join()
    assert slow.sent == [False]
    assert sorted(said) == ["Done: Desk 2 is off.",
                            "Not sent: Desk 2 was changed 4 times today already."]  # fmt: skip


def test_an_app_db_with_no_file_locks_within_the_process():
    db = sqlite3.connect(":memory:")
    with actuator.one_at_a_time(db):
        assert actuator.IN_MEMORY.locked()
    assert not actuator.IN_MEMORY.locked()


# --- the password


def test_settings_warns_about_a_short_password(locked):  # noqa: F811
    c, _, _ = locked
    web.app.dependency_overrides[login.login] = lambda: login.Login("short1", frozenset())
    sign_in(c, password="short1")
    assert "under 12 characters" in c.get("/settings").text


def test_no_warning_for_a_long_password(locked):  # noqa: F811
    c, _, _ = locked
    assert len(PASSWORD) >= login.LONG_ENOUGH
    sign_in(c)
    assert "under 12 characters" not in c.get("/settings").text


# --- the containers


def _service(name: str) -> str:
    """One service's lines in compose.yaml (or the shared x-wattsitter block)."""
    found = re.search(rf"^  {name}:.*?(?=^  \w|^\S|\Z)", COMPOSE, re.M | re.S)
    assert found, name
    return found.group(0)


def test_ntfy_sees_only_its_own_folder():
    ntfy = _service("ntfy")
    assert "${WATTSITTER_DATA_DIR:-./data}/ntfy" in ntfy
    assert "${WATTSITTER_DATA_DIR:-./data}:/data" not in ntfy


@pytest.mark.parametrize("block", ["x-wattsitter", "ntfy"])
def test_containers_get_no_extra_linux_powers(block):
    text = COMPOSE.split("\n\n", 1)[1] if block == "x-wattsitter" else _service("ntfy")
    if block == "x-wattsitter":
        text = text.split("services:")[0]
    assert "cap_drop: [ALL]" in text and "no-new-privileges:true" in text


def test_ntfy_is_on_its_own_network():
    """S17: on the hub's network, ntfy could send the Tailscale header from 127.0.0.1."""
    ntfy = _service("ntfy")
    assert "network_mode" not in ntfy and 'ports: ["8090:8090"]' in ntfy


@pytest.mark.parametrize("block", ["x-wattsitter", "ntfy"])
def test_containers_are_read_only_with_limits(block):
    text = COMPOSE.split("services:")[0] if block == "x-wattsitter" else _service("ntfy")
    assert "read_only: true" in text and "mem_limit:" in text and "pids_limit:" in text


def test_the_web_app_keeps_no_access_log():
    """S13: the phone's button links carry tokens; an access log would keep them."""
    assert '"--no-access-log"' in _service("web")


def test_every_image_is_pinned_by_digest():
    images = re.findall(r"(?:FROM|--from=|image:)\s*(\S+)", (ROOT / "Dockerfile").read_text())
    images += re.findall(r"image: (\S+)", _service("ntfy"))
    assert len(images) == 3 and all("@sha256:" in i for i in images)


def test_ntfy_has_the_code_injection_fix():
    """CVE-2026-39087 (critical, ntfy before 2.22.0); the scan found it in v2.11.0."""
    found = re.search(r"binwiederhier/ntfy:v(\d+)\.(\d+)\.(\d+)", _service("ntfy"))
    assert found and tuple(map(int, found.groups())) >= (2, 22, 0)


def test_the_image_has_no_pip():
    """The app installs with uv and never runs pip; the base image's pip had 6 known holes."""
    assert "pip uninstall -y pip" in (ROOT / "Dockerfile").read_text()


# --- the hub's voice (ADR-015)

VOICE_IMAGE = (ROOT / "voice" / "Dockerfile").read_text()
VOICE_LOCK = (ROOT / "voice" / "requirements.txt").read_text()


def test_the_voice_is_on_its_own_network_and_only_the_hub_can_reach_it():
    """Like ntfy (S17): never on the host network, and its port only on 127.0.0.1, so
    neither the home network nor the phone can use it."""
    v = _service("voice")
    assert "network_mode" not in v and 'ports: ["127.0.0.1:8095:5000"]' in v


def test_the_voice_has_no_extra_powers_and_limits():
    v = _service("voice")
    assert "cap_drop: [ALL]" in v and "no-new-privileges:true" in v and "read_only: true" in v
    assert "mem_limit:" in v and "pids_limit:" in v and "env_file" not in v  # no API key


def test_the_voice_image_is_pinned_to_the_byte():
    """The same Piper, the same packages under it and the same voice file every build:
    a digest, a version and checksums for each."""
    assert re.search(r"^FROM python:\S+@sha256:[0-9a-f]{64}$", VOICE_IMAGE, re.M)
    assert "--require-hashes -r /tmp/requirements.txt" in VOICE_IMAGE
    packages = re.findall(r"^(\S+)==\S+ \\$", VOICE_LOCK, re.M)
    assert "piper-tts" in packages and "onnxruntime" in packages
    assert len(packages) == len(re.findall(r"^\S", VOICE_LOCK.split("\n", 2)[2], re.M))
    files = re.findall(r"ADD --checksum=sha256:[0-9a-f]{64} --chmod=644 (\S+)", VOICE_IMAGE)
    assert len(files) == 2 and all("/resolve/5e5cbfd83ff2692b1220d72e3effc4a4a62c6dd7/" in f
                                   for f in files)  # fmt: skip
    assert "pip uninstall -y pip" in VOICE_IMAGE


def test_the_voice_can_open_its_own_folder():
    """ADD makes a missing folder that only root can open, and the voice runs as you: it
    restarted for ever with "Permission denied" (CI, 2026-12-12)."""
    made = VOICE_IMAGE.index("RUN mkdir -m 755 /voices")
    assert made < VOICE_IMAGE.index("\nADD ") and VOICE_IMAGE.count("--chmod=644") == 2


def test_the_web_app_finds_the_voice_and_it_can_be_turned_off():
    """On by default, on the hub's own 127.0.0.1; WATTSITTER_VOICE= (empty) in .env turns
    it off, and the phone's own voice reads instead."""
    assert 'WATTSITTER_VOICE: "${WATTSITTER_VOICE-http://127.0.0.1:8095}"' in _service("web")


# --- the hub's ears (ADR-016)

EARS_IMAGE = (ROOT / "ears" / "Dockerfile").read_text()
EARS_LOCK = (ROOT / "ears" / "requirements.txt").read_text()


def test_only_the_hub_can_reach_the_ears_and_they_have_limits():
    """Like the voice: their own network, the port only on 127.0.0.1, no folder of the
    hub's, no API key, and nothing they can change. A recording is a file from outside, so
    whatever a bad one breaks stays in this container."""
    e = _service("ears")
    assert "network_mode" not in e and 'ports: ["127.0.0.1:8096:5000"]' in e
    assert "cap_drop: [ALL]" in e and "no-new-privileges:true" in e and "read_only: true" in e
    assert "mem_limit:" in e and "pids_limit:" in e and "cpu_shares:" in e
    assert "env_file" not in e and "volumes" not in e


def test_the_ears_image_is_pinned_to_the_byte_and_works_offline():
    assert re.search(r"^FROM python:\S+@sha256:[0-9a-f]{64}$", EARS_IMAGE, re.M)
    assert "--require-hashes -r /tmp/requirements.txt" in EARS_IMAGE
    packages = re.findall(r"^(\S+)==\S+ \\$", EARS_LOCK, re.M)
    assert "faster-whisper" in packages and "ctranslate2" in packages
    files = re.findall(r"ADD --checksum=sha256:[0-9a-f]{64} --chmod=644 (\S+)", EARS_IMAGE)
    assert len(files) == 4 and all("/resolve/3d3d5dee26484f91867d81cb899cfcf72b96be6c/" in f
                                   for f in files)  # fmt: skip
    assert "pip uninstall -y pip" in EARS_IMAGE and "HF_HUB_OFFLINE=1" in EARS_IMAGE


@pytest.mark.parametrize("image", [VOICE_IMAGE, EARS_IMAGE], ids=["voice", "ears"])
def test_the_voice_and_the_ears_report_nothing_to_microsoft(image):
    """ONNX Runtime, inside both, sends usage reports to Microsoft unless told not to. The
    voice did from 2026-12-12 to 12-24. CI's start-up test checks the connections."""
    assert re.search(r"^ENV .*\bORT_DISABLE_TELEMETRY=1\b", image, re.M)


def test_the_ears_can_open_their_model_folder():
    """As for the voice: made by ADD, only root could open it."""
    made = EARS_IMAGE.index("RUN mkdir -m 755 /model")
    assert made < EARS_IMAGE.index("\nADD ")


def test_the_web_app_finds_the_ears_and_they_can_be_turned_off():
    assert 'WATTSITTER_EARS: "${WATTSITTER_EARS-http://127.0.0.1:8096}"' in _service("web")


def test_the_app_and_the_ears_agree_on_the_longest_clip():
    in_ears = re.search(r"^CLIP_MAX = ([\d_]+)", (ROOT / "ears" / "server.py").read_text(), re.M)
    assert in_ears and int(in_ears.group(1)) == hear.CLIP_MAX


def test_no_weekly_update_brings_the_av_that_breaks_the_ears():
    """av 17 and up break faster-whisper 1.2.1. Dependabot changed the limit itself, to
    "av<20", and the ears failed CI. Both places say it, or the update comes back."""
    asked = (ROOT / "ears" / "requirements.in").read_text()
    weekly = (ROOT / ".github" / "dependabot.yml").read_text()
    pinned = re.search(r"^av==(\d+)\.", EARS_LOCK, re.M)
    assert pinned and int(pinned.group(1)) < 17
    assert re.search(r"^av<17\b", asked, re.M)
    assert re.search(r'dependency-name: av\n\s+versions: \[">=17"\]', weekly)

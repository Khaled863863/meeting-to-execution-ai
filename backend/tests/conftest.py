import os
import shutil
import tempfile
from pathlib import Path

_TMP = Path(tempfile.mkdtemp(prefix="m2e-tests-"))
os.environ.update({
    "ENVIRONMENT": "test",
    "DATABASE_URL": f"sqlite:///{_TMP / 'template.db'}",
    "STORAGE_DIR": str(_TMP / "storage"),
    "LLM_PROVIDER": "rule_based",
    "EMBEDDING_PROVIDER": "hashing",
    "TRANSCRIPTION_PROVIDER": "disabled",
    "SCHEDULER_ENABLED": "false",
})

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app import db as dbmod  # noqa: E402
from app.security.ratelimit import limiter  # noqa: E402

PASSWORD = "demo1234"


@pytest.fixture(scope="session")
def template_db():
    from app.seed import run
    run(reset=True)
    dbmod.engine.dispose()
    return _TMP / "template.db"


@pytest.fixture()
def fresh_db(template_db, tmp_path):
    target = tmp_path / "test.db"
    shutil.copy(template_db, target)
    dbmod.reconfigure(f"sqlite:///{target}")
    limiter.reset()
    yield target
    from app.observability.writer import flush
    flush()
    dbmod.engine.dispose()


@pytest.fixture()
def app_client(fresh_db):
    from app.main import app
    return app


class Client:
    """TestClient wrapper that logs in and sends the CSRF header like the real frontend."""

    def __init__(self, app, email: str | None = None):
        self.c = TestClient(app)
        self.csrf = ""
        if email:
            self.login(email)

    def login(self, email, password=PASSWORD, org_slug=None):
        r = self.c.post("/api/auth/login", json={"email": email, "password": password, "org_slug": org_slug})
        assert r.status_code == 200, r.text
        self.csrf = r.json()["csrf_token"]
        return r

    def _h(self, kw):
        h = kw.pop("headers", {}) or {}
        h.setdefault("x-csrf-token", self.csrf)
        return h

    def get(self, url, **kw):
        return self.c.get(url, **kw)

    def post(self, url, **kw):
        return self.c.post(url, headers=self._h(kw), **kw)

    def patch(self, url, **kw):
        return self.c.patch(url, headers=self._h(kw), **kw)

    def put(self, url, **kw):
        return self.c.put(url, headers=self._h(kw), **kw)

    def delete(self, url, **kw):
        return self.c.delete(url, headers=self._h(kw), **kw)


@pytest.fixture()
def client_for(app_client):
    def make(email=None):
        return Client(app_client, email)
    return make


DEMO_TRANSCRIPT = (Path(__file__).resolve().parent.parent / "app" / "demo" / "cx_steering_transcript.txt").read_text()
SECURITY_DOC = (Path(__file__).resolve().parent.parent / "app" / "demo" / "security_demo_vendor_proposal.txt").read_text()


def create_processed_meeting(organizer: Client, title="Customer Experience Steering", transcript=DEMO_TRANSCRIPT,
                             department_id=None):
    import datetime
    r = organizer.post("/api/meetings", json={"title": title, "meeting_date": datetime.date.today().isoformat(),
                                              "department_id": department_id})
    assert r.status_code == 201, r.text
    mid = r.json()["id"]
    r = organizer.post(f"/api/meetings/{mid}/transcript", json={"text": transcript})
    assert r.status_code == 200, r.text
    r = organizer.post(f"/api/meetings/{mid}/process?sync=true")
    assert r.status_code == 200, r.text
    return mid

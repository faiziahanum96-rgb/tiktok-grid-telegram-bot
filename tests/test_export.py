import asyncio

import app.bot.handlers as handlers
from app.state import UserSession, _sessions


class FakeTelegram:
    def __init__(self):
        self.sent = []
        self.edited = []

    async def send_message(self, chat_id, text, keyboard=None):
        self.sent.append({"chat_id": chat_id, "text": text})
        return {"message_id": 1}

    async def edit_message(self, chat_id, message_id, text, keyboard=None):
        self.edited.append({"chat_id": chat_id, "message_id": message_id, "text": text})
        return {}


class FakeDB:
    def __init__(self, token=None):
        self.token = token
        self.jobs = []

    def get_token(self, user_id):
        return self.token

    def save_token(self, user_id, token):
        self.token = token

    def upsert_job(self, job_id, user_id, status, link_a=None, link_b=None,
                   result_path=None, duration=None, work_dir=None):
        self.jobs.append({"job_id": job_id, "status": status})


def _session_with_result(monkeypatch, tmp_path, token):
    result = tmp_path / "grid.mp4"
    result.write_bytes(b"fake-grid")
    fake_tg = FakeTelegram()
    fake_db = FakeDB(token)
    monkeypatch.setattr(handlers, "tg", fake_tg)
    monkeypatch.setattr(handlers, "db", fake_db)
    user_id = "export-test-user"
    s = UserSession(result_path=str(result), grid_ready=True, duration=5.0,
                    job_id="job-export-test")
    _sessions[user_id] = s
    return s, fake_tg, fake_db, result


def test_start_export_without_token_sends_connect_link(monkeypatch, tmp_path):
    _s, fake_tg, _db, _result = _session_with_result(monkeypatch, tmp_path, None)
    monkeypatch.setattr(handlers, "connect_url",
                        lambda user_id: "https://tiktok.example/connect")
    asyncio.run(handlers.start_export("export-test-user", 123))
    assert fake_tg.sent
    assert "https://tiktok.example/connect" in fake_tg.sent[-1]["text"]


def test_run_export_job_publishes_and_cleans_up(monkeypatch, tmp_path):
    s, fake_tg, fake_db, result = _session_with_result(
        monkeypatch, tmp_path,
        {"access_token": "tok", "refresh_token": "ref", "expires_at": 9999999999},
    )

    async def fake_direct_post(access, path, caption, privacy_level):
        assert privacy_level == "SELF_ONLY"
        return {"publish_id": "pub-1"}

    async def fake_wait_publish(access, publish_id, timeout_sec=90):
        return {"data": {"status": "PUBLISH_COMPLETE"}}

    monkeypatch.setattr(handlers, "direct_post_file", fake_direct_post)
    monkeypatch.setattr(handlers, "wait_publish", fake_wait_publish)
    asyncio.run(handlers._run_export_job(
        "export-test-user", 123, s.job_id, str(result), "SELF_ONLY"))
    assert not result.exists()
    assert fake_db.jobs and fake_db.jobs[-1]["status"] == "published"
    assert any("Export selesai" in m["text"] for m in fake_tg.edited)


def test_ffprobe_falls_back_to_ffprobe_binary(monkeypatch):
    import app.services.media as media
    monkeypatch.setattr(media.shutil, "which", lambda name: None)
    assert media._ffprobe() == "ffprobe"

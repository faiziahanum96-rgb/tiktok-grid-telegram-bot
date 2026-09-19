from app.state import UserSession
from app.bot.keyboards import main_menu


def labels(kb):
    return [b["text"] for row in kb["inline_keyboard"] for b in row]


def test_empty_menu():
    assert "🎬 Input URL Video TikTok" in labels(main_menu(UserSession()))


def test_ready_menu():
    s = UserSession(link_a="a", link_b="b", grid_ready=True, result_path="x")
    got = labels(main_menu(s))
    assert "✂️ Auto Trim Video" in got
    assert "▦ Grid Video" in got
    assert "⬇️ Download Hasil" in got

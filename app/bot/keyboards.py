from .telegram import inline_keyboard


def main_menu(s):
    rows = []
    if not s.link_a or not s.link_b:
        rows.append([("🎬 Input URL Video TikTok", "input_urls")])
    if s.link_a and s.link_b:
        rows.append([("✂️ Auto Trim Video", "auto_trim"), ("▦ Grid Video", "grid_video")])
    if s.grid_ready and s.result_path:
        rows.append([("⬇️ Download Hasil", "download_result")])
        rows.append([("👁️ Preview", "preview")])
        rows.append([("🛍️ Buat Draft Affiliate", "affiliate_start")])
    rows.append([("🔄 Reset / Buat Baru", "new_job")])
    rows.append([("❓ Bantuan", "help")])
    return inline_keyboard(rows)


def cancel_keyboard():
    return inline_keyboard([[('❌ Batal', 'cancel')]])


def export_privacy_keyboard(options):
    rows = []
    labels = {
        "PUBLIC_TO_EVERYONE": "🌍 Publik",
        "MUTUAL_FOLLOW_FRIENDS": "👥 Mutual",
        "FOLLOWER_OF_CREATOR": "👤 Followers",
        "SELF_ONLY": "🔒 Hanya saya",
    }
    for option in options:
        rows.append([(labels.get(option, option), f"privacy:{option}")])
    rows.append([("❌ Batal", "cancel")])
    return inline_keyboard(rows)


def confirm_export_keyboard():
    return inline_keyboard([[('✅ Ya, Export', 'confirm_export')], [('❌ Batal', 'cancel')]])



def affiliate_review_keyboard(content_id: str):
    return inline_keyboard([
        [
            ("✅ Approve", f"affiliate_approve:{content_id}"),
            ("❌ Reject", f"affiliate_reject:{content_id}"),
        ]
    ])

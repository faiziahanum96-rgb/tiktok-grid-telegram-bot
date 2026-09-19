from app.services.media import validate_tiktok_url


def test_valid_tiktok_urls():
    assert validate_tiktok_url("https://www.tiktok.com/@user/video/123")
    assert validate_tiktok_url("https://vm.tiktok.com/ZM123/")
    assert validate_tiktok_url("https://example.tiktok.com/x")


def test_invalid_urls():
    assert not validate_tiktok_url("https://youtube.com/watch?v=1")
    assert not validate_tiktok_url("javascript:alert(1)")
    assert not validate_tiktok_url("not-a-url")

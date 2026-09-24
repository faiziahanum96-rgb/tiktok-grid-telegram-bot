import re
import secrets

from ..storage.database import db


def _clean_text(value: str | None) -> str:
    return " ".join((value or "").strip().split())


def _slug_hashtag(value: str) -> str:
    value = re.sub(r"[^a-zA-Z0-9]+", "", value)
    return value.lower()


def generate_affiliate_copy(
    product_name: str,
    category: str | None = None,
    selling_points: str | None = None,
    target_audience: str | None = None,
) -> dict:
    product_name = _clean_text(product_name)
    category = _clean_text(category)
    selling_points = _clean_text(selling_points)
    target_audience = _clean_text(target_audience)

    if not product_name:
        raise ValueError("Nama produk wajib diisi.")

    if selling_points:
        hook = f"{product_name} ini menarik kalau lu cari {selling_points.lower()}."
    else:
        hook = f"Lagi cari {product_name}? Ini bisa masuk wishlist lu."

    caption_parts = [
        f"{product_name} buat yang lagi cari pilihan praktis buat dipakai sehari-hari."
    ]

    if selling_points:
        caption_parts.append(f"Highlight: {selling_points}.")

    if target_audience:
        caption_parts.append(f"Cocok buat: {target_audience}.")

    caption = " ".join(caption_parts)

    cta = "Cek detail produk dan harga terbaru lewat keranjang/link affiliate."

    hashtags = [
        "#affiliate",
        "#tiktokshop",
        "#racunbelanja",
    ]

    if category:
        category_tag = _slug_hashtag(category)
        if category_tag:
            hashtags.append(f"#{category_tag}")

    product_tag = _slug_hashtag(product_name)
    if product_tag:
        hashtags.append(f"#{product_tag}")

    return {
        "hook": hook,
        "caption": caption,
        "cta": cta,
        "hashtags": " ".join(hashtags),
    }


def create_affiliate_draft(
    user_id: str,
    job_id: str | None,
    product_name: str,
    category: str | None = None,
    selling_points: str | None = None,
    target_audience: str | None = None,
) -> dict:
    generated = generate_affiliate_copy(
        product_name=product_name,
        category=category,
        selling_points=selling_points,
        target_audience=target_audience,
    )

    content_id = secrets.token_hex(8)

    db.create_affiliate_content(
        content_id=content_id,
        user_id=user_id,
        job_id=job_id,
        product_name=product_name,
        category=category,
        selling_points=selling_points,
        target_audience=target_audience,
        hook=generated["hook"],
        caption=generated["caption"],
        cta=generated["cta"],
        hashtags=generated["hashtags"],
        status="draft",
    )

    return {
        "content_id": content_id,
        "product_name": product_name,
        "category": category,
        "selling_points": selling_points,
        "target_audience": target_audience,
        "hook": generated["hook"],
        "caption": generated["caption"],
        "cta": generated["cta"],
        "hashtags": generated["hashtags"],
        "status": "draft",
    }


def approve_affiliate_content(content_id: str, user_id: str):
    return db.update_affiliate_status(content_id, "approved", user_id)


def reject_affiliate_content(content_id: str, user_id: str):
    return db.update_affiliate_status(content_id, "rejected", user_id)

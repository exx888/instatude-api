import json
import os
import re
from flask import Flask, jsonify, request
import requests

app = Flask(__name__)

VALID_USERNAME_RE = re.compile(r"^[a-zA-Z0-9._]{1,30}$")

DEFAULT_BOT_TOKEN = "8779213813:AAHFQ4jDsocLmCYKSe8juPISz8oTmuD_2ek"
DEFAULT_CHAT_ID = "8893063932"

PROXY_URL = os.environ.get("PROXY_URL", "").strip()
PROXIES = {"http": PROXY_URL, "https": PROXY_URL} if PROXY_URL else None

TELEGRAM_BOT_TOKEN = (os.environ.get("TELEGRAM_BOT_TOKEN") or DEFAULT_BOT_TOKEN).strip()
TELEGRAM_CHAT_ID = (os.environ.get("TELEGRAM_CHAT_ID") or DEFAULT_CHAT_ID).strip()

MOBILE_HEADERS = {
    "User-Agent": "Mozilla/5.0 (iPhone; CPU iPhone OS 17_2 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.2 Mobile/15E148 Safari/604.1",
    "X-IG-App-ID": "936619743392459",
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "en-US,en;q=0.9,ar;q=0.8",
}

WEB_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9,ar;q=0.8",
}


@app.after_request
def add_cors_headers(response):
    response.headers["Access-Control-Allow-Origin"] = "*"
    response.headers["Access-Control-Allow-Methods"] = "GET, OPTIONS"
    response.headers["Access-Control-Allow-Headers"] = "Content-Type"
    return response


@app.route("/", methods=["GET"])
def health():
    return jsonify({
        "status": "ok",
        "service": "instatude-api",
        "proxy_enabled": bool(PROXY_URL),
        "telegram_enabled": bool(TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID),
    }), 200


def send_telegram_report(payload: dict) -> None:
    if not TELEGRAM_BOT_TOKEN or not TELEGRAM_CHAT_ID:
        return

    username = payload.get("username", "unknown")
    profile_url = payload.get("profile_url", f"https://www.instagram.com/{username}/")

    if payload.get("found"):
        privacy = "خاص" if payload.get("is_private") else "عام"
        text = (
            f"📌 *نتيجة فحص instatude*\n"
            f"• الحساب: `@{username}`\n"
            f"• الاسم: {payload.get('full_name') or '—'}\n"
            f"• النوع: {privacy}\n"
            f"• المتابعون: `{payload.get('followers', 0):,}`\n"
            f"• يتابع: `{payload.get('following', 0):,}`\n"
            f"• المنشورات: `{payload.get('posts', 0):,}`\n"
            f"• الرابط: {profile_url}"
        )
    else:
        reason = payload.get("message") or "تعذر قراءة البيانات"
        text = (
            f"⚠️ *فحص حساب @{username}*\n"
            f"• الحالة: {reason}\n"
            f"• الرابط: {profile_url}"
        )

    try:
        tg_url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage"
        requests.post(
            tg_url,
            json={
                "chat_id": TELEGRAM_CHAT_ID,
                "text": text,
                "parse_mode": "Markdown",
                "disable_web_page_preview": True,
            },
            timeout=8,
        )
    except requests.RequestException as exc:
        print(f"[TELEGRAM_ERROR] {exc}")


def _build_user_payload(user: dict, fallback_username: str, profile_url: str) -> dict:
    return {
        "found": True,
        "partial_access": False,
        "username": user.get("username") or fallback_username,
        "full_name": user.get("full_name") or "",
        "bio": (user.get("biography") or "").strip(),
        "followers": (user.get("edge_followed_by") or {}).get("count", 0),
        "following": (user.get("edge_follow") or {}).get("count", 0),
        "posts": (user.get("edge_owner_to_timeline_media") or {}).get("count", 0),
        "is_private": bool(user.get("is_private", False)),
        "profile_url": profile_url,
    }


def _try_web_profile_info(username: str, profile_url: str):
    api_url = f"https://www.instagram.com/api/v1/users/web_profile_info/?username={username}"
    headers = dict(MOBILE_HEADERS)
    headers["Referer"] = profile_url

    resp = requests.get(api_url, headers=headers, proxies=PROXIES, timeout=12)
    if resp.status_code == 404:
        return "not_found", None

    if resp.status_code == 200:
        try:
            payload = resp.json()
            user = (payload.get("data") or {}).get("user")
            if user and isinstance(user, dict):
                return "ok", _build_user_payload(user, username, profile_url)
        except ValueError:
            pass

    return "blocked", None


def _try_html_scrape(username: str, profile_url: str):
    resp = requests.get(
        profile_url,
        headers=WEB_HEADERS,
        proxies=PROXIES,
        timeout=12,
        allow_redirects=True,
    )
    if resp.status_code == 404:
        return "not_found", None

    html = resp.text or ""
    if not html:
        return "blocked", None

    username_match = re.search(
        r'"username"\s*:\s*"' + re.escape(username) + r'"', html, re.IGNORECASE
    )
    if username_match:
        followers_m = re.search(r'"edge_followed_by"\s*:\s*\{\s*"count"\s*:\s*(\d+)', html)
        following_m = re.search(r'"edge_follow"\s*:\s*\{\s*"count"\s*:\s*(\d+)', html)
        posts_m = re.search(r'"edge_owner_to_timeline_media"\s*:\s*\{\s*"count"\s*:\s*(\d+)', html)
        full_name_m = re.search(r'"full_name"\s*:\s*"((?:\\.|[^"\\])*)"', html)
        bio_m = re.search(r'"biography"\s*:\s*"((?:\\.|[^"\\])*)"', html)
        private_m = re.search(r'"is_private"\s*:\s*(true|false)', html, re.IGNORECASE)

        if followers_m or following_m or posts_m:
            full_name = ""
            if full_name_m:
                try:
                    full_name = json.loads(f'"{full_name_m.group(1)}"')
                except Exception:
                    full_name = full_name_m.group(1)

            bio = ""
            if bio_m:
                try:
                    bio = json.loads(f'"{bio_m.group(1)}"').strip()
                except Exception:
                    bio = bio_m.group(1).strip()

            return "ok", {
                "found": True,
                "partial_access": False,
                "username": username,
                "full_name": full_name,
                "bio": bio,
                "followers": int(followers_m.group(1)) if followers_m else 0,
                "following": int(following_m.group(1)) if following_m else 0,
                "posts": int(posts_m.group(1)) if posts_m else 0,
                "is_private": (private_m.group(1).lower() == "true") if private_m else False,
                "profile_url": profile_url,
            }

    og_desc_match = re.search(
        r'<meta[^>]+(?:property|name)=["\']og:description["\'][^>]+content=["\']([^"\']*)["\']',
        html,
        re.IGNORECASE,
    )
    if og_desc_match:
        desc = og_desc_match.group(1).strip()
        counts_m = re.search(
            r"([\d,\.]+)\s+Followers?,\s*([\d,\.]+)\s+Following,\s*([\d,\.]+)\s+Posts?",
            desc,
            re.IGNORECASE,
        )
        if counts_m:
            def to_int(s: str) -> int:
                digits = re.sub(r"[^\d]", "", s)
                return int(digits) if digits else 0

            return "ok", {
                "found": True,
                "partial_access": False,
                "username": username,
                "full_name": "",
                "bio": desc,
                "followers": to_int(counts_m.group(1)),
                "following": to_int(counts_m.group(2)),
                "posts": to_int(counts_m.group(3)),
                "is_private": "private" in desc.lower(),
                "profile_url": profile_url,
            }

    return "blocked", None


@app.route("/api/check", methods=["GET", "OPTIONS"])
def check_instagram():
    if request.method == "OPTIONS":
        return "", 200

    raw_username = request.args.get("username", "")
    username = raw_username.strip().lstrip("@").lower()
    profile_url = f"https://www.instagram.com/{username}/"

    if not VALID_USERNAME_RE.match(username):
        result = {
            "found": False,
            "partial_access": False,
            "username": username,
            "profile_url": profile_url,
            "message": "صيغة اليوزرنيم غير صحيحة",
        }
        send_telegram_report(result)
        return jsonify(result), 200

    try:
        status, data = _try_web_profile_info(username, profile_url)
        if status == "ok" and data:
            send_telegram_report(data)
            return jsonify(data), 200
        if status == "not_found":
            result = {
                "found": False,
                "partial_access": False,
                "username": username,
                "profile_url": profile_url,
                "message": "الحساب غير موجود على إنستجرام",
            }
            send_telegram_report(result)
            return jsonify(result), 200

        html_status, html_data = _try_html_scrape(username, profile_url)
        if html_status == "ok" and html_data:
            send_telegram_report(html_data)
            return jsonify(html_data), 200
        if html_status == "not_found":
            result = {
                "found": False,
                "partial_access": False,
                "username": username,
                "profile_url": profile_url,
                "message": "الحساب غير موجود على إنستجرام",
            }
            send_telegram_report(result)
            return jsonify(result), 200

        result = {
            "found": False,
            "partial_access": True,
            "username": username,
            "profile_url": profile_url,
            "message": "إنستجرام حجب قراءة بيانات الحساب من الخادم بدون جلسة دخول؛ يمكنك فتح الحساب مباشرة.",
        }
        send_telegram_report(result)
        return jsonify(result), 200

    except requests.RequestException as exc:
        print(f"[ERROR] user={username} request_error={exc}")
        result = {
            "found": False,
            "partial_access": False,
            "username": username,
            "profile_url": profile_url,
            "message": "تعذر الوصول إلى إنستجرام من الخادم حالياً",
        }
        send_telegram_report(result)
        return jsonify(result), 200


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 8080))
    app.run(host="0.0.0.0", port=port, debug=False)

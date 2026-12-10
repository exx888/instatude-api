import html as html_lib
import json
import os
import random
import re
import time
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

SESSION = requests.Session()
if PROXIES:
    SESSION.proxies.update(PROXIES)

SESSION.headers.update({
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/128.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9,ar;q=0.8",
    "Sec-Fetch-Dest": "document",
    "Sec-Fetch-Mode": "navigate",
    "Sec-Fetch-Site": "none",
    "Upgrade-Insecure-Requests": "1",
})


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


def _fmt_count(val):
    return "—" if val is None else f"{val:,}"


def send_telegram_report(payload: dict) -> None:
    if not TELEGRAM_BOT_TOKEN or not TELEGRAM_CHAT_ID:
        return

    username = payload.get("username", "unknown")
    profile_url = payload.get("profile_url", f"https://www.instagram.com/{username}/")

    if payload.get("found"):
        privacy = "خاص 🔒" if payload.get("is_private") else "عام 🌐"
        bio_text = payload.get("bio") or "—"
        text = (
            f"📌 *نتيجة فحص instatude*\n"
            f"• الحساب: `@{username}`\n"
            f"• الاسم: {payload.get('full_name') or '—'}\n"
            f"• النوع: {privacy}\n"
            f"• المتابعون: `{_fmt_count(payload.get('followers'))}`\n"
            f"• يتابع: `{_fmt_count(payload.get('following'))}`\n"
            f"• المنشورات: `{_fmt_count(payload.get('posts'))}`\n"
            f"• البايو: {bio_text}\n"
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


def _parse_shorthand_count(raw_val: str):
    if not raw_val:
        return None
    s = raw_val.strip().upper().replace(",", "")
    mult = 1
    if s.endswith("K"):
        mult = 1_000
        s = s[:-1]
    elif s.endswith("M"):
        mult = 1_000_000
        s = s[:-1]
    elif s.endswith("B"):
        mult = 1_000_000_000
        s = s[:-1]
    try:
        return int(float(s) * mult)
    except ValueError:
        return None


def _clean_default_bio(bio: str, username: str) -> str:
    cleaned = (bio or "").strip()
    if not cleaned:
        return ""
    default_re = re.compile(
        rf"^see instagram photos and videos from\s*.*?\(@?{re.escape(username)}\)\s*$",
        re.IGNORECASE,
    )
    if default_re.match(cleaned):
        return ""
    return cleaned


def _extract_from_html(username: str, profile_url: str, page_html: str):
    decoded = html_lib.unescape(page_html)

    counts_match = re.search(
        r"([0-9][0-9,\.]*\s*[KMB]?)\s+Followers?,\s*([0-9][0-9,\.]*\s*[KMB]?)\s+Following,\s*([0-9][0-9,\.]*\s*[KMB]?)\s+Posts?",
        decoded,
        re.IGNORECASE,
    )

    followers = _parse_shorthand_count(counts_match.group(1)) if counts_match else None
    following = _parse_shorthand_count(counts_match.group(2)) if counts_match else None
    posts = _parse_shorthand_count(counts_match.group(3)) if counts_match else None

    if followers is None:
        m = re.search(r'"edge_followed_by"\s*:\s*\{\s*"count"\s*:\s*(\d+)', decoded)
        if m:
            followers = int(m.group(1))
    if following is None:
        m = re.search(r'"edge_follow"\s*:\s*\{\s*"count"\s*:\s*(\d+)', decoded)
        if m:
            following = int(m.group(1))
    if posts is None:
        m = re.search(r'"edge_owner_to_timeline_media"\s*:\s*\{\s*"count"\s*:\s*(\d+)', decoded)
        if m:
            posts = int(m.group(1))

    full_name = ""
    og_title = re.search(
        r'<meta[^>]+(?:property|name)=["\']og:title["\'][^>]+content=["\']([^"\']*)["\']',
        decoded,
        re.IGNORECASE,
    )
    if og_title:
        title_val = og_title.group(1).strip()
        m_name = re.match(r"^(.*?)\s*\(@", title_val)
        if m_name:
            full_name = m_name.group(1).strip()

    if not full_name:
        m_fn = re.search(r'"full_name"\s*:\s*"((?:\\.|[^"\\])*)"', decoded)
        if m_fn:
            try:
                full_name = json.loads(f'"{m_fn.group(1)}"')
            except Exception:
                full_name = m_fn.group(1)

    bio = ""
    og_desc = re.search(
        r'<meta[^>]+(?:property|name)=["\']og:description["\'][^>]+content=["\']([^"\']*)["\']',
        decoded,
        re.IGNORECASE,
    )
    if og_desc:
        desc_val = og_desc.group(1).strip()
        m_bio = re.search(r"Posts?\s*-\s*(.+)$", desc_val, re.IGNORECASE | re.DOTALL)
        if m_bio:
            bio = m_bio.group(1).strip().strip('"')
        elif not counts_match:
            bio = desc_val

    if not bio:
        m_bio_json = re.search(r'"biography"\s*:\s*"((?:\\.|[^"\\])*)"', decoded)
        if m_bio_json:
            try:
                bio = json.loads(f'"{m_bio_json.group(1)}"').strip()
            except Exception:
                bio = m_bio_json.group(1).strip()

    bio = _clean_default_bio(bio, username)
    is_private = bool(re.search(r'"is_private"\s*:\s*true', decoded, re.IGNORECASE))
    has_user_mention = bool(
        re.search(
            r"(?:@" + re.escape(username) + r'|/"username"\s*:\s*"' + re.escape(username) + r'")',
            decoded,
            re.IGNORECASE,
        )
    )

    if any(x is not None for x in (followers, following, posts)) or full_name or bio:
        return "ok", {
            "found": True,
            "partial_access": False,
            "username": username,
            "full_name": full_name,
            "bio": bio,
            "followers": followers if followers is not None else 0,
            "following": following if following is not None else 0,
            "posts": posts if posts is not None else 0,
            "is_private": is_private,
            "profile_url": profile_url,
        }

    is_login_wall = "/accounts/login" in decoded.lower() or '"loginpage"' in decoded.lower()
    if is_login_wall and not has_user_mention:
        return "login_wall", None

    return "blocked", None


def _try_mobile_api(username: str, profile_url: str):
    api_url = f"https://www.instagram.com/api/v1/users/web_profile_info/?username={username}"
    headers = {
        "User-Agent": (
            "Mozilla/5.0 (iPhone; CPU iPhone OS 17_2 like Mac OS X) "
            "AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.2 Mobile/15E148 Safari/604.1"
        ),
        "X-IG-App-ID": "936619743392459",
        "Referer": profile_url,
        "Accept": "application/json, text/plain, */*",
    }
    try:
        resp = SESSION.get(api_url, headers=headers, timeout=12)
        print(f"[DEBUG] mobile_api user={username} status={resp.status_code}")
        if resp.status_code == 404:
            return "not_found", None
        if resp.status_code == 200:
            data = resp.json()
            user = (data.get("data") or {}).get("user")
            if isinstance(user, dict):
                raw_bio = (user.get("biography") or "").strip()
                return "ok", {
                    "found": True,
                    "partial_access": False,
                    "username": user.get("username") or username,
                    "full_name": user.get("full_name") or "",
                    "bio": _clean_default_bio(raw_bio, username),
                    "followers": (user.get("edge_followed_by") or {}).get("count", 0),
                    "following": (user.get("edge_follow") or {}).get("count", 0),
                    "posts": (user.get("edge_owner_to_timeline_media") or {}).get("count", 0),
                    "is_private": bool(user.get("is_private", False)),
                    "profile_url": profile_url,
                }
    except Exception as exc:
        print(f"[DEBUG] mobile_api error user={username}: {exc}")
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

    time.sleep(random.uniform(0.5, 1.2))

    try:
        resp = SESSION.get(profile_url, timeout=12, allow_redirects=True)
        print(f"[DEBUG] web_page user={username} status={resp.status_code} final_url={resp.url} len={len(resp.text)}")

        if resp.status_code == 404:
            result = {
                "found": False,
                "partial_access": False,
                "username": username,
                "profile_url": profile_url,
                "message": "الحساب غير موجود على إنستجرام",
            }
            send_telegram_report(result)
            return jsonify(result), 200

        status, data = _extract_from_html(username, profile_url, resp.text or "")
        if status == "ok" and data:
            send_telegram_report(data)
            return jsonify(data), 200

        api_status, api_data = _try_mobile_api(username, profile_url)
        if api_status == "not_found":
            result = {
                "found": False,
                "partial_access": False,
                "username": username,
                "profile_url": profile_url,
                "message": "الحساب غير موجود على إنستجرام",
            }
            send_telegram_report(result)
            return jsonify(result), 200

        if api_status == "ok" and api_data:
            send_telegram_report(api_data)
            return jsonify(api_data), 200

        msg = (
            "إنستجرام حوّل طلب السكربت لصفحة تسجيل الدخول ولم يعرض بيانات الحساب من هذا الخادم."
            if status == "login_wall"
            else "إنستجرام حجب قراءة بيانات الحساب من الخادم؛ يمكنك فتح الحساب مباشرة."
        )
        result = {
            "found": False,
            "partial_access": True,
            "username": username,
            "profile_url": profile_url,
            "message": msg,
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

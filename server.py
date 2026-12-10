import json
import re
import time
import requests

BOT_TOKEN = "8779213813:AAHFQ4jDsocLmCYKSe8juPISz8oTmuD_2ek"
ALLOWED_CHAT_ID = "8893063932"

BASE_TG_URL = f"https://api.telegram.org/bot{BOT_TOKEN}"
VALID_USERNAME_RE = re.compile(r"^[a-zA-Z0-9._]{1,30}$")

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


def send_message(chat_id: str, text: str) -> None:
    try:
        requests.post(
            f"{BASE_TG_URL}/sendMessage",
            json={
                "chat_id": chat_id,
                "text": text,
                "parse_mode": "Markdown",
                "disable_web_page_preview": True,
            },
            timeout=10,
        )
    except requests.RequestException as exc:
        print(f"[SEND_ERROR] {exc}")


def _build_payload(user: dict, username: str, profile_url: str) -> dict:
    return {
        "found": True,
        "username": user.get("username") or username,
        "full_name": user.get("full_name") or "",
        "bio": (user.get("biography") or "").strip(),
        "followers": (user.get("edge_followed_by") or {}).get("count", 0),
        "following": (user.get("edge_follow") or {}).get("count", 0),
        "posts": (user.get("edge_owner_to_timeline_media") or {}).get("count", 0),
        "is_private": bool(user.get("is_private", False)),
        "profile_url": profile_url,
    }


def _try_api(username: str, profile_url: str):
    url = f"https://www.instagram.com/api/v1/users/web_profile_info/?username={username}"
    headers = dict(MOBILE_HEADERS)
    headers["Referer"] = profile_url
    try:
        resp = requests.get(url, headers=headers, timeout=12)
    except requests.RequestException:
        return "blocked", None

    if resp.status_code == 404:
        return "not_found", None

    if resp.status_code == 200:
        try:
            data = resp.json()
            user = (data.get("data") or {}).get("user")
            if isinstance(user, dict):
                return "ok", _build_payload(user, username, profile_url)
        except ValueError:
            pass

    return "blocked", None


def _try_html(username: str, profile_url: str):
    try:
        resp = requests.get(profile_url, headers=WEB_HEADERS, timeout=12, allow_redirects=True)
    except requests.RequestException:
        return "blocked", None

    if resp.status_code == 404:
        return "not_found", None

    html = resp.text or ""
    if not html:
        return "blocked", None

    if re.search(r'"username"\s*:\s*"' + re.escape(username) + r'"', html, re.IGNORECASE):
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
                "username": username,
                "full_name": full_name,
                "bio": bio,
                "followers": int(followers_m.group(1)) if followers_m else 0,
                "following": int(following_m.group(1)) if following_m else 0,
                "posts": int(posts_m.group(1)) if posts_m else 0,
                "is_private": (private_m.group(1).lower() == "true") if private_m else False,
                "profile_url": profile_url,
            }

    og_m = re.search(
        r'<meta[^>]+(?:property|name)=["\']og:description["\'][^>]+content=["\']([^"\']*)["\']',
        html,
        re.IGNORECASE,
    )
    if og_m:
        desc = og_m.group(1).strip()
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


def lookup_instagram(raw_text: str) -> str:
    username = raw_text.strip().lstrip("@").lower()
    profile_url = f"https://www.instagram.com/{username}/"

    if not VALID_USERNAME_RE.match(username):
        return f"❌ صيغة اليوزرنيم غير صحيحة: `{username}`"

    status, data = _try_api(username, profile_url)
    if status == "not_found":
        return f"🚫 الحساب `@{username}` غير موجود على إنستجرام.\n🔗 {profile_url}"

    if status != "ok" or not data:
        html_status, html_data = _try_html(username, profile_url)
        if html_status == "not_found":
            return f"🚫 الحساب `@{username}` غير موجود على إنستجرام.\n🔗 {profile_url}"
        if html_status == "ok" and html_data:
            data = html_data
        else:
            return (
                f"⚠️ إنستجرام حجب جلب البيانات حالياً لـ `@{username}` من هذا الاتصال.\n"
                f"🔗 {profile_url}"
            )

    privacy = "خاص 🔒" if data["is_private"] else "عام 🌐"
    bio_text = data["bio"] if data["bio"] else "—"
    return (
        f"📌 *معلومات الحساب*\n"
        f"• اليوزرنيم: `@{data['username']}`\n"
        f"• الاسم: {data['full_name'] or '—'}\n"
        f"• النوع: {privacy}\n"
        f"• المتابعون: `{data['followers']:,}`\n"
        f"• يتابع: `{data['following']:,}`\n"
        f"• المنشورات: `{data['posts']:,}`\n"
        f"• البايو: {bio_text}\n"
        f"🔗 {data['profile_url']}"
    )


def main():
    print("[*] تشغيل البوت...")
    send_message(
        ALLOWED_CHAT_ID,
        "✅ البوت اشتغل! أرسل أي يوزرنيم إنستجرام الآن وأنا أجيب لك معلوماته."
    )

    offset = None
    while True:
        try:
            params = {"timeout": 25}
            if offset is not None:
                params["offset"] = offset

            resp = requests.get(f"{BASE_TG_URL}/getUpdates", params=params, timeout=30)
            payload = resp.json()

            if not payload.get("ok"):
                time.sleep(2)
                continue

            for item in payload.get("result", []):
                offset = item["update_id"] + 1
                msg = item.get("message") or {}
                chat_id = str((msg.get("chat") or {}).get("id", ""))
                text = (msg.get("text") or "").strip()

                if not text or chat_id != str(ALLOWED_CHAT_ID):
                    continue

                if text == "/start":
                    send_message(chat_id, "أرسل أي يوزرنيم إنستجرام الآن وأنا أجيب لك معلوماته.")
                    continue

                send_message(chat_id, f"⏳ جاري جلب معلومات `{text.lstrip('@')}`...")
                reply = lookup_instagram(text)
                send_message(chat_id, reply)

        except requests.RequestException as exc:
            print(f"[POLL_ERROR] {exc}")
            time.sleep(3)
        except KeyboardInterrupt:
            print("\n[*] تم إيقاف السكربت.")
            break


if __name__ == "__main__":
    main()

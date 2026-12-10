import os
import re
from flask import Flask, jsonify, request
import requests

app = Flask(__name__)

VALID_USERNAME_RE = re.compile(r"^[a-zA-Z0-9._]{1,30}$")


@app.after_request
def add_cors_headers(response):
    response.headers["Access-Control-Allow-Origin"] = "*"
    response.headers["Access-Control-Allow-Methods"] = "GET, OPTIONS"
    response.headers["Access-Control-Allow-Headers"] = "Content-Type"
    return response


@app.route("/", methods=["GET"])
def health():
    return jsonify({"status": "ok", "service": "instatude-api"}), 200


@app.route("/api/check", methods=["GET", "OPTIONS"])
def check_instagram():
    if request.method == "OPTIONS":
        return "", 200

    raw_username = request.args.get("username", "")
    username = raw_username.strip().lstrip("@").lower()
    profile_url = f"https://www.instagram.com/{username}/"

    if not VALID_USERNAME_RE.match(username):
        return jsonify({
            "found": False,
            "partial_access": False,
            "username": username,
            "profile_url": profile_url,
            "message": "صيغة اليوزرنيم غير صحيحة"
        }), 200

    api_url = f"https://www.instagram.com/api/v1/users/web_profile_info/?username={username}"
    headers = {
        "User-Agent": "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1",
        "X-IG-App-ID": "936619743392459",
        "Accept": "application/json, text/plain, */*",
        "Accept-Language": "en-US,en;q=0.9,ar;q=0.8",
        "Referer": profile_url,
    }

    try:
        resp = requests.get(api_url, headers=headers, timeout=12)
        print(f"[DEBUG] user={username} ig_status={resp.status_code}")

        if resp.status_code == 404:
            return jsonify({
                "found": False,
                "partial_access": False,
                "username": username,
                "profile_url": profile_url,
                "message": "الحساب غير موجود على إنستجرام"
            }), 200

        if resp.status_code != 200:
            return jsonify({
                "found": False,
                "partial_access": True,
                "username": username,
                "profile_url": profile_url,
                "message": f"إنستجرام حجب قراءة تفاصيل الحساب آلياً (رمز {resp.status_code})؛ افتح الرابط مباشرة عبر الزر بالأسفل."
            }), 200

        payload = resp.json()
        user = (payload.get("data") or {}).get("user")
        if not user:
            return jsonify({
                "found": False,
                "partial_access": True,
                "username": username,
                "profile_url": profile_url,
                "message": "لم يرجع إنستجرام بيانات الحساب لطلب غير مسجل؛ افتح الرابط مباشرة."
            }), 200

        return jsonify({
            "found": True,
            "partial_access": False,
            "username": user.get("username") or username,
            "full_name": user.get("full_name") or "",
            "bio": (user.get("biography") or "").strip(),
            "followers": (user.get("edge_followed_by") or {}).get("count", 0),
            "following": (user.get("edge_follow") or {}).get("count", 0),
            "posts": (user.get("edge_owner_to_timeline_media") or {}).get("count", 0),
            "is_private": bool(user.get("is_private", False)),
            "profile_url": profile_url
        }), 200

    except requests.RequestException as exc:
        print(f"[ERROR] user={username} request_error={exc}")
        return jsonify({
            "found": False,
            "partial_access": False,
            "username": username,
            "profile_url": profile_url,
            "message": "تعذر الوصول إلى إنستجرام من الخادم حالياً"
        }), 200


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 8080))
    app.run(host="0.0.0.0", port=port, debug=False)
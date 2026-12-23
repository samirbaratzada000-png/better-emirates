"""Official API integrations: Facebook Pages, Instagram Business, TikTok.

Only official, permission-based APIs are used. Each platform requires an app
registered by the owner (see README) and the account to grant permissions.
"""
import os
import time
from urllib.parse import urlencode

import requests

GRAPH_VERSION = "v21.0"
GRAPH = f"https://graph.facebook.com/{GRAPH_VERSION}"
TIKTOK_API = "https://open.tiktokapis.com"
TIKTOK_AUTH = "https://www.tiktok.com/v2/auth/authorize/"
TIMEOUT = 60


class SocialError(Exception):
    """A user-facing error from a platform API."""


def _env(name):
    value = os.environ.get(name, "").strip()
    if not value:
        raise SocialError(f"متغیر {name} در فایل .env تنظیم نشده است.")
    return value


def _raise_graph(resp):
    try:
        data = resp.json()
    except ValueError:
        data = {}
    if resp.status_code >= 400 or "error" in data:
        err = data.get("error", {})
        msg = err.get("message") if isinstance(err, dict) else str(err)
        raise SocialError(f"Facebook/Instagram API: {msg or resp.status_code}")
    return data


def _graph(method, path, token, params=None, data=None, files=None):
    params = dict(params or {})
    params["access_token"] = token
    url = f"{GRAPH}/{path.lstrip('/')}"
    resp = requests.request(method, url, params=params, data=data, files=files, timeout=TIMEOUT)
    return _raise_graph(resp)


def _tiktok_check(data):
    err = data.get("error") or {}
    if isinstance(err, dict) and err.get("code") not in (None, "", "ok"):
        raise SocialError(f"TikTok API: {err.get('message') or err.get('code')}")
    return data


def _tiktok(method, path, token, json_body=None, params=None):
    resp = requests.request(
        method,
        f"{TIKTOK_API}{path}",
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json; charset=UTF-8"},
        json=json_body,
        params=params,
        timeout=TIMEOUT,
    )
    try:
        data = resp.json()
    except ValueError:
        raise SocialError(f"TikTok API HTTP {resp.status_code}")
    return _tiktok_check(data)


# ---------------------------------------------------------------- Meta OAuth

META_SCOPES = [
    "pages_show_list",
    "pages_read_engagement",
    "pages_manage_posts",
    "instagram_basic",
    "instagram_content_publish",
]


def meta_login_url(redirect_uri, state):
    params = {
        "client_id": _env("META_APP_ID"),
        "redirect_uri": redirect_uri,
        "state": state,
        "response_type": "code",
        "scope": ",".join(META_SCOPES),
    }
    return f"https://www.facebook.com/{GRAPH_VERSION}/dialog/oauth?{urlencode(params)}"


def meta_exchange(code, redirect_uri):
    """Exchange the OAuth code and return the list of managed Pages (with IG info)."""
    app_id, app_secret = _env("META_APP_ID"), _env("META_APP_SECRET")
    resp = requests.get(
        f"{GRAPH}/oauth/access_token",
        params={"client_id": app_id, "client_secret": app_secret, "redirect_uri": redirect_uri, "code": code},
        timeout=TIMEOUT,
    )
    user_token = _raise_graph(resp)["access_token"]

    # Upgrade to a long-lived user token (page tokens derived from it do not expire).
    resp = requests.get(
        f"{GRAPH}/oauth/access_token",
        params={
            "grant_type": "fb_exchange_token",
            "client_id": app_id,
            "client_secret": app_secret,
            "fb_exchange_token": user_token,
        },
        timeout=TIMEOUT,
    )
    user_token = _raise_graph(resp).get("access_token", user_token)

    data = _graph(
        "GET",
        "me/accounts",
        user_token,
        params={"fields": "id,name,access_token,instagram_business_account{id,username}"},
    )
    pages = data.get("data", [])
    if not pages:
        raise SocialError("هیچ صفحه‌ی Facebook برای این حساب پیدا نشد. صفحه را در تنظیمات Meta به برنامه وصل کنید.")
    return pages


# ---------------------------------------------------------------- TikTok OAuth

TIKTOK_SCOPES = "user.info.basic,video.publish,video.upload"


def tiktok_login_url(redirect_uri, state):
    params = {
        "client_key": _env("TIKTOK_CLIENT_KEY"),
        "scope": TIKTOK_SCOPES,
        "response_type": "code",
        "redirect_uri": redirect_uri,
        "state": state,
    }
    return f"{TIKTOK_AUTH}?{urlencode(params)}"


def _tiktok_token(data):
    if data.get("error"):
        raise SocialError(f"TikTok OAuth: {data.get('error_description') or data['error']}")
    return {
        "open_id": data["open_id"],
        "access_token": data["access_token"],
        "refresh_token": data.get("refresh_token"),
        "expires_at": time.time() + int(data.get("expires_in", 86400)),
    }


def tiktok_exchange(code, redirect_uri):
    resp = requests.post(
        f"{TIKTOK_API}/v2/oauth/token/",
        data={
            "client_key": _env("TIKTOK_CLIENT_KEY"),
            "client_secret": _env("TIKTOK_CLIENT_SECRET"),
            "code": code,
            "grant_type": "authorization_code",
            "redirect_uri": redirect_uri,
        },
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        timeout=TIMEOUT,
    )
    token = _tiktok_token(resp.json())
    info = _tiktok("GET", "/v2/user/info/", token["access_token"], params={"fields": "display_name"})
    token["name"] = info.get("data", {}).get("user", {}).get("display_name", "TikTok")
    return token


def tiktok_refresh(refresh_token):
    resp = requests.post(
        f"{TIKTOK_API}/v2/oauth/token/",
        data={
            "client_key": _env("TIKTOK_CLIENT_KEY"),
            "client_secret": _env("TIKTOK_CLIENT_SECRET"),
            "grant_type": "refresh_token",
            "refresh_token": refresh_token,
        },
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        timeout=TIMEOUT,
    )
    return _tiktok_token(resp.json())


# ---------------------------------------------------------------- Publishing

def publish(platform, account, output, ad, media_path, media_url):
    """Publish one output. Returns the platform's external post id (string).

    account: dict row from `accounts`; output: dict row from `outputs`;
    ad: dict row from `ads`; media_path: local file path or None;
    media_url: public https URL of the media (required by Instagram and TikTok).
    """
    text = output["caption"] or ""
    media_type = ad.get("media_type")
    if platform == "facebook":
        return _publish_facebook(account, text, output, media_path, media_type)
    if platform == "instagram":
        return _publish_instagram(account, text, media_url, media_type)
    if platform == "tiktok":
        return _publish_tiktok(account, text, media_url, media_type)
    raise SocialError(f"پلتفرم ناشناخته: {platform}")


def _publish_facebook(acc, text, output, media_path, media_type):
    page_id, token = acc["account_id"], acc["access_token"]
    if not media_path:
        data = _graph("POST", f"{page_id}/feed", token, data={"message": text})
        return data.get("id")
    with open(media_path, "rb") as fh:
        if media_type == "video":
            data = _graph("POST", f"{page_id}/videos", token,
                          data={"description": text}, files={"source": fh})
        else:
            data = _graph("POST", f"{page_id}/photos", token,
                          data={"caption": text, "published": "true"}, files={"source": fh})
    return data.get("post_id") or data.get("id")


def _publish_instagram(acc, text, media_url, media_type):
    if not media_url:
        raise SocialError("Instagram برای نشر به عکس یا ویدیو نیاز دارد. ابتدا یک فایل رسانه‌ای به تبلیغ اضافه کنید.")
    ig_id, token = acc["account_id"], acc["access_token"]
    payload = {"caption": text}
    if media_type == "video":
        payload.update({"media_type": "REELS", "video_url": media_url})
    else:
        payload["image_url"] = media_url
    container = _graph("POST", f"{ig_id}/media", token, params=payload)["id"]

    if media_type == "video":  # Instagram processes videos asynchronously
        for _ in range(60):
            status = _graph("GET", container, token, params={"fields": "status_code"}).get("status_code")
            if status == "FINISHED":
                break
            if status in ("ERROR", "EXPIRED"):
                raise SocialError("پردازش ویدیو در Instagram ناموفق بود.")
            time.sleep(5)
        else:
            raise SocialError("پردازش ویدیو در Instagram زمان‌بر شد؛ بعداً دوباره تلاش کنید.")

    return _graph("POST", f"{ig_id}/media_publish", token, params={"creation_id": container})["id"]


def _publish_tiktok(acc, text, media_url, media_type):
    if not media_url:
        raise SocialError("TikTok برای نشر به ویدیو یا عکس نیاز دارد. ابتدا یک فایل رسانه‌ای به تبلیغ اضافه کنید.")
    privacy = os.environ.get("TIKTOK_PRIVACY_LEVEL", "SELF_ONLY")
    post_info = {"title": text[:2200], "privacy_level": privacy}
    if media_type == "video":
        body = {
            "post_info": post_info,
            "source_info": {"source": "PULL_FROM_URL", "video_url": media_url},
        }
        data = _tiktok("POST", "/v2/post/publish/video/init/", acc["access_token"], json_body=body)
    else:
        body = {
            "post_info": post_info,
            "source_info": {"source": "PULL_FROM_URL", "photo_cover_index": 0, "photo_images": [media_url]},
            "post_mode": "DIRECT_POST",
            "media_type": "PHOTO",
        }
        data = _tiktok("POST", "/v2/post/publish/content/init/", acc["access_token"], json_body=body)
    return data["data"]["publish_id"]


# ---------------------------------------------------------------- Analytics

def fetch_views(platform, account, external_id):
    """Return the current view/impression count for a published post, or None."""
    token = account["access_token"]
    if platform == "facebook":
        for metric in ("post_impressions", "post_media_view"):
            try:
                data = _graph("GET", f"{external_id}/insights", token, params={"metric": metric})
                value = data["data"][0]["values"][-1]["value"]
                if isinstance(value, int):
                    return value
            except (SocialError, KeyError, IndexError, TypeError):
                continue
        return None

    if platform == "instagram":
        for metric in ("views", "impressions", "reach"):
            try:
                data = _graph("GET", f"{external_id}/insights", token, params={"metric": metric})
                item = data["data"][0]
                value = (item.get("total_value") or {}).get("value")
                if value is None and item.get("values"):
                    value = item["values"][-1]["value"]
                if isinstance(value, int):
                    return value
            except (SocialError, KeyError, IndexError, TypeError):
                continue
        return None

    if platform == "tiktok":
        status = _tiktok("POST", "/v2/post/publish/status/fetch/", token,
                         json_body={"publish_id": external_id})
        video_ids = status.get("data", {}).get("publicly_available_post_id") or []
        if not video_ids:
            return None
        data = _tiktok("POST", "/v2/video/query/", token,
                       json_body={"filters": {"video_ids": [str(v) for v in video_ids]}},
                       params={"fields": "id,view_count"})
        videos = data.get("data", {}).get("videos", [])
        return videos[0].get("view_count") if videos else None

    return None


def tiktok_publish_status(account, publish_id):
    """Return TikTok's publish status string for a publish_id (for troubleshooting)."""
    data = _tiktok("POST", "/v2/post/publish/status/fetch/", account["access_token"],
                   json_body={"publish_id": publish_id})
    return data.get("data", {}).get("status")

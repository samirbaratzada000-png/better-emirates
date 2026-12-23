"""BETTER EMIRATES – marketing hub for Facebook, Instagram and TikTok."""
import json
import os
import secrets
import sqlite3
import threading
import time
import uuid
from datetime import datetime
from functools import wraps
from pathlib import Path

from dotenv import load_dotenv
from flask import (Flask, abort, flash, g, redirect, render_template,
                   request, send_from_directory, session, url_for)
from markupsafe import Markup
from werkzeug.middleware.proxy_fix import ProxyFix
from werkzeug.security import check_password_hash

from services import copy_generator as cg
from services import social

load_dotenv()

BASE_DIR = Path(__file__).resolve().parent
UPLOAD_DIR = Path(os.environ.get("UPLOAD_DIR", BASE_DIR / "uploads"))
DB_PATH = Path(os.environ.get("DB_PATH", BASE_DIR / "better_emirates.db"))
UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
DB_PATH.parent.mkdir(parents=True, exist_ok=True)

IMAGE_EXT = {"jpg", "jpeg", "png", "webp"}
VIDEO_EXT = {"mp4", "mov", "webm"}
PLATFORMS = ("facebook", "instagram", "tiktok")
LANGS = ("dr", "fa", "en")
PLATFORM_LABELS = {"facebook": "Facebook", "instagram": "Instagram", "tiktok": "TikTok"}
LANG_LABELS = {"dr": "دری", "fa": "فارسی", "en": "English"}
SERVICE_LABELS = {"flight": "تکت طیاره", "visa": "خدمات ویزه", "tourism": "خدمات سیاحتی"}

PUBLIC_IS_HTTPS = os.environ.get("PUBLIC_BASE_URL", "").startswith("https://")

app = Flask(__name__)
app.config.update(
    SECRET_KEY=os.environ.get("SECRET_KEY") or secrets.token_hex(32),
    MAX_CONTENT_LENGTH=200 * 1024 * 1024,
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=PUBLIC_IS_HTTPS,
    PERMANENT_SESSION_LIFETIME=60 * 60 * 12,  # 12 hours
)
# Trust X-Forwarded-* headers from the hosting platform's reverse proxy (HTTPS detection, client IP).
app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)

# Simple in-memory login throttle: max 5 failed attempts per IP per 15 minutes.
_login_failures = {}
_login_lock = threading.Lock()
LOGIN_MAX_FAILURES = 5
LOGIN_WINDOW = 15 * 60

PUBLIC_ENDPOINTS = {"login", "login_submit", "healthz", "media", "static", "pwa_manifest", "service_worker", "offline"}

SCHEMA = """
CREATE TABLE IF NOT EXISTS ads (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  title TEXT NOT NULL,
  service TEXT NOT NULL,
  destination TEXT,
  price TEXT,
  phone TEXT,
  base_text TEXT,
  media_name TEXT,
  media_type TEXT,
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS outputs (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  ad_id INTEGER NOT NULL REFERENCES ads(id) ON DELETE CASCADE,
  platform TEXT NOT NULL,
  language TEXT NOT NULL,
  headline TEXT,
  caption TEXT,
  hashtags TEXT,
  story_text TEXT,
  post_text TEXT,
  video_ideas TEXT,
  UNIQUE(ad_id, platform, language)
);
CREATE TABLE IF NOT EXISTS accounts (
  platform TEXT PRIMARY KEY,
  account_id TEXT NOT NULL,
  name TEXT,
  access_token TEXT NOT NULL,
  refresh_token TEXT,
  expires_at REAL,
  connected_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS publications (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  ad_id INTEGER NOT NULL REFERENCES ads(id) ON DELETE CASCADE,
  platform TEXT NOT NULL,
  language TEXT NOT NULL,
  status TEXT NOT NULL,
  external_id TEXT,
  error TEXT,
  published_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS view_stats (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  publication_id INTEGER NOT NULL REFERENCES publications(id) ON DELETE CASCADE,
  views INTEGER NOT NULL,
  checked_at TEXT NOT NULL
);
"""


def init_db():
    conn = sqlite3.connect(DB_PATH)
    conn.executescript(SCHEMA)
    conn.commit()
    conn.close()


init_db()


def db():
    if "db" not in g:
        g.db = sqlite3.connect(DB_PATH)
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys = ON")
    return g.db


@app.teardown_appcontext
def close_db(_):
    conn = g.pop("db", None)
    if conn is not None:
        conn.close()


@app.template_filter("from_json")
def from_json(value):
    try:
        return json.loads(value) if value else []
    except (TypeError, ValueError):
        return []


@app.context_processor
def inject_globals():
    return dict(PLATFORM_LABELS=PLATFORM_LABELS, LANG_LABELS=LANG_LABELS,
                SERVICE_LABELS=SERVICE_LABELS, PLATFORMS=PLATFORMS, LANGS=LANGS,
                logged_in=bool(session.get("admin")))


# ---------------------------------------------------------------- security

def csrf_token():
    if "csrf" not in session:
        session["csrf"] = secrets.token_urlsafe(32)
    return session["csrf"]


@app.template_global("csrf_input")
def csrf_input():
    return Markup(f'<input type="hidden" name="csrf_token" value="{csrf_token()}">')


@app.before_request
def security_gate():
    endpoint = request.endpoint or ""
    if request.method == "POST":
        sent = request.form.get("csrf_token", "")
        if not sent or not secrets.compare_digest(sent, session.get("csrf", "")):
            abort(400, description="درخواست نامعتبر است (CSRF). صفحه را تازه کنید و دوباره تلاش کنید.")
    if endpoint in PUBLIC_ENDPOINTS or endpoint.startswith("static"):
        return None
    if not session.get("admin"):
        session["next"] = request.full_path
        return redirect(url_for("login"))
    session.permanent = True
    return None


@app.after_request
def security_headers(resp):
    resp.headers.setdefault("X-Content-Type-Options", "nosniff")
    resp.headers.setdefault("X-Frame-Options", "DENY")
    resp.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    resp.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
    resp.headers.setdefault(
        "Content-Security-Policy",
        "default-src 'self'; script-src 'self'; style-src 'self' https://fonts.googleapis.com; "
        "font-src 'self' https://fonts.gstatic.com data:; img-src 'self' data: blob:; "
        "media-src 'self' blob:; connect-src 'self'; frame-ancestors 'none'; base-uri 'self'; form-action 'self' https://www.facebook.com https://www.tiktok.com",
    )
    if PUBLIC_IS_HTTPS:
        resp.headers.setdefault("Strict-Transport-Security", "max-age=31536000; includeSubDomains")
    endpoint = request.endpoint or ""
    if not endpoint.startswith("static") and endpoint != "media":
        resp.headers.setdefault("Cache-Control", "no-store")
    return resp


def _client_ip():
    return request.remote_addr or "unknown"


@app.get("/login")
def login():
    if session.get("admin"):
        return redirect(url_for("dashboard"))
    return render_template("login.html", title="ورود مدیر", configured=bool(os.environ.get("ADMIN_PASSWORD_HASH")))


@app.post("/login")
def login_submit():
    ip = _client_ip()
    now = time.time()
    with _login_lock:
        recent = [t for t in _login_failures.get(ip, []) if now - t < LOGIN_WINDOW]
        _login_failures[ip] = recent
        if len(recent) >= LOGIN_MAX_FAILURES:
            flash("تعداد تلاش‌های ناموفق زیاد است. ۱۵ دقیقه صبر کنید.", "error")
            return redirect(url_for("login"))

    username = request.form.get("username", "").strip()
    password = request.form.get("password", "")
    expected_user = os.environ.get("ADMIN_USERNAME", "admin")
    pwd_hash = os.environ.get("ADMIN_PASSWORD_HASH", "")
    ok = bool(pwd_hash) and secrets.compare_digest(username, expected_user) and check_password_hash(pwd_hash, password)
    if not ok:
        with _login_lock:
            _login_failures.setdefault(ip, []).append(now)
        flash("نام کاربری یا رمز عبور اشتباه است.", "error")
        return redirect(url_for("login"))

    session.clear()
    session["admin"] = True
    session["csrf"] = secrets.token_urlsafe(32)
    session.permanent = True
    return redirect(request.args.get("next") or url_for("dashboard"))


@app.post("/logout")
def logout():
    session.clear()
    flash("از حساب خارج شدید.", "success")
    return redirect(url_for("login"))


@app.get("/healthz")
def healthz():
    return {"status": "ok"}


@app.get("/manifest.webmanifest")
def pwa_manifest():
    return send_from_directory(BASE_DIR / "static", "manifest.webmanifest", mimetype="application/manifest+json")


@app.get("/sw.js")
def service_worker():
    resp = send_from_directory(BASE_DIR / "static", "sw.js", mimetype="application/javascript")
    resp.headers["Cache-Control"] = "no-cache"
    resp.headers["Service-Worker-Allowed"] = "/"
    return resp


@app.get("/offline")
def offline():
    return render_template("offline.html", title="آفلاین")


# ---------------------------------------------------------------- helpers

def public_base_url():
    return os.environ.get("PUBLIC_BASE_URL", request.host_url).rstrip("/")


def media_public_url(name):
    return f"{public_base_url()}/media/{name}" if name else None


def save_upload(file_storage):
    """Save an uploaded image/video. Returns (filename, media_type) or (None, None)."""
    if not file_storage or not file_storage.filename:
        return None, None
    ext = file_storage.filename.rsplit(".", 1)[-1].lower() if "." in file_storage.filename else ""
    if ext in IMAGE_EXT:
        media_type = "image"
    elif ext in VIDEO_EXT:
        media_type = "video"
    else:
        raise ValueError("فرمت فایل پشتیبانی نمی‌شود. از jpg، png، webp، mp4، mov یا webm استفاده کنید.")
    name = f"{uuid.uuid4().hex}.{ext}"
    file_storage.save(UPLOAD_DIR / name)
    return name, media_type


def get_ad_or_404(ad_id):
    row = db().execute("SELECT * FROM ads WHERE id = ?", (ad_id,)).fetchone()
    if row is None:
        abort(404)
    return row


def generate_outputs(ad_id, replace=False):
    conn = db()
    ad = dict(get_ad_or_404(ad_id))
    if replace:
        conn.execute("DELETE FROM outputs WHERE ad_id = ?", (ad_id,))
    for platform in PLATFORMS:
        for lang in LANGS:
            if conn.execute(
                "SELECT 1 FROM outputs WHERE ad_id=? AND platform=? AND language=?",
                (ad_id, platform, lang),
            ).fetchone():
                continue
            c = cg.generate(ad, platform, lang)
            conn.execute(
                """INSERT INTO outputs (ad_id, platform, language, headline, caption, hashtags,
                   story_text, post_text, video_ideas) VALUES (?,?,?,?,?,?,?,?,?)""",
                (ad_id, platform, lang, c["headline"], c["caption"], json.dumps(c["hashtags"], ensure_ascii=False),
                 c["story_text"], c["post_text"], json.dumps(c["video_ideas"], ensure_ascii=False)),
            )
    conn.commit()


def load_outputs(ad_id):
    rows = db().execute("SELECT * FROM outputs WHERE ad_id = ?", (ad_id,)).fetchall()
    return {(r["platform"], r["language"]): r for r in rows}


def load_accounts():
    rows = db().execute("SELECT platform, account_id, name, connected_at FROM accounts").fetchall()
    return {r["platform"]: r for r in rows}


def save_account(platform, account_id, name, token, refresh=None, expires_at=None):
    conn = db()
    conn.execute(
        """INSERT INTO accounts (platform, account_id, name, access_token, refresh_token, expires_at, connected_at)
           VALUES (?,?,?,?,?,?,?)
           ON CONFLICT(platform) DO UPDATE SET account_id=excluded.account_id, name=excluded.name,
             access_token=excluded.access_token, refresh_token=excluded.refresh_token,
             expires_at=excluded.expires_at, connected_at=excluded.connected_at""",
        (platform, account_id, name, token, refresh, expires_at, datetime.now().isoformat(timespec="seconds")),
    )
    conn.commit()


def redirect_uri(platform):
    return f"{public_base_url()}/connect/{platform}/callback"


# ---------------------------------------------------------------- dashboard

@app.get("/")
def dashboard():
    conn = db()
    stats = {
        "ads": conn.execute("SELECT COUNT(*) FROM ads").fetchone()[0],
        "published": conn.execute("SELECT COUNT(*) FROM publications WHERE status='published'").fetchone()[0],
        "failed": conn.execute("SELECT COUNT(*) FROM publications WHERE status='failed'").fetchone()[0],
        "accounts": conn.execute("SELECT COUNT(*) FROM accounts").fetchone()[0],
    }
    views_rows = conn.execute("""
        SELECT p.platform, COALESCE(SUM(v.views), 0) AS total
        FROM publications p
        JOIN (SELECT publication_id, MAX(id) AS last_id FROM view_stats GROUP BY publication_id) lv
             ON lv.publication_id = p.id
        JOIN view_stats v ON v.id = lv.last_id
        GROUP BY p.platform
    """).fetchall()
    views = {r["platform"]: r["total"] for r in views_rows}
    recent = conn.execute("SELECT * FROM ads ORDER BY id DESC LIMIT 5").fetchall()
    return render_template("index.html", title="داشبورد", stats=stats, views=views,
                           recent=recent, accounts=load_accounts())


# ---------------------------------------------------------------- ads

@app.get("/ads")
def ads_list():
    ads = db().execute("""
        SELECT a.*, (SELECT COUNT(*) FROM publications p WHERE p.ad_id = a.id AND p.status='published') AS published_count
        FROM ads a ORDER BY a.id DESC
    """).fetchall()
    return render_template("ads.html", title="تبلیغات", ads=ads)


@app.get("/ads/new")
def ad_new():
    return render_template("ad_new.html", title="تبلیغ جدید")


@app.post("/ads")
def ad_create():
    form = request.form
    title = form.get("title", "").strip()
    base_text = form.get("base_text", "").strip()
    try:
        media_name, media_type = save_upload(request.files.get("media"))
    except ValueError as exc:
        flash(str(exc), "error")
        return redirect(url_for("ad_new"))
    if not media_name and not base_text:
        flash("حداقل یک متن، عکس یا ویدیو وارد کنید.", "error")
        return redirect(url_for("ad_new"))

    conn = db()
    cur = conn.execute(
        """INSERT INTO ads (title, service, destination, price, phone, base_text, media_name, media_type, created_at)
           VALUES (?,?,?,?,?,?,?,?,?)""",
        (title or f"تبلیغ {datetime.now():%Y-%m-%d %H:%M}", form.get("service", "flight"),
         form.get("destination", "").strip(), form.get("price", "").strip(), form.get("phone", "").strip(),
         base_text, media_name, media_type, datetime.now().isoformat(timespec="seconds")),
    )
    conn.commit()
    generate_outputs(cur.lastrowid)
    flash("تبلیغ ساخته شد و متن‌ها برای هر سه شبکه آماده است.", "success")
    return redirect(url_for("ad_detail", ad_id=cur.lastrowid))


@app.get("/ads/<int:ad_id>")
def ad_detail(ad_id):
    ad = get_ad_or_404(ad_id)
    generate_outputs(ad_id)  # fills any missing platform/language rows
    outputs = load_outputs(ad_id)
    publications = db().execute(
        "SELECT * FROM publications WHERE ad_id=? ORDER BY id DESC", (ad_id,)
    ).fetchall()
    return render_template("ad_detail.html", title=ad["title"], ad=ad, outputs=outputs,
                           accounts=load_accounts(), publications=publications,
                           media_url=media_public_url(ad["media_name"]))


@app.post("/ads/<int:ad_id>/delete")
def ad_delete(ad_id):
    ad = get_ad_or_404(ad_id)
    db().execute("DELETE FROM ads WHERE id=?", (ad_id,))
    db().commit()
    if ad["media_name"]:
        try:
            (UPLOAD_DIR / ad["media_name"]).unlink()
        except FileNotFoundError:
            pass
    flash("تبلیغ حذف شد.", "success")
    return redirect(url_for("ads_list"))


@app.post("/ads/<int:ad_id>/regenerate")
def ad_regenerate(ad_id):
    get_ad_or_404(ad_id)
    generate_outputs(ad_id, replace=True)
    flash("متن‌ها دوباره ساخته شد (ویرایش‌های قبلی جایگزین شد).", "success")
    return redirect(url_for("ad_detail", ad_id=ad_id))


@app.post("/outputs/<int:output_id>")
def output_update(output_id):
    row = db().execute("SELECT * FROM outputs WHERE id=?", (output_id,)).fetchone()
    if row is None:
        abort(404)
    f = request.form
    hashtags = [t for t in f.get("hashtags", "").split() if t.startswith("#")]
    ideas = [line.strip() for line in f.get("video_ideas", "").splitlines() if line.strip()]
    db().execute(
        """UPDATE outputs SET headline=?, caption=?, hashtags=?, story_text=?, post_text=?, video_ideas=?
           WHERE id=?""",
        (f.get("headline", "").strip(), f.get("caption", "").strip(),
         json.dumps(hashtags, ensure_ascii=False), f.get("story_text", "").strip(),
         f.get("post_text", "").strip(), json.dumps(ideas, ensure_ascii=False), output_id),
    )
    db().commit()
    flash("تغییرات ذخیره شد.", "success")
    return redirect(url_for("ad_detail", ad_id=row["ad_id"]) + f"#{row['platform']}")


# ---------------------------------------------------------------- publishing

@app.post("/ads/<int:ad_id>/publish")
def ad_publish(ad_id):
    ad = dict(get_ad_or_404(ad_id))
    platform = request.form.get("platform")
    lang = request.form.get("language", "dr")
    if platform not in PLATFORMS or lang not in LANGS:
        abort(400)
    conn = db()
    output = conn.execute("SELECT * FROM outputs WHERE ad_id=? AND platform=? AND language=?",
                          (ad_id, platform, lang)).fetchone()
    account = conn.execute("SELECT * FROM accounts WHERE platform=?", (platform,)).fetchone()
    if output is None:
        flash("متن این شبکه پیدا نشد.", "error")
        return redirect(url_for("ad_detail", ad_id=ad_id))
    if account is None:
        flash(f"اول حساب {PLATFORM_LABELS[platform]} را در بخش اتصال حساب‌ها وصل کنید.", "error")
        return redirect(url_for("connections"))

    acc = dict(account)
    status, external_id, error = "published", None, None
    try:
        # Refresh the TikTok token shortly before it expires.
        if platform == "tiktok" and acc["refresh_token"] and acc["expires_at"] and time.time() > acc["expires_at"] - 300:
            fresh = social.tiktok_refresh(acc["refresh_token"])
            save_account("tiktok", acc["account_id"], acc["name"], fresh["access_token"],
                         fresh["refresh_token"], fresh["expires_at"])
            acc.update(access_token=fresh["access_token"])

        media_path = str(UPLOAD_DIR / ad["media_name"]) if ad["media_name"] else None
        external_id = social.publish(platform, acc, dict(output), ad, media_path,
                                     media_public_url(ad["media_name"]))
    except social.SocialError as exc:
        status, error = "failed", str(exc)
    except Exception as exc:  # network or unexpected errors are recorded, not crashed
        status, error = "failed", f"خطای غیرمنتظره: {exc}"

    conn.execute(
        "INSERT INTO publications (ad_id, platform, language, status, external_id, error, published_at) VALUES (?,?,?,?,?,?,?)",
        (ad_id, platform, lang, status, external_id, error, datetime.now().isoformat(timespec="seconds")),
    )
    conn.commit()
    if status == "published":
        flash(f"با موفقیت در {PLATFORM_LABELS[platform]} نشر شد.", "success")
    else:
        flash(f"نشر در {PLATFORM_LABELS[platform]} ناموفق بود: {error}", "error")
    return redirect(url_for("ad_detail", ad_id=ad_id) + f"#{platform}")


# ---------------------------------------------------------------- connections

@app.get("/connections")
def connections():
    return render_template("connections.html", title="اتصال حساب‌ها", accounts=load_accounts(),
                           meta_ready=bool(os.environ.get("META_APP_ID")),
                           tiktok_ready=bool(os.environ.get("TIKTOK_CLIENT_KEY")))


@app.get("/connect/meta")
def connect_meta():
    state = uuid.uuid4().hex
    session["oauth_state"] = state
    try:
        return redirect(social.meta_login_url(redirect_uri("meta"), state))
    except social.SocialError as exc:
        flash(str(exc), "error")
        return redirect(url_for("connections"))


@app.get("/connect/meta/callback")
def meta_callback():
    if request.args.get("state") != session.pop("oauth_state", None):
        flash("درخواست اتصال نامعتبر است. دوباره تلاش کنید.", "error")
        return redirect(url_for("connections"))
    if "error" in request.args or "code" not in request.args:
        flash("اتصال به Facebook لغو شد.", "error")
        return redirect(url_for("connections"))
    try:
        pages = social.meta_exchange(request.args["code"], redirect_uri("meta"))
    except social.SocialError as exc:
        flash(str(exc), "error")
        return redirect(url_for("connections"))
    # Prefer a Page that has a linked Instagram Business account.
    page = next((p for p in pages if p.get("instagram_business_account")), pages[0])
    save_account("facebook", page["id"], page["name"], page["access_token"])
    ig = page.get("instagram_business_account")
    if ig:
        save_account("instagram", ig["id"], ig.get("username") or page["name"], page["access_token"])
        flash(f"صفحه‌ی {page['name']} و حساب Instagram متصل شد.", "success")
    else:
        flash(f"صفحه‌ی {page['name']} متصل شد. برای Instagram، حساب Business را به همین صفحه وصل کنید.", "success")
    return redirect(url_for("connections"))


@app.get("/connect/tiktok")
def connect_tiktok():
    state = uuid.uuid4().hex
    session["oauth_state"] = state
    try:
        return redirect(social.tiktok_login_url(redirect_uri("tiktok"), state))
    except social.SocialError as exc:
        flash(str(exc), "error")
        return redirect(url_for("connections"))


@app.get("/connect/tiktok/callback")
def tiktok_callback():
    if request.args.get("state") != session.pop("oauth_state", None):
        flash("درخواست اتصال نامعتبر است. دوباره تلاش کنید.", "error")
        return redirect(url_for("connections"))
    if "code" not in request.args:
        flash("اتصال به TikTok لغو شد.", "error")
        return redirect(url_for("connections"))
    try:
        token = social.tiktok_exchange(request.args["code"], redirect_uri("tiktok"))
    except social.SocialError as exc:
        flash(str(exc), "error")
        return redirect(url_for("connections"))
    save_account("tiktok", token["open_id"], token["name"], token["access_token"],
                 token["refresh_token"], token["expires_at"])
    flash("حساب TikTok متصل شد.", "success")
    return redirect(url_for("connections"))


@app.post("/connections/<platform>/disconnect")
def disconnect(platform):
    if platform not in ("facebook", "instagram", "tiktok"):
        abort(404)
    if platform == "facebook":  # Facebook and Instagram share one login
        db().execute("DELETE FROM accounts WHERE platform IN ('facebook', 'instagram')")
    else:
        db().execute("DELETE FROM accounts WHERE platform=?", (platform,))
    db().commit()
    flash("اتصال حذف شد.", "success")
    return redirect(url_for("connections"))


# ---------------------------------------------------------------- analytics

@app.get("/analytics")
def analytics():
    rows = db().execute("""
        SELECT p.*, a.title,
          (SELECT v.views FROM view_stats v WHERE v.publication_id = p.id ORDER BY v.id DESC LIMIT 1) AS views,
          (SELECT v.checked_at FROM view_stats v WHERE v.publication_id = p.id ORDER BY v.id DESC LIMIT 1) AS checked_at
        FROM publications p JOIN ads a ON a.id = p.ad_id
        ORDER BY p.id DESC
    """).fetchall()
    totals = {}
    for r in rows:
        if r["views"] is not None:
            totals[r["platform"]] = totals.get(r["platform"], 0) + r["views"]
    return render_template("analytics.html", title="گزارش بازدیدها", rows=rows, totals=totals)


@app.post("/analytics/refresh")
def analytics_refresh():
    conn = db()
    accounts = load_accounts()
    rows = conn.execute("SELECT * FROM publications WHERE status='published' AND external_id IS NOT NULL").fetchall()
    updated, errors = 0, 0
    for pub in rows:
        account = conn.execute("SELECT * FROM accounts WHERE platform=?", (pub["platform"],)).fetchone()
        if account is None:
            continue
        try:
            views = social.fetch_views(pub["platform"], dict(account), pub["external_id"])
        except Exception:
            errors += 1
            continue
        if views is not None:
            conn.execute("INSERT INTO view_stats (publication_id, views, checked_at) VALUES (?,?,?)",
                         (pub["id"], views, datetime.now().isoformat(timespec="seconds")))
            updated += 1
    conn.commit()
    flash(f"{updated} گزارش به‌روز شد." + (f" {errors} خطا رخ داد." if errors else ""), "success" if not errors else "error")
    return redirect(url_for("analytics"))


# ---------------------------------------------------------------- media

@app.get("/media/<path:name>")
def media(name):
    return send_from_directory(UPLOAD_DIR, name)


if __name__ == "__main__":
    app.run(debug=os.environ.get("FLASK_DEBUG") == "1", port=int(os.environ.get("PORT", 5000)))

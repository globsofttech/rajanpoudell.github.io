import hashlib
import hmac
import os
import re
import time
from datetime import datetime, timezone
from functools import wraps
from urllib.parse import urlparse

import certifi
from bson import ObjectId
from bson.errors import InvalidId
from dotenv import load_dotenv
from flask import (
    Flask,
    Response,
    abort,
    jsonify,
    redirect,
    render_template,
    request,
    send_from_directory,
    session,
    url_for,
)
from pymongo import DESCENDING, MongoClient

load_dotenv()

app = Flask(__name__, static_folder="static", template_folder="templates")

# Stable secret key even across serverless cold starts when SECRET_KEY isn't explicitly set
_env_secret = os.environ.get("SECRET_KEY", "").strip()
if _env_secret:
    app.secret_key = _env_secret
else:
    _seed = (
        os.environ.get("ADMIN_USERNAME", "rajan")
        + ":"
        + os.environ.get("ADMIN_PASSWORD", "default-seed")
        + ":rajan-poudel-portfolio"
    )
    app.secret_key = hashlib.sha256(_seed.encode("utf-8")).hexdigest()

app.config.update(
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=os.environ.get("VERCEL", "") == "1",
    PERMANENT_SESSION_LIFETIME=60 * 60 * 24 * 7,
)

SITE_URL = os.environ.get("SITE_URL", "https://rajan-poudel.com.np").rstrip("/")
ASSET_VERSION = os.environ.get("ASSET_VERSION", "20261221")
PUBLIC_CACHE_TTL = 60  # seconds

_mongo_client = None
_mongo_last_ok = 0.0
_public_cache = {}


def invalidate_public_cache():
    """Clear cached public OncoCare queries after admin changes."""
    _public_cache.clear()


def _get_cached_oncocare_summary():
    now = time.monotonic()
    hit = _public_cache.get("summary")
    if hit and (now - hit["ts"]) < PUBLIC_CACHE_TTL:
        return hit["data"]

    db, _ = get_db()
    data = {
        "latest_articles": [],
        "primary_treatment": None,
        "article_count": 0,
        "db_connected": db is not None,
    }
    if db is not None:
        try:
            data["article_count"] = db.oncocare_articles.count_documents({})
            cursor = db.oncocare_articles.find().sort(
                [("read_date", DESCENDING), ("created_at", DESCENDING)]
            ).limit(3)
            data["latest_articles"] = [serialize_doc(doc) for doc in cursor]

            primary_doc = db.oncocare_treatments.find_one(
                {"is_primary": True}, sort=[("updated_at", DESCENDING)]
            )
            if not primary_doc:
                primary_doc = db.oncocare_treatments.find_one(sort=[("updated_at", DESCENDING)])
            if primary_doc:
                data["primary_treatment"] = serialize_doc(primary_doc)
        except Exception:
            invalidate_mongo_client()
            data["db_connected"] = False

    _public_cache["summary"] = {"ts": now, "data": data}
    return data


def _get_cached_oncocare_full():
    now = time.monotonic()
    hit = _public_cache.get("full")
    if hit and (now - hit["ts"]) < PUBLIC_CACHE_TTL:
        return hit["data"]

    db, db_err = get_db()
    data = {
        "articles": [],
        "treatments": [],
        "primary_treatment": None,
        "cancer_types": [],
        "db_connected": db is not None,
        "db_error": db_err,
    }
    if db is not None:
        try:
            articles = [
                serialize_doc(doc)
                for doc in db.oncocare_articles.find().sort(
                    [("read_date", DESCENDING), ("created_at", DESCENDING)]
                )
            ]
            treatments = [
                serialize_doc(doc)
                for doc in db.oncocare_treatments.find().sort(
                    [("is_primary", DESCENDING), ("updated_at", DESCENDING)]
                )
            ]
            primary_treatment = next(
                (t for t in treatments if t.get("is_primary")),
                treatments[0] if treatments else None,
            )
            seen = set()
            cancer_types = []
            for a in articles:
                ct = (a.get("cancer_type") or "").strip()
                if ct and ct.lower() not in seen:
                    seen.add(ct.lower())
                    cancer_types.append(ct)
            data.update(
                {
                    "articles": articles,
                    "treatments": treatments,
                    "primary_treatment": primary_treatment,
                    "cancer_types": cancer_types,
                }
            )
        except Exception as exc:
            invalidate_mongo_client()
            data["db_connected"] = False
            data["db_error"] = f"MongoDB query failed: {exc}"

    _public_cache["full"] = {"ts": now, "data": data}
    return data


def invalidate_mongo_client():
    global _mongo_client, _mongo_last_ok
    _mongo_client = None
    _mongo_last_ok = 0.0


def get_db():
    """Return (db, error_message) using a cached MongoClient without pinging every request."""
    global _mongo_client, _mongo_last_ok
    uri = os.environ.get("MONGODB_URI", "").strip()
    if not uri:
        return None, "MONGODB_URI is not configured in environment variables."

    db_name = os.environ.get("MONGODB_DB_NAME", "rajan_portfolio").strip() or "rajan_portfolio"
    now = time.monotonic()
    try:
        if _mongo_client is None:
            _mongo_client = MongoClient(
                uri,
                tlsCAFile=certifi.where(),
                serverSelectionTimeoutMS=3000,
                connectTimeoutMS=3000,
                socketTimeoutMS=4000,
            )
            _mongo_client.admin.command("ping")
            _mongo_last_ok = now
        elif (now - _mongo_last_ok) > 120:
            _mongo_client.admin.command("ping")
            _mongo_last_ok = now
        return _mongo_client[db_name], None
    except Exception as exc:
        invalidate_mongo_client()
        return None, f"MongoDB connection failed: {exc}"


def safe_url(raw_url: str) -> str:
    """Allow only http/https URLs to prevent javascript: or data: injection."""
    cleaned = (raw_url or "").strip()
    if not cleaned:
        return ""
    parsed = urlparse(cleaned)
    if parsed.scheme in ("http", "https") and parsed.netloc:
        return cleaned
    return ""


def serialize_doc(doc: dict) -> dict:
    """Convert MongoDB ObjectId and datetime fields into JSON-safe primitives."""
    out = {}
    for key, val in doc.items():
        if key == "_id":
            out["id"] = str(val)
        elif isinstance(val, ObjectId):
            out[key] = str(val)
        elif isinstance(val, datetime):
            out[key] = val.astimezone(timezone.utc).isoformat()
        else:
            out[key] = val
    return out


def parse_object_id(raw_id: str):
    """Safely convert string ID into ObjectId, or return None."""
    try:
        return ObjectId(raw_id)
    except (InvalidId, TypeError):
        return None


def is_admin_authenticated() -> bool:
    return bool(session.get("admin_logged_in"))


def login_required(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        if not is_admin_authenticated():
            if request.path.startswith("/api/"):
                return jsonify({"ok": False, "error": "Authentication required."}), 401
            return redirect(url_for("admin_login"))
        return fn(*args, **kwargs)

    return wrapper


@app.context_processor
def inject_globals():
    return {
        "site_url": SITE_URL,
        "asset_v": ASSET_VERSION,
        "current_year": datetime.now(timezone.utc).year,
    }


@app.after_request
def add_security_and_seo_headers(response):
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    response.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")

    path = request.path or "/"
    if path.startswith("/admin") or path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-store, private"
        response.headers["X-Robots-Tag"] = "noindex, nofollow"
    elif path.startswith("/static/") or path.startswith("/assets/"):
        response.headers["Cache-Control"] = "public, max-age=31536000, immutable"
    elif path in ("/robots.txt", "/sitemap.xml", "/manifest.webmanifest"):
        response.headers.setdefault("Cache-Control", "public, max-age=3600")
    elif response.status_code == 200 and "text/html" in response.content_type:
        response.headers.setdefault(
            "Cache-Control", "public, max-age=300, stale-while-revalidate=86400"
        )
    return response


# ==============================================================================
# Public Pages & SEO Endpoints
# ==============================================================================

@app.route("/")
def index():
    summary = _get_cached_oncocare_summary()
    return render_template(
        "index.html",
        site_url=SITE_URL,
        latest_articles=summary["latest_articles"],
        primary_treatment=summary["primary_treatment"],
        article_count=summary["article_count"],
        db_connected=summary["db_connected"],
    )


@app.route("/about")
def about():
    summary = _get_cached_oncocare_summary()
    return render_template(
        "about.html",
        site_url=SITE_URL,
        article_count=summary["article_count"],
    )


@app.route("/about/")
def about_trailing_redirect():
    return redirect(url_for("about"), code=301)


@app.route("/skills")
def skills():
    return render_template("skills.html", site_url=SITE_URL)


@app.route("/skills/")
def skills_trailing_redirect():
    return redirect(url_for("skills"), code=301)


@app.route("/contact")
def contact():
    return render_template("contact.html", site_url=SITE_URL)


@app.route("/contact/")
def contact_trailing_redirect():
    return redirect(url_for("contact"), code=301)


@app.route("/dr-rajan-poudel")
@app.route("/dr-rajan-poudel/")
@app.route("/rajan-poudel")
@app.route("/rajan-poudel/")
@app.route("/home")
@app.route("/home/")
@app.route("/index.html")
def canonical_home_redirect():
    """Canonical 301 redirect so legacy/alternate branded URLs resolve cleanly to home."""
    return redirect(url_for("index"), code=301)


@app.route("/oncocare")
def oncocare():
    data = _get_cached_oncocare_full()
    return render_template(
        "oncocare.html",
        site_url=SITE_URL,
        articles=data["articles"],
        treatments=data["treatments"],
        primary_treatment=data["primary_treatment"],
        cancer_types=data["cancer_types"],
        db_connected=data["db_connected"],
        db_error=data["db_error"],
    )


@app.route("/oncocare/")
def oncocare_trailing_redirect():
    return redirect(url_for("oncocare"), code=301)


@app.route("/assets/<path:filename>")
def legacy_assets(filename):
    """Preserve legacy /assets/... URLs indexed by Google (photo, favicon, CV)."""
    return send_from_directory(app.static_folder, filename, max_age=31536000)


@app.route("/robots.txt")
def robots_txt():
    content = (
        "User-agent: *\n"
        "Allow: /\n"
        "Allow: /about\n"
        "Allow: /skills\n"
        "Allow: /oncocare\n"
        "Allow: /contact\n"
        "Allow: /static/\n"
        "Disallow: /admin\n"
        "Disallow: /admin/\n"
        "Disallow: /api/\n\n"
        f"Sitemap: {SITE_URL}/sitemap.xml\n"
    )
    return Response(content, mimetype="text/plain")


@app.route("/sitemap.xml")
def sitemap_xml():
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    xml = f"""<?xml version="1.0" encoding="UTF-8"?>
<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9"
        xmlns:image="http://www.google.com/schemas/sitemap-image/1.1">
  <url>
    <loc>{SITE_URL}/</loc>
    <lastmod>{today}</lastmod>
    <changefreq>weekly</changefreq>
    <priority>1.0</priority>
    <image:image>
      <image:loc>{SITE_URL}/static/img/rajan-about.jpg</image:loc>
      <image:title>Rajan Poudel (Dr. Rajan Poudel) - MBBS Student &amp; Software Developer in Nepal</image:title>
      <image:caption>Rajan Poudel, MBBS scholar at Chitwan Medical College, founder of GlobSoft Tech, and creator of OncoCare in Nepal</image:caption>
    </image:image>
    <image:image>
      <image:loc>{SITE_URL}/static/img/rajan-og.jpg</image:loc>
      <image:title>Rajan Poudel | Dr. Rajan Poudel Official Portfolio</image:title>
    </image:image>
  </url>
  <url>
    <loc>{SITE_URL}/about</loc>
    <lastmod>{today}</lastmod>
    <changefreq>monthly</changefreq>
    <priority>0.9</priority>
    <image:image>
      <image:loc>{SITE_URL}/static/img/rajan-about.jpg</image:loc>
      <image:title>About Rajan Poudel (Dr. Rajan Poudel)</image:title>
    </image:image>
  </url>
  <url>
    <loc>{SITE_URL}/skills</loc>
    <lastmod>{today}</lastmod>
    <changefreq>monthly</changefreq>
    <priority>0.9</priority>
  </url>
  <url>
    <loc>{SITE_URL}/oncocare</loc>
    <lastmod>{today}</lastmod>
    <changefreq>daily</changefreq>
    <priority>0.9</priority>
  </url>
  <url>
    <loc>{SITE_URL}/contact</loc>
    <lastmod>{today}</lastmod>
    <changefreq>monthly</changefreq>
    <priority>0.8</priority>
  </url>
  <url>
    <loc>{SITE_URL}/static/Rajan-Poudel-cv.pdf</loc>
    <lastmod>{today}</lastmod>
    <changefreq>monthly</changefreq>
    <priority>0.6</priority>
  </url>
</urlset>"""
    return Response(xml, mimetype="application/xml")


@app.route("/manifest.webmanifest")
def webmanifest():
    manifest = {
        "name": "Rajan Poudel | Dr. Rajan Poudel — MBBS, OncoCare & Dev",
        "short_name": "Rajan Poudel",
        "description": "Official portfolio of Rajan Poudel (Dr. Rajan Poudel) — MBBS student at Chitwan Medical College, OncoCare cancer notes, and software developer in Nepal.",
        "start_url": "/",
        "display": "standalone",
        "background_color": "#F5F8F8",
        "theme_color": "#0D7377",
        "icons": [
            {
                "src": "/static/img/icon-192.png",
                "sizes": "192x192",
                "type": "image/png",
            },
            {
                "src": "/static/img/apple-touch-icon.png",
                "sizes": "180x180",
                "type": "image/png",
            },
        ],
    }
    return jsonify(manifest)


@app.errorhandler(404)
def page_not_found(_err):
    return render_template("404.html", site_url=SITE_URL), 404


# ==============================================================================
# Public Contact API (4-Step Minimal Form)
# ==============================================================================

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


@app.route("/api/contact", methods=["POST"])
def submit_contact():
    data = request.get_json(silent=True) or {}
    name = (data.get("name") or "").strip()
    email = (data.get("email") or "").strip()
    topic = (data.get("topic") or "General Inquiry").strip()
    article_ref = (data.get("article_ref") or "").strip()
    message = (data.get("message") or "").strip()

    if len(name) < 2 or len(name) > 120:
        return jsonify({"ok": False, "error": "Please enter your name (2-120 characters)."}), 400
    if not EMAIL_RE.match(email) or len(email) > 180:
        return jsonify({"ok": False, "error": "Please enter a valid email address."}), 400
    if len(message) < 3 or len(message) > 3000:
        return jsonify({"ok": False, "error": "Please enter a short message (3-3000 characters)."}), 400

    db, db_err = get_db()
    if db is None:
        return jsonify(
            {
                "ok": False,
                "error": "Message service is temporarily offline (database not configured). Please email info@rajan-poudel.com.np.",
            }
        ), 503

    doc = {
        "name": name,
        "email": email,
        "topic": topic[:80],
        "article_ref": article_ref[:200],
        "message": message,
        "status": "unread",
        "admin_reply": "",
        "created_at": datetime.now(timezone.utc),
    }

    result = db.contacts.insert_one(doc)
    return jsonify(
        {
            "ok": True,
            "id": str(result.inserted_id),
            "message": "Your message has been delivered to Dr. Rajan Poudel.",
        }
    ), 201


# ==============================================================================
# Admin Authentication & Dashboard
# ==============================================================================

@app.route("/admin/login", methods=["GET", "POST"])
def admin_login():
    if is_admin_authenticated():
        return redirect(url_for("admin_dashboard"))

    error = None
    env_username = os.environ.get("ADMIN_USERNAME", "").strip()
    env_password = os.environ.get("ADMIN_PASSWORD", "").strip()
    env_configured = bool(env_username and env_password)

    if request.method == "POST":
        if not env_configured:
            error = "Admin credentials are not set in environment variables (ADMIN_USERNAME / ADMIN_PASSWORD)."
        else:
            username = (request.form.get("username") or "").strip()
            password = request.form.get("password") or ""
            user_ok = hmac.compare_digest(username.encode("utf-8"), env_username.encode("utf-8"))
            pass_ok = hmac.compare_digest(password.encode("utf-8"), env_password.encode("utf-8"))

            if user_ok and pass_ok:
                session.permanent = True
                session["admin_logged_in"] = True
                session["admin_user"] = env_username
                return redirect(url_for("admin_dashboard"))
            error = "Invalid username or password."

    return render_template(
        "admin_login.html",
        error=error,
        env_configured=env_configured,
    )


@app.route("/admin/logout")
def admin_logout():
    session.clear()
    return redirect(url_for("admin_login"))


@app.route("/admin")
@app.route("/admin/")
@login_required
def admin_dashboard():
    db, db_err = get_db()
    return render_template(
        "admin.html",
        admin_user=session.get("admin_user", "Admin"),
        db_connected=db is not None,
        db_error=db_err,
    )


# ==============================================================================
# Admin API Endpoints
# ==============================================================================

@app.route("/api/admin/overview", methods=["GET"])
@login_required
def admin_overview():
    db, db_err = get_db()
    if db is None:
        return jsonify({"ok": False, "db_connected": False, "error": db_err}), 503

    total_contacts = db.contacts.count_documents({})
    unread_contacts = db.contacts.count_documents({"status": "unread"})
    total_articles = db.oncocare_articles.count_documents({})
    total_treatments = db.oncocare_treatments.count_documents({})

    recent_contacts = [
        serialize_doc(doc)
        for doc in db.contacts.find().sort("created_at", DESCENDING).limit(5)
    ]
    recent_articles = [
        serialize_doc(doc)
        for doc in db.oncocare_articles.find().sort(
            [("read_date", DESCENDING), ("created_at", DESCENDING)]
        ).limit(5)
    ]
    primary_treatment = db.oncocare_treatments.find_one(
        {"is_primary": True}, sort=[("updated_at", DESCENDING)]
    )

    return jsonify(
        {
            "ok": True,
            "db_connected": True,
            "stats": {
                "total_contacts": total_contacts,
                "unread_contacts": unread_contacts,
                "total_articles": total_articles,
                "total_treatments": total_treatments,
            },
            "recent_contacts": recent_contacts,
            "recent_articles": recent_articles,
            "primary_treatment": serialize_doc(primary_treatment) if primary_treatment else None,
        }
    )


# --- Contact Responses CRUD ---

@app.route("/api/admin/contacts", methods=["GET"])
@login_required
def admin_list_contacts():
    db, db_err = get_db()
    if db is None:
        return jsonify({"ok": False, "error": db_err}), 503

    status_filter = (request.args.get("status") or "").strip()
    query = {}
    if status_filter in ("unread", "read", "replied"):
        query["status"] = status_filter

    docs = [
        serialize_doc(doc)
        for doc in db.contacts.find(query).sort("created_at", DESCENDING)
    ]
    return jsonify({"ok": True, "contacts": docs})


@app.route("/api/admin/contacts/<contact_id>", methods=["PATCH"])
@login_required
def admin_update_contact(contact_id):
    oid = parse_object_id(contact_id)
    if not oid:
        return jsonify({"ok": False, "error": "Invalid contact ID."}), 400

    db, db_err = get_db()
    if db is None:
        return jsonify({"ok": False, "error": db_err}), 503

    data = request.get_json(silent=True) or {}
    updates = {}

    if "status" in data and data["status"] in ("unread", "read", "replied"):
        updates["status"] = data["status"]
    if "admin_reply" in data:
        updates["admin_reply"] = str(data["admin_reply"])[:2000]
        if updates["admin_reply"].strip() and "status" not in updates:
            updates["status"] = "replied"

    if not updates:
        return jsonify({"ok": False, "error": "No valid fields to update."}), 400

    updates["updated_at"] = datetime.now(timezone.utc)
    res = db.contacts.update_one({"_id": oid}, {"$set": updates})
    if res.matched_count == 0:
        return jsonify({"ok": False, "error": "Contact not found."}), 404

    updated = db.contacts.find_one({"_id": oid})
    return jsonify({"ok": True, "contact": serialize_doc(updated)})


@app.route("/api/admin/contacts/<contact_id>", methods=["DELETE"])
@login_required
def admin_delete_contact(contact_id):
    oid = parse_object_id(contact_id)
    if not oid:
        return jsonify({"ok": False, "error": "Invalid contact ID."}), 400

    db, db_err = get_db()
    if db is None:
        return jsonify({"ok": False, "error": db_err}), 503

    res = db.contacts.delete_one({"_id": oid})
    if res.deleted_count == 0:
        return jsonify({"ok": False, "error": "Contact not found."}), 404
    return jsonify({"ok": True})


# --- OncoCare Daily Articles & Notes CRUD ---

@app.route("/api/admin/oncocare/articles", methods=["GET"])
@login_required
def admin_list_articles():
    db, db_err = get_db()
    if db is None:
        return jsonify({"ok": False, "error": db_err}), 503

    docs = [
        serialize_doc(doc)
        for doc in db.oncocare_articles.find().sort(
            [("read_date", DESCENDING), ("created_at", DESCENDING)]
        )
    ]
    return jsonify({"ok": True, "articles": docs})


@app.route("/api/admin/oncocare/articles", methods=["POST"])
@login_required
def admin_create_article():
    db, db_err = get_db()
    if db is None:
        return jsonify({"ok": False, "error": db_err}), 503

    data = request.get_json(silent=True) or {}
    title = (data.get("title") or "").strip()
    cancer_type = (data.get("cancer_type") or "General Oncology").strip()
    source_name = (data.get("source_name") or "").strip()
    source_url = safe_url(data.get("source_url") or "")
    short_note = (data.get("short_note") or "").strip()
    treatment_highlight = (data.get("treatment_highlight") or "").strip()
    read_date = (data.get("read_date") or "").strip() or datetime.now(timezone.utc).strftime("%Y-%m-%d")

    if len(title) < 3 or len(title) > 250:
        return jsonify({"ok": False, "error": "Article title is required (3-250 chars)."}), 400
    if len(short_note) < 3 or len(short_note) > 1000:
        return jsonify({"ok": False, "error": "Short clinical note is required (3-1000 chars)."}), 400

    doc = {
        "title": title,
        "cancer_type": cancer_type[:80],
        "source_name": source_name[:100],
        "source_url": source_url,
        "short_note": short_note,
        "treatment_highlight": treatment_highlight[:200],
        "read_date": read_date[:20],
        "created_at": datetime.now(timezone.utc),
    }

    res = db.oncocare_articles.insert_one(doc)
    invalidate_public_cache()
    created = db.oncocare_articles.find_one({"_id": res.inserted_id})
    return jsonify({"ok": True, "article": serialize_doc(created)}), 201


@app.route("/api/admin/oncocare/articles/<article_id>", methods=["PUT"])
@login_required
def admin_update_article(article_id):
    oid = parse_object_id(article_id)
    if not oid:
        return jsonify({"ok": False, "error": "Invalid article ID."}), 400

    db, db_err = get_db()
    if db is None:
        return jsonify({"ok": False, "error": db_err}), 503

    data = request.get_json(silent=True) or {}
    title = (data.get("title") or "").strip()
    short_note = (data.get("short_note") or "").strip()
    if len(title) < 3 or len(short_note) < 3:
        return jsonify({"ok": False, "error": "Title and short note are required."}), 400

    updates = {
        "title": title[:250],
        "cancer_type": (data.get("cancer_type") or "General Oncology").strip()[:80],
        "source_name": (data.get("source_name") or "").strip()[:100],
        "source_url": safe_url(data.get("source_url") or ""),
        "short_note": short_note[:1000],
        "treatment_highlight": (data.get("treatment_highlight") or "").strip()[:200],
        "read_date": (data.get("read_date") or "").strip()[:20] or datetime.now(timezone.utc).strftime("%Y-%m-%d"),
        "updated_at": datetime.now(timezone.utc),
    }

    res = db.oncocare_articles.update_one({"_id": oid}, {"$set": updates})
    if res.matched_count == 0:
        return jsonify({"ok": False, "error": "Article not found."}), 404

    invalidate_public_cache()
    updated = db.oncocare_articles.find_one({"_id": oid})
    return jsonify({"ok": True, "article": serialize_doc(updated)})


@app.route("/api/admin/oncocare/articles/<article_id>", methods=["DELETE"])
@login_required
def admin_delete_article(article_id):
    oid = parse_object_id(article_id)
    if not oid:
        return jsonify({"ok": False, "error": "Invalid article ID."}), 400

    db, db_err = get_db()
    if db is None:
        return jsonify({"ok": False, "error": db_err}), 503

    res = db.oncocare_articles.delete_one({"_id": oid})
    if res.deleted_count == 0:
        return jsonify({"ok": False, "error": "Article not found."}), 404
    invalidate_public_cache()
    return jsonify({"ok": True})


# --- OncoCare Most Effective Treatments CRUD ---

@app.route("/api/admin/oncocare/treatments", methods=["GET"])
@login_required
def admin_list_treatments():
    db, db_err = get_db()
    if db is None:
        return jsonify({"ok": False, "error": db_err}), 503

    docs = [
        serialize_doc(doc)
        for doc in db.oncocare_treatments.find().sort(
            [("is_primary", DESCENDING), ("updated_at", DESCENDING)]
        )
    ]
    return jsonify({"ok": True, "treatments": docs})


@app.route("/api/admin/oncocare/treatments", methods=["POST"])
@login_required
def admin_create_treatment():
    db, db_err = get_db()
    if db is None:
        return jsonify({"ok": False, "error": db_err}), 503

    data = request.get_json(silent=True) or {}
    treatment_name = (data.get("treatment_name") or "").strip()
    target_cancer = (data.get("target_cancer") or "").strip()
    efficacy_summary = (data.get("efficacy_summary") or "").strip()
    mechanism = (data.get("mechanism") or "").strip()
    evidence_source = (data.get("evidence_source") or "").strip()
    source_url = safe_url(data.get("source_url") or "")
    is_primary = bool(data.get("is_primary", True))

    if len(treatment_name) < 2 or len(efficacy_summary) < 3:
        return jsonify(
            {"ok": False, "error": "Treatment name and efficacy summary are required."}
        ), 400

    if is_primary:
        db.oncocare_treatments.update_many({}, {"$set": {"is_primary": False}})

    doc = {
        "treatment_name": treatment_name[:180],
        "target_cancer": target_cancer[:140] or "Multiple Malignancies",
        "efficacy_summary": efficacy_summary[:1000],
        "mechanism": mechanism[:400],
        "evidence_source": evidence_source[:180],
        "source_url": source_url,
        "is_primary": is_primary,
        "updated_at": datetime.now(timezone.utc),
    }

    res = db.oncocare_treatments.insert_one(doc)
    invalidate_public_cache()
    created = db.oncocare_treatments.find_one({"_id": res.inserted_id})
    return jsonify({"ok": True, "treatment": serialize_doc(created)}), 201


@app.route("/api/admin/oncocare/treatments/<treatment_id>", methods=["PUT"])
@login_required
def admin_update_treatment(treatment_id):
    oid = parse_object_id(treatment_id)
    if not oid:
        return jsonify({"ok": False, "error": "Invalid treatment ID."}), 400

    db, db_err = get_db()
    if db is None:
        return jsonify({"ok": False, "error": db_err}), 503

    data = request.get_json(silent=True) or {}
    treatment_name = (data.get("treatment_name") or "").strip()
    efficacy_summary = (data.get("efficacy_summary") or "").strip()
    if len(treatment_name) < 2 or len(efficacy_summary) < 3:
        return jsonify(
            {"ok": False, "error": "Treatment name and efficacy summary are required."}
        ), 400

    is_primary = bool(data.get("is_primary", False))
    if is_primary:
        db.oncocare_treatments.update_many(
            {"_id": {"$ne": oid}}, {"$set": {"is_primary": False}}
        )

    updates = {
        "treatment_name": treatment_name[:180],
        "target_cancer": (data.get("target_cancer") or "").strip()[:140] or "Multiple Malignancies",
        "efficacy_summary": efficacy_summary[:1000],
        "mechanism": (data.get("mechanism") or "").strip()[:400],
        "evidence_source": (data.get("evidence_source") or "").strip()[:180],
        "source_url": safe_url(data.get("source_url") or ""),
        "is_primary": is_primary,
        "updated_at": datetime.now(timezone.utc),
    }

    res = db.oncocare_treatments.update_one({"_id": oid}, {"$set": updates})
    if res.matched_count == 0:
        return jsonify({"ok": False, "error": "Treatment not found."}), 404

    invalidate_public_cache()
    updated = db.oncocare_treatments.find_one({"_id": oid})
    return jsonify({"ok": True, "treatment": serialize_doc(updated)})


@app.route("/api/admin/oncocare/treatments/<treatment_id>", methods=["DELETE"])
@login_required
def admin_delete_treatment(treatment_id):
    oid = parse_object_id(treatment_id)
    if not oid:
        return jsonify({"ok": False, "error": "Invalid treatment ID."}), 400

    db, db_err = get_db()
    if db is None:
        return jsonify({"ok": False, "error": db_err}), 503

    res = db.oncocare_treatments.delete_one({"_id": oid})
    if res.deleted_count == 0:
        return jsonify({"ok": False, "error": "Treatment not found."}), 404
    invalidate_public_cache()
    return jsonify({"ok": True})


if __name__ == "__main__":
    app.run(debug=True, host="0.0.0.0", port=5000)

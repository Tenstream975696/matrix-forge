import os
import json
import base64
import random
import smtplib
import sqlite3
import urllib.request
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
import psycopg2
try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass
try:
    import stripe
except ImportError:
    stripe = None
from flask import Flask, render_template, request, redirect, url_for, session, jsonify, send_from_directory
from werkzeug.security import generate_password_hash, check_password_hash

app = Flask(__name__)
app.secret_key = os.environ.get("FLASK_SECRET_KEY", "matrix_forge_super_secret_key")
app.config["MAX_CONTENT_LENGTH"] = 5 * 1024 * 1024  # 5MB max request size (per-file 2MB enforced in routes)

STRIPE_SECRET_KEY = os.environ.get("STRIPE_SECRET_KEY")
STRIPE_PUBLISHABLE_KEY = os.environ.get("STRIPE_PUBLISHABLE_KEY")
STRIPE_WEBHOOK_SECRET = os.environ.get("STRIPE_WEBHOOK_SECRET")
SALE_WEBHOOK_URL = os.environ.get("SALE_WEBHOOK_URL")
MAIL_USERNAME = os.environ.get("MAIL_USERNAME", "matrixforge1@gmail.com")
MAIL_PASSWORD = os.environ.get("MAIL_PASSWORD")

if stripe and STRIPE_SECRET_KEY:
    stripe.api_key = STRIPE_SECRET_KEY

MAX_MEDIA_BYTES = 2 * 1024 * 1024
ALLOWED_IMAGE_MIMES = {"image/png", "image/jpeg", "image/jpg", "image/webp", "image/gif"}
ALLOWED_AUDIO_MIMES = {"audio/webm", "audio/ogg", "audio/mpeg", "audio/mp3", "audio/wav", "audio/x-wav", "audio/wave"}

DATABASE_URL = os.environ.get("DATABASE_URL")

GAME_CATALOG = {
    "grid": {
        "slug": "grid",
        "short_code": "GRID // 2D",
        "title": "GRID - The Factory Game",
        "description": "A highly-optimized 2D logistical automation engine. Structure complex pipeline arrays and manage resource throughput loops.",
        "price_pence": 299,
        "download_url": "/download/full/grid",
        "demo_url": "/static/downloads/grid_demo.zip"
    },
    "neon_harbor": {
        "slug": "neon_harbor",
        "short_code": "NEON // CITY",
        "title": "Neon Harbor",
        "description": "Tear through a sprawling neon-lit open city in top-down high-speed chases, carjacks, and harbor shootouts. Hit the garage for upgrades, pop nitro, and outrun the heat.",
        "price_pence": 299,
        "download_url": "/download/full/neon_harbor",
        "demo_url": "/static/downloads/neon_harbor_demo.zip"
    }
}

def get_db_connection():
    if DATABASE_URL:
        return psycopg2.connect(DATABASE_URL)
    return sqlite3.connect("users.db")

def init_db():
    conn = get_db_connection()
    c = conn.cursor()
    if DATABASE_URL:
        c.execute("""
            CREATE TABLE IF NOT EXISTS users (
                id SERIAL PRIMARY KEY,
                username TEXT UNIQUE NOT NULL,
                email TEXT UNIQUE NOT NULL,
                password TEXT NOT NULL,
                has_paid INTEGER DEFAULT 0,
                pfp_data TEXT,
                recovery_pin TEXT
            )
        """)
        c.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS pfp_data TEXT")
        c.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS recovery_pin TEXT")
        c.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS owned_games TEXT DEFAULT ''")
        c.execute("""
            CREATE TABLE IF NOT EXISTS password_reset_otps (
                id SERIAL PRIMARY KEY,
                email TEXT NOT NULL,
                otp_hash TEXT NOT NULL,
                expires_at TEXT NOT NULL
            )
        """)
        c.execute("""
            CREATE TABLE IF NOT EXISTS friends (
                id SERIAL PRIMARY KEY,
                user_username TEXT NOT NULL,
                friend_username TEXT NOT NULL,
                status TEXT DEFAULT 'pending',
                UNIQUE(user_username, friend_username)
            )
        """)
        c.execute("""
            CREATE TABLE IF NOT EXISTS blocks (
                id SERIAL PRIMARY KEY,
                blocker_username TEXT NOT NULL,
                blocked_username TEXT NOT NULL,
                UNIQUE(blocker_username, blocked_username)
            )
        """)
        c.execute("""
            CREATE TABLE IF NOT EXISTS user_games (
                id SERIAL PRIMARY KEY,
                username TEXT NOT NULL,
                game_slug TEXT NOT NULL,
                UNIQUE(username, game_slug)
            )
        """)
        c.execute("""
            CREATE TABLE IF NOT EXISTS messages (
                id SERIAL PRIMARY KEY,
                sender_username TEXT NOT NULL,
                receiver_username TEXT NOT NULL,
                content TEXT NOT NULL DEFAULT '',
                image_data TEXT,
                audio_data TEXT,
                is_read INTEGER DEFAULT 0,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        c.execute("ALTER TABLE messages ADD COLUMN IF NOT EXISTS image_data TEXT")
        c.execute("ALTER TABLE messages ADD COLUMN IF NOT EXISTS audio_data TEXT")
        c.execute("""
            INSERT INTO user_games (username, game_slug)
            SELECT username, 'grid' FROM users WHERE has_paid = 1 OR username = 'hussain975696'
            ON CONFLICT DO NOTHING
        """)
    else:
        c.execute("""
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT UNIQUE NOT NULL,
                email TEXT UNIQUE NOT NULL,
                password TEXT NOT NULL,
                has_paid INTEGER DEFAULT 0,
                pfp_data TEXT,
                recovery_pin TEXT
            )
        """)
        c.execute("PRAGMA table_info(users)")
        user_cols = {row[1] for row in c.fetchall()}
        if "recovery_pin" not in user_cols:
            c.execute("ALTER TABLE users ADD COLUMN recovery_pin TEXT")
        if "owned_games" not in user_cols:
            c.execute("ALTER TABLE users ADD COLUMN owned_games TEXT DEFAULT ''")
        c.execute("""
            CREATE TABLE IF NOT EXISTS password_reset_otps (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                email TEXT NOT NULL,
                otp_hash TEXT NOT NULL,
                expires_at TEXT NOT NULL
            )
        """)
        c.execute("""
            CREATE TABLE IF NOT EXISTS friends (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_username TEXT NOT NULL,
                friend_username TEXT NOT NULL,
                status TEXT DEFAULT 'pending',
                UNIQUE(user_username, friend_username)
            )
        """)
        c.execute("""
            CREATE TABLE IF NOT EXISTS blocks (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                blocker_username TEXT NOT NULL,
                blocked_username TEXT NOT NULL,
                UNIQUE(blocker_username, blocked_username)
            )
        """)
        c.execute("""
            CREATE TABLE IF NOT EXISTS user_games (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT NOT NULL,
                game_slug TEXT NOT NULL,
                UNIQUE(username, game_slug)
            )
        """)
        c.execute("""
            CREATE TABLE IF NOT EXISTS messages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                sender_username TEXT NOT NULL,
                receiver_username TEXT NOT NULL,
                content TEXT NOT NULL DEFAULT '',
                image_data TEXT,
                audio_data TEXT,
                is_read INTEGER DEFAULT 0,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        c.execute("PRAGMA table_info(messages)")
        msg_cols = {row[1] for row in c.fetchall()}
        if "image_data" not in msg_cols:
            c.execute("ALTER TABLE messages ADD COLUMN image_data TEXT")
        if "audio_data" not in msg_cols:
            c.execute("ALTER TABLE messages ADD COLUMN audio_data TEXT")
        c.execute("""
            INSERT OR IGNORE INTO user_games (username, game_slug)
            SELECT username, 'grid' FROM users WHERE has_paid = 1 OR username = 'hussain975696'
        """)
    conn.commit()
    conn.close()

init_db()

def get_unread_total(current_user):
    conn = get_db_connection()
    c = conn.cursor()
    p = "%s" if DATABASE_URL else "?"
    c.execute(f"""
        SELECT COUNT(*) FROM friends
        WHERE friend_username = {p} AND status = 'pending'
          AND user_username NOT IN (
              SELECT blocked_username FROM blocks WHERE blocker_username = {p}
              UNION
              SELECT blocker_username FROM blocks WHERE blocked_username = {p}
          )
    """, (current_user, current_user, current_user))
    pending_requests = c.fetchone()[0] or 0
    c.execute(f"""
        SELECT COUNT(*) FROM messages
        WHERE receiver_username = {p} AND is_read = 0
          AND sender_username NOT IN (
              SELECT blocked_username FROM blocks WHERE blocker_username = {p}
              UNION
              SELECT blocker_username FROM blocks WHERE blocked_username = {p}
          )
    """, (current_user, current_user, current_user))
    unread_messages = c.fetchone()[0] or 0
    conn.close()
    return pending_requests + unread_messages

@app.context_processor
def inject_unread_total():
    if "username" in session:
        return dict(unread_total=get_unread_total(session["username"]))
    return dict(unread_total=0)

@app.route("/api/unread_count")
def api_unread_count():
    if "username" not in session:
        return jsonify({"unread_total": 0}), 401
    return jsonify({"unread_total": get_unread_total(session["username"])})

def get_user_games(target_username):
    conn = get_db_connection()
    c = conn.cursor()
    p = "%s" if DATABASE_URL else "?"
    c.execute(f"SELECT game_slug FROM user_games WHERE username = {p}", (target_username,))
    slugs = {row[0] for row in c.fetchall()}
    c.execute(f"SELECT owned_games FROM users WHERE username = {p}", (target_username,))
    row = c.fetchone()
    if row and row[0]:
        for item in row[0].split(","):
            s = item.strip()
            if s:
                slugs.add(s)
    conn.close()
    return [GAME_CATALOG[s] for s in sorted(slugs) if s in GAME_CATALOG]


def unlock_game_for_user(username, game_slug):
    if game_slug not in GAME_CATALOG or not username:
        return
    conn = get_db_connection()
    c = conn.cursor()
    p = "%s" if DATABASE_URL else "?"
    if DATABASE_URL:
        c.execute(
            "INSERT INTO user_games (username, game_slug) VALUES (%s, %s) ON CONFLICT DO NOTHING",
            (username, game_slug)
        )
    else:
        c.execute(
            "INSERT OR IGNORE INTO user_games (username, game_slug) VALUES (?, ?)",
            (username, game_slug)
        )
    c.execute(f"SELECT owned_games FROM users WHERE username = {p}", (username,))
    row = c.fetchone()
    existing = {x.strip() for x in (row[0] or "").split(",") if x.strip()} if row else set()
    existing.add(game_slug)
    updated_csv = ",".join(sorted(existing))
    c.execute(f"UPDATE users SET owned_games = {p}, has_paid = 1 WHERE username = {p}", (updated_csv, username))
    conn.commit()
    conn.close()


def notify_sale_webhook(username, game_slug, amount_text="£2.99"):
    if not SALE_WEBHOOK_URL:
        return
    payload = json.dumps({
        "content": f"New Matrix Forge sale! **{username}** purchased **{game_slug}** ({amount_text})."
    }).encode("utf-8")
    req = urllib.request.Request(
        SALE_WEBHOOK_URL,
        data=payload,
        headers={"Content-Type": "application/json", "User-Agent": "MatrixForge/1.0"},
        method="POST",
    )
    try:
        urllib.request.urlopen(req, timeout=5)
    except Exception:
        pass


def send_otp_email(to_email, otp_code):
    if not MAIL_PASSWORD:
        print(f"[Matrix Forge OTP] SMTP password not set. OTP for {to_email}: {otp_code}")
        return False
    msg = EmailMessage()
    msg["Subject"] = "Matrix Forge Password Reset Code"
    msg["From"] = MAIL_USERNAME
    msg["To"] = to_email
    msg.set_content(
        f"Your Matrix Forge 6-digit password reset code is: {otp_code}\n\n"
        "This code expires in 10 minutes. If you did not request a reset, ignore this email."
    )
    with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=10) as smtp:
        smtp.login(MAIL_USERNAME, MAIL_PASSWORD)
        smtp.send_message(msg)
    return True


@app.route("/manifest.json")
def pwa_manifest():
    return send_from_directory("static", "manifest.json", mimetype="application/manifest+json")


@app.route("/sw.js")
def pwa_sw():
    return send_from_directory("static", "sw.js", mimetype="application/javascript")


@app.route("/")
def home():
    username = session.get("username")
    owned_ids = [g["slug"] for g in get_user_games(username)] if username else []
    return render_template("index.html", username=username, owned_game_ids=owned_ids)

@app.route("/index.html")
def index_redirect():
    return redirect(url_for("home"))

@app.route("/signup.html", methods=["GET"])
def signup_page():
    return render_template("signup.html")

@app.route("/login.html", methods=["GET"])
def login_page():
    success = "Password updated successfully! You can now log in." if request.args.get("reset") == "success" else None
    return render_template("login.html", success=success)

@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("home"))

@app.route("/register", methods=["POST"])
def register():
    username = request.form["username"].strip()
    email = request.form["email"].strip().lower()
    hashed_pw = generate_password_hash(request.form["password"])

    if len(username) > 15:
        return "Username must be 15 characters or less! Go back and shorten it."

    conn = get_db_connection()
    c = conn.cursor()
    p = "%s" if DATABASE_URL else "?"

    # Enforce 1 account per email address
    c.execute(f"SELECT 1 FROM users WHERE LOWER(email) = {p}", (email,))
    if c.fetchone():
        conn.close()
        return "An account with this email address already exists! Only 1 account per email is allowed."

    # Check if username is already taken
    c.execute(f"SELECT 1 FROM users WHERE LOWER(username) = LOWER({p})", (username,))
    if c.fetchone():
        conn.close()
        return "That username is already taken! Go back and choose another."

    c.execute(
        f"INSERT INTO users (username, email, password, owned_games) VALUES ({p}, {p}, {p}, {p})",
        (username, email, hashed_pw, "")
    )
    conn.commit()
    conn.close()

    session["username"] = username
    session["email"] = email
    return redirect(url_for("home"))

@app.route("/login", methods=["POST"])
def login():
    email = request.form["email"].strip().lower()
    password = request.form["password"]

    conn = get_db_connection()
    c = conn.cursor()
    p = "%s" if DATABASE_URL else "?"
    c.execute(f"SELECT username, password FROM users WHERE LOWER(email) = {p}", (email,))
    user = c.fetchone()
    conn.close()

    if user and check_password_hash(user[1], password):
        session["username"] = user[0]
        session["email"] = email
        return redirect(url_for("home"))
    return "Invalid email or password! Go back and try again."

@app.route("/forgot-password", methods=["GET", "POST"])
def forgot_password():
    if request.method == "POST":
        action = request.form.get("action", "request").strip()
        email = request.form.get("email", "").strip().lower()

        if not email:
            return render_template("reset_password.html", error="Please enter your email address.", step="request", email="")

        conn = get_db_connection()
        c = conn.cursor()
        p = "%s" if DATABASE_URL else "?"

        if action == "request":
            c.execute(f"SELECT id FROM users WHERE LOWER(email) = {p}", (email,))
            user = c.fetchone()
            if user:
                otp_code = f"{random.randint(0, 999999):06d}"
                otp_hash = generate_password_hash(otp_code)
                expires_at = (datetime.now(timezone.utc) + timedelta(minutes=10)).isoformat()
                c.execute(f"DELETE FROM password_reset_otps WHERE LOWER(email) = {p}", (email,))
                c.execute(
                    f"INSERT INTO password_reset_otps (email, otp_hash, expires_at) VALUES ({p}, {p}, {p})",
                    (email, otp_hash, expires_at)
                )
                conn.commit()
                try:
                    send_otp_email(email, otp_code)
                except Exception:
                    pass
            conn.close()
            return render_template(
                "reset_password.html",
                error=None,
                info="If that email is registered, a 6-digit verification code has been sent (expires in 10 minutes).",
                step="verify",
                email=email,
            )

        otp_code = request.form.get("otp_code", "").strip()
        new_password = request.form.get("new_password", "")
        confirm_password = request.form.get("confirm_password", "")

        if not otp_code or not new_password or not confirm_password:
            conn.close()
            return render_template("reset_password.html", error="All fields are required.", step="verify", email=email)
        if new_password != confirm_password:
            conn.close()
            return render_template("reset_password.html", error="Passwords do not match.", step="verify", email=email)

        c.execute(f"SELECT id, otp_hash, expires_at FROM password_reset_otps WHERE LOWER(email) = {p} ORDER BY id DESC LIMIT 1", (email,))
        otp_row = c.fetchone()
        if not otp_row:
            conn.close()
            return render_template("reset_password.html", error="No active reset code found. Request a new code.", step="request", email=email)

        try:
            expires_dt = datetime.fromisoformat(otp_row[2])
            if expires_dt.tzinfo is None:
                expires_dt = expires_dt.replace(tzinfo=timezone.utc)
        except ValueError:
            expires_dt = datetime.min.replace(tzinfo=timezone.utc)

        if datetime.now(timezone.utc) > expires_dt:
            c.execute(f"DELETE FROM password_reset_otps WHERE LOWER(email) = {p}", (email,))
            conn.commit()
            conn.close()
            return render_template("reset_password.html", error="Code expired. Please request a new 6-digit code.", step="request", email=email)

        if not check_password_hash(otp_row[1], otp_code):
            conn.close()
            return render_template("reset_password.html", error="Invalid 6-digit verification code.", step="verify", email=email)

        new_hashed_pw = generate_password_hash(new_password)
        c.execute(f"UPDATE users SET password = {p} WHERE LOWER(email) = {p}", (new_hashed_pw, email))
        c.execute(f"DELETE FROM password_reset_otps WHERE LOWER(email) = {p}", (email,))
        conn.commit()
        conn.close()
        return redirect(url_for("login_page", reset="success"))

    return render_template("reset_password.html", error=None, info=None, step="request", email="")

@app.route("/checkout")
def checkout():
    if "username" not in session:
        return redirect(url_for("signup_page"))
    return redirect(url_for("create_checkout_session", game_id="grid"))


@app.route("/create-checkout-session/<game_id>", methods=["GET", "POST"])
def create_checkout_session(game_id):
    if "username" not in session:
        return redirect(url_for("login_page"))
    if game_id not in GAME_CATALOG:
        return "Game not found.", 404
    if not stripe or not STRIPE_SECRET_KEY:
        return "Stripe is not configured on this server.", 500

    game = GAME_CATALOG[game_id]
    base_url = request.host_url.rstrip("/")
    checkout_session = stripe.checkout.Session.create(managed_payments={'enabled': False}, 
        
        mode="payment",
        line_items=[
            {
                "price_data": {
                    "currency": "gbp",
                    "product_data": {"name": f"{game['title']} (Full Version)"},
                    "unit_amount": game["price_pence"],
                },
                "quantity": 1,
            }
        ],
        metadata={
            "username": session["username"],
            "game_id": game_id,
        },
        success_url=f"{base_url}/success?session_id={{CHECKOUT_SESSION_ID}}",
        cancel_url=f"{base_url}/",
    )
    return redirect(checkout_session.url, code=303)


@app.route("/success")
def checkout_success():
    session_id = request.args.get("session_id", "").strip()
    if session_id and stripe and STRIPE_SECRET_KEY:
        try:
            cs = stripe.checkout.Session.retrieve(session_id)
            if cs.payment_status == "paid":
                meta = cs.metadata or {}
                buyer = meta.get("username") or session.get("username")
                game_id = meta.get("game_id", "grid")
                if buyer and game_id in GAME_CATALOG:
                    unlock_game_for_user(buyer, game_id)
        except Exception:
            pass
    return redirect(url_for("library_page"))


@app.route("/webhook", methods=["POST"])
def stripe_webhook():
    payload = request.get_data()
    sig_header = request.headers.get("Stripe-Signature", "")
    event = None

    if stripe and STRIPE_WEBHOOK_SECRET:
        try:
            event = stripe.Webhook.construct_event(payload, sig_header, STRIPE_WEBHOOK_SECRET)
        except Exception:
            return jsonify({"error": "Invalid webhook signature"}), 400
    else:
        try:
            event = json.loads(payload.decode("utf-8"))
        except Exception:
            return jsonify({"error": "Invalid payload"}), 400

    event_type = event.get("type") if isinstance(event, dict) else getattr(event, "type", None)
    if event_type == "checkout.session.completed":
        obj = event["data"]["object"] if isinstance(event, dict) else event.data.object
        meta = obj.get("metadata") or {} if isinstance(obj, dict) else (getattr(obj, "metadata", None) or {})
        buyer = meta.get("username")
        game_id = meta.get("game_id", "grid")
        if buyer and game_id in GAME_CATALOG:
            unlock_game_for_user(buyer, game_id)
            notify_sale_webhook(buyer, GAME_CATALOG[game_id]["title"])

    return jsonify({"received": True}), 200


@app.route("/api/launcher/login", methods=["POST"])
def api_launcher_login():
    data = request.get_json(silent=True) or request.form
    email = (data.get("email") or "").strip().lower()
    password = data.get("password") or ""
    conn = get_db_connection()
    c = conn.cursor()
    p = "%s" if DATABASE_URL else "?"
    c.execute(f"SELECT username, password FROM users WHERE LOWER(email) = {p}", (email,))
    user = c.fetchone()
    conn.close()
    if user and check_password_hash(user[1], password):
        owned = [g["slug"] for g in get_user_games(user[0])]
        return jsonify({"ok": True, "username": user[0], "owned_games": owned})
    return jsonify({"ok": False, "error": "Invalid email or password."}), 401

# --- GAMES LIBRARY & PROTECTED DOWNLOAD ---

@app.route("/library")
def library_page():
    if "username" not in session:
        return redirect(url_for("login_page"))
    
    current_user = session["username"]
    owned = get_user_games(current_user)
    return render_template("library.html", username=current_user, owned_games=owned)

@app.route("/download/full/<game_id>")
@app.route("/download/<game_id>")
def download_game(game_id):
    if "username" not in session:
        return redirect(url_for("login_page"))

    owned_slugs = [g["slug"] for g in get_user_games(session["username"])]
    if game_id not in owned_slugs:
        return redirect(url_for("create_checkout_session", game_id=game_id))

    file_path = os.path.join("private_games", f"{game_id}_full.zip")
    if not os.path.exists(file_path):
        return "Full build archive is currently in development! Check back soon."

    return send_from_directory("private_games", f"{game_id}_full.zip", as_attachment=True)

# --- FRIENDS & PROFILE ROUTES ---

@app.route("/friends")
def friends_page():
    if "username" not in session:
        return redirect(url_for("login_page"))
    
    current_user = session["username"]
    conn = get_db_connection()
    c = conn.cursor()
    p = "%s" if DATABASE_URL else "?"

    c.execute(f"SELECT user_username FROM friends WHERE friend_username = {p} AND status = 'pending'", (current_user,))
    incoming_requests = [row[0] for row in c.fetchall()]

    c.execute(f"""
        SELECT friend_username FROM friends WHERE user_username = {p} AND status = 'accepted'
        UNION
        SELECT user_username FROM friends WHERE friend_username = {p} AND status = 'accepted'
    """, (current_user, current_user))
    friends_list = [row[0] for row in c.fetchall()]

    c.execute(f"""
        SELECT sender_username, COUNT(*) FROM messages
        WHERE receiver_username = {p} AND is_read = 0
        GROUP BY sender_username
    """, (current_user,))
    unread_counts = {row[0]: row[1] for row in c.fetchall()}
    conn.close()

    return render_template(
        "friends.html",
        username=current_user,
        requests=incoming_requests,
        friends=friends_list,
        unread_counts=unread_counts
    )

@app.route("/api/search_players")
def search_players():
    if "username" not in session:
        return jsonify([])
    
    query = request.args.get("q", "").strip()
    if not query:
        return jsonify([])

    current_user = session["username"]
    conn = get_db_connection()
    c = conn.cursor()
    if DATABASE_URL:
        c.execute("SELECT username FROM users WHERE username ILIKE %s AND username != %s LIMIT 10", (query + "%", current_user))
    else:
        c.execute("SELECT username FROM users WHERE username LIKE ? AND username != ? LIMIT 10", (query + "%", current_user))
    matches = [row[0] for row in c.fetchall()]
    conn.close()

    return jsonify(matches)

@app.route("/profile/<target_username>")
def profile_page(target_username):
    if "username" not in session:
        return redirect(url_for("login_page"))

    current_user = session["username"]
    conn = get_db_connection()
    c = conn.cursor()
    p = "%s" if DATABASE_URL else "?"

    c.execute(f"SELECT username, pfp_data FROM users WHERE username = {p}", (target_username,))
    target_user = c.fetchone()

    c.execute(f"""
        SELECT blocker_username FROM blocks
        WHERE (blocker_username = {p} AND blocked_username = {p})
           OR (blocker_username = {p} AND blocked_username = {p})
    """, (current_user, target_username, target_username, current_user))
    block_rows = [row[0] for row in c.fetchall()]
    i_blocked_target = current_user in block_rows
    blocked_by_target = target_username in block_rows

    c.execute(f"""
        SELECT user_username, status FROM friends 
        WHERE (user_username = {p} AND friend_username = {p}) 
           OR (user_username = {p} AND friend_username = {p})
    """, (current_user, target_username, target_username, current_user))
    rel = c.fetchone()
    conn.close()

    if not target_user or blocked_by_target:
        stale_friend = (not target_user) and (rel is not None)
        return render_template(
            "profile.html",
            username=current_user,
            target_username=target_username,
            display_username="Account Not Found",
            pfp_data=None,
            owned_games=[],
            friend_status="none",
            is_unavailable=True,
            stale_friend=stale_friend,
            i_blocked_target=False
        )

    friend_status = "none"
    if rel:
        if rel[1] == "accepted":
            friend_status = "accepted"
        elif rel[0] == current_user:
            friend_status = "sent"
        else:
            friend_status = "received"

    owned = get_user_games(target_user[0])

    return render_template(
        "profile.html",
        username=current_user,
        target_username=target_user[0],
        display_username=target_user[0],
        pfp_data=target_user[1],
        owned_games=owned,
        friend_status=friend_status,
        is_unavailable=False,
        stale_friend=False,
        i_blocked_target=i_blocked_target
    )

@app.route("/edit_profile", methods=["GET", "POST"])
def edit_profile():
    if "username" not in session:
        return redirect(url_for("login_page"))

    current_user = session["username"]
    conn = get_db_connection()
    c = conn.cursor()
    p = "%s" if DATABASE_URL else "?"

    if request.method == "POST":
        new_username = request.form.get("username", "").strip()
        pfp_file = request.files.get("pfp")
        error = None

        # 1. Process new profile picture if uploaded
        new_pfp_data = None
        if pfp_file and pfp_file.filename != "":
            mime = pfp_file.mimetype
            if mime in ["image/png", "image/jpeg", "image/webp", "image/gif"]:
                raw_bytes = pfp_file.read()
                if len(raw_bytes) > MAX_MEDIA_BYTES:
                    error = "Profile picture must be 2MB or less."
                else:
                    b64_str = base64.b64encode(raw_bytes).decode("utf-8")
                    new_pfp_data = f"data:{mime};base64,{b64_str}"
            else:
                error = "Unsupported image format. Please upload PNG, JPG, WEBP, or GIF."

        # 2. Update username if changed (with 15-character max limit)
        if not error and new_username and new_username != current_user:
            if len(new_username) > 15:
                error = "Username must be 15 characters or less!"
            else:
                c.execute(f"SELECT 1 FROM users WHERE LOWER(username) = LOWER({p})", (new_username,))
                if c.fetchone():
                    error = "That username is already taken!"
                else:
                    c.execute(f"UPDATE users SET username = {p} WHERE username = {p}", (new_username, current_user))
                    c.execute(f"UPDATE friends SET user_username = {p} WHERE user_username = {p}", (new_username, current_user))
                    c.execute(f"UPDATE friends SET friend_username = {p} WHERE friend_username = {p}", (new_username, current_user))
                    c.execute(f"UPDATE blocks SET blocker_username = {p} WHERE blocker_username = {p}", (new_username, current_user))
                    c.execute(f"UPDATE blocks SET blocked_username = {p} WHERE blocked_username = {p}", (new_username, current_user))
                    c.execute(f"UPDATE messages SET sender_username = {p} WHERE sender_username = {p}", (new_username, current_user))
                    c.execute(f"UPDATE messages SET receiver_username = {p} WHERE receiver_username = {p}", (new_username, current_user))
                    c.execute(f"UPDATE user_games SET username = {p} WHERE username = {p}", (new_username, current_user))
                    session["username"] = new_username
                    current_user = new_username

        # 3. Save profile picture into database
        if not error and new_pfp_data:
            c.execute(f"UPDATE users SET pfp_data = {p} WHERE username = {p}", (new_pfp_data, current_user))

        if error:
            c.execute(f"SELECT pfp_data FROM users WHERE username = {p}", (current_user,))
            row = c.fetchone()
            conn.close()
            return render_template("edit_profile.html", username=current_user, pfp_data=row[0] if row else None, error=error)

        conn.commit()
        conn.close()
        return redirect(url_for("profile_page", target_username=current_user))

    c.execute(f"SELECT pfp_data FROM users WHERE username = {p}", (current_user,))
    row = c.fetchone()
    conn.close()
    return render_template("edit_profile.html", username=current_user, pfp_data=row[0] if row else None, error=None)

@app.route("/toggle_friend/<target_username>", methods=["POST"])
def toggle_friend(target_username):
    if "username" not in session:
        return redirect(url_for("login_page"))

    current_user = session["username"]
    if current_user == target_username:
        return redirect(url_for("profile_page", target_username=target_username))

    conn = get_db_connection()
    c = conn.cursor()
    p = "%s" if DATABASE_URL else "?"

    c.execute(f"SELECT 1 FROM users WHERE username = {p}", (target_username,))
    if not c.fetchone():
        conn.close()
        return redirect(url_for("profile_page", target_username=target_username))

    c.execute(f"""
        SELECT 1 FROM blocks
        WHERE (blocker_username = {p} AND blocked_username = {p})
           OR (blocker_username = {p} AND blocked_username = {p})
    """, (current_user, target_username, target_username, current_user))
    if c.fetchone():
        conn.close()
        return redirect(url_for("profile_page", target_username=target_username))

    c.execute(f"""
        SELECT id, user_username, status FROM friends 
        WHERE (user_username = {p} AND friend_username = {p}) 
           OR (user_username = {p} AND friend_username = {p})
    """, (current_user, target_username, target_username, current_user))
    rel = c.fetchone()

    if rel:
        if rel[2] == "pending" and rel[1] == target_username:
            c.execute(f"UPDATE friends SET status = 'accepted' WHERE id = {p}", (rel[0],))
        else:
            c.execute(f"DELETE FROM friends WHERE id = {p}", (rel[0],))
    else:
        c.execute(f"INSERT INTO friends (user_username, friend_username, status) VALUES ({p}, {p}, 'pending')", (current_user, target_username))

    conn.commit()
    conn.close()
    return redirect(url_for("profile_page", target_username=target_username))

@app.route("/toggle_block/<target_username>", methods=["POST"])
def toggle_block(target_username):
    if "username" not in session:
        return redirect(url_for("login_page"))

    current_user = session["username"]
    if current_user == target_username:
        return redirect(url_for("profile_page", target_username=target_username))

    conn = get_db_connection()
    c = conn.cursor()
    p = "%s" if DATABASE_URL else "?"

    c.execute(f"SELECT id FROM blocks WHERE blocker_username = {p} AND blocked_username = {p}", (current_user, target_username))
    existing = c.fetchone()

    if existing:
        c.execute(f"DELETE FROM blocks WHERE id = {p}", (existing[0],))
    else:
        c.execute(f"SELECT 1 FROM users WHERE username = {p}", (target_username,))
        if c.fetchone():
            c.execute(f"INSERT INTO blocks (blocker_username, blocked_username) VALUES ({p}, {p})", (current_user, target_username))
            c.execute(f"""
                DELETE FROM friends
                WHERE (user_username = {p} AND friend_username = {p})
                   OR (user_username = {p} AND friend_username = {p})
            """, (current_user, target_username, target_username, current_user))

    conn.commit()
    conn.close()
    return redirect(url_for("profile_page", target_username=target_username))

@app.route("/remove_stale_friend/<target_username>", methods=["POST"])
def remove_stale_friend(target_username):
    if "username" not in session:
        return redirect(url_for("login_page"))

    current_user = session["username"]
    conn = get_db_connection()
    c = conn.cursor()
    p = "%s" if DATABASE_URL else "?"

    c.execute(f"""
        DELETE FROM friends
        WHERE (user_username = {p} AND friend_username = {p})
           OR (user_username = {p} AND friend_username = {p})
    """, (current_user, target_username, target_username, current_user))

    conn.commit()
    conn.close()
    return redirect(url_for("friends_page"))

@app.route("/respond_request/<sender_username>/<action>", methods=["POST"])
def respond_request(sender_username, action):
    if "username" not in session:
        return redirect(url_for("login_page"))

    current_user = session["username"]
    conn = get_db_connection()
    c = conn.cursor()
    p = "%s" if DATABASE_URL else "?"

    if action == "accept":
        c.execute(f"""
            SELECT 1 FROM blocks
            WHERE (blocker_username = {p} AND blocked_username = {p})
               OR (blocker_username = {p} AND blocked_username = {p})
        """, (current_user, sender_username, sender_username, current_user))
        if not c.fetchone():
            c.execute(f"UPDATE friends SET status = 'accepted' WHERE user_username = {p} AND friend_username = {p}", (sender_username, current_user))
    else:
        c.execute(f"DELETE FROM friends WHERE user_username = {p} AND friend_username = {p}", (sender_username, current_user))

    conn.commit()
    conn.close()
    return redirect(url_for("friends_page"))

# --- 1-ON-1 DIRECT MESSAGING ---

def is_chat_allowed(c, current_user, friend_username):
    if current_user == friend_username:
        return False
    p = "%s" if DATABASE_URL else "?"

    c.execute(f"SELECT 1 FROM users WHERE username = {p}", (friend_username,))
    if not c.fetchone():
        return False

    c.execute(f"""
        SELECT 1 FROM blocks
        WHERE (blocker_username = {p} AND blocked_username = {p})
           OR (blocker_username = {p} AND blocked_username = {p})
    """, (current_user, friend_username, friend_username, current_user))
    if c.fetchone():
        return False

    c.execute(f"""
        SELECT 1 FROM friends
        WHERE status = 'accepted'
          AND ((user_username = {p} AND friend_username = {p})
            OR (user_username = {p} AND friend_username = {p}))
    """, (current_user, friend_username, friend_username, current_user))
    return c.fetchone() is not None

@app.route("/chat/<friend_username>")
def chat_page(friend_username):
    if "username" not in session:
        return redirect(url_for("login_page"))

    current_user = session["username"]
    conn = get_db_connection()
    c = conn.cursor()
    p = "%s" if DATABASE_URL else "?"

    if not is_chat_allowed(c, current_user, friend_username):
        conn.close()
        return "Access denied: You can only message accepted friends.", 403

    c.execute(f"""
        UPDATE messages SET is_read = 1
        WHERE sender_username = {p} AND receiver_username = {p} AND is_read = 0
    """, (friend_username, current_user))

    c.execute(f"SELECT pfp_data FROM users WHERE username = {p}", (friend_username,))
    row = c.fetchone()
    friend_pfp = row[0] if row else None

    conn.commit()
    conn.close()
    return render_template("chat.html", username=current_user, friend_username=friend_username, friend_pfp=friend_pfp)

def encode_uploaded_media(file_storage, allowed_mimes, label):
    if not file_storage or file_storage.filename == "":
        return None, None
    raw_bytes = file_storage.read()
    if len(raw_bytes) == 0:
        return None, None
    if len(raw_bytes) > MAX_MEDIA_BYTES:
        return None, f"{label} file must be 2MB or less."
    mime = (file_storage.mimetype or "").split(";")[0].strip().lower()
    if mime == "image/jpg":
        mime = "image/jpeg"
    if mime not in allowed_mimes:
        return None, f"Unsupported {label.lower()} format."
    b64_str = base64.b64encode(raw_bytes).decode("utf-8")
    return f"data:{mime};base64,{b64_str}", None

@app.route("/api/send_message/<friend_username>", methods=["POST"])
def api_send_message(friend_username):
    if "username" not in session:
        return jsonify({"error": "Not authenticated"}), 401

    current_user = session["username"]
    data = request.get_json(silent=True)
    if isinstance(data, dict) and "content" in data:
        raw_content = data.get("content") or ""
    else:
        raw_content = request.form.get("content", "")
    content = raw_content.strip()

    if len(content) > 500:
        return jsonify({"error": "Message cannot exceed 500 characters"}), 400

    image_data, img_err = encode_uploaded_media(request.files.get("image"), ALLOWED_IMAGE_MIMES, "Image")
    if img_err:
        return jsonify({"error": img_err}), 400

    audio_data, aud_err = encode_uploaded_media(request.files.get("audio"), ALLOWED_AUDIO_MIMES, "Audio")
    if aud_err:
        return jsonify({"error": aud_err}), 400

    if not content and not image_data and not audio_data:
        return jsonify({"error": "Message must include text, an image, or a voice note"}), 400

    conn = get_db_connection()
    c = conn.cursor()
    p = "%s" if DATABASE_URL else "?"

    if not is_chat_allowed(c, current_user, friend_username):
        conn.close()
        return jsonify({"error": "Access denied"}), 403

    if DATABASE_URL:
        c.execute(
            "INSERT INTO messages (sender_username, receiver_username, content, image_data, audio_data, is_read) VALUES (%s, %s, %s, %s, %s, 0) RETURNING id, created_at",
            (current_user, friend_username, content, image_data, audio_data)
        )
        msg_id, created_at = c.fetchone()
    else:
        c.execute(
            "INSERT INTO messages (sender_username, receiver_username, content, image_data, audio_data, is_read) VALUES (?, ?, ?, ?, ?, 0)",
            (current_user, friend_username, content, image_data, audio_data)
        )
        msg_id = c.lastrowid
        c.execute("SELECT created_at FROM messages WHERE id = ?", (msg_id,))
        created_at = c.fetchone()[0]

    conn.commit()
    conn.close()

    return jsonify({
        "success": True,
        "message": {
            "id": msg_id,
            "sender": current_user,
            "receiver": friend_username,
            "content": content,
            "image_data": image_data,
            "audio_data": audio_data,
            "is_read": 0,
            "created_at": str(created_at)
        }
    }), 201

@app.route("/api/messages/<friend_username>")
def api_get_messages(friend_username):
    if "username" not in session:
        return jsonify({"error": "Not authenticated"}), 401

    current_user = session["username"]
    after_id = request.args.get("after_id", type=int)

    conn = get_db_connection()
    c = conn.cursor()
    p = "%s" if DATABASE_URL else "?"

    if not is_chat_allowed(c, current_user, friend_username):
        conn.close()
        return jsonify({"error": "Access denied"}), 403

    c.execute(f"""
        UPDATE messages SET is_read = 1
        WHERE sender_username = {p} AND receiver_username = {p} AND is_read = 0
    """, (friend_username, current_user))

    if after_id is not None:
        c.execute(f"""
            SELECT id, sender_username, receiver_username, content, image_data, audio_data, is_read, created_at
            FROM messages
            WHERE ((sender_username = {p} AND receiver_username = {p})
                OR (sender_username = {p} AND receiver_username = {p}))
              AND id > {p}
            ORDER BY id ASC
        """, (current_user, friend_username, friend_username, current_user, after_id))
    else:
        c.execute(f"""
            SELECT id, sender_username, receiver_username, content, image_data, audio_data, is_read, created_at
            FROM messages
            WHERE (sender_username = {p} AND receiver_username = {p})
               OR (sender_username = {p} AND receiver_username = {p})
            ORDER BY id ASC
        """, (current_user, friend_username, friend_username, current_user))
    rows = c.fetchall()

    conn.commit()
    conn.close()

    messages_list = [
        {
            "id": row[0],
            "sender": row[1],
            "receiver": row[2],
            "content": row[3],
            "image_data": row[4],
            "audio_data": row[5],
            "is_read": row[6],
            "created_at": str(row[7])
        }
        for row in rows
    ]
    return jsonify({"messages": messages_list})

@app.errorhandler(413)
def request_entity_too_large(error):
    if request.path.startswith("/api/"):
        return jsonify({"error": "Uploaded media exceeds the maximum allowed size."}), 413
    return "Uploaded file is too large.", 413

@app.route("/api/grid_version")
def api_grid_version():
    return jsonify({"latest_version": "1.0.4"})

@app.route("/api/neon_harbor_version")
def api_neon_harbor_version():
    return jsonify({"latest_version": "1.0.0"})

if __name__ == "__main__":
    app.run(debug=False)
 

import os
import base64
import sqlite3
import psycopg2
from flask import Flask, render_template, request, redirect, url_for, session, jsonify, send_from_directory
from werkzeug.security import generate_password_hash, check_password_hash

app = Flask(__name__)
app.secret_key = "matrix_forge_super_secret_key"
app.config["MAX_CONTENT_LENGTH"] = 5 * 1024 * 1024  # 5MB max request size (per-file 2MB enforced in routes)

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
        "download_url": "/download/grid"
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
    slugs = [row[0] for row in c.fetchall()]
    conn.close()
    return [GAME_CATALOG[s] for s in slugs if s in GAME_CATALOG]

@app.route("/")
def home():
    return render_template("index.html", username=session.get("username"))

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
    recovery_pin = request.form.get("recovery_pin", "").strip()

    if len(username) > 15:
        return "Username must be 15 characters or less! Go back and shorten it."

    if not (recovery_pin.isdigit() and 4 <= len(recovery_pin) <= 6):
        return "Recovery PIN must be 4 to 6 digits! Go back and try again."

    hashed_pin = generate_password_hash(recovery_pin)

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
        f"INSERT INTO users (username, email, password, recovery_pin) VALUES ({p}, {p}, {p}, {p})",
        (username, email, hashed_pw, hashed_pin)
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
        email = request.form.get("email", "").strip().lower()
        recovery_pin = request.form.get("recovery_pin", "").strip()
        new_password = request.form.get("new_password", "")

        if not email or not recovery_pin or not new_password:
            return render_template("reset_password.html", error="All fields are required.")

        conn = get_db_connection()
        c = conn.cursor()
        p = "%s" if DATABASE_URL else "?"
        c.execute(f"SELECT id, recovery_pin FROM users WHERE LOWER(email) = {p}", (email,))
        user = c.fetchone()

        if user and user[1] and check_password_hash(user[1], recovery_pin):
            new_hashed_pw = generate_password_hash(new_password)
            c.execute(f"UPDATE users SET password = {p} WHERE id = {p}", (new_hashed_pw, user[0]))
            conn.commit()
            conn.close()
            return redirect(url_for("login_page", reset="success"))

        conn.close()
        return render_template("reset_password.html", error="Invalid email address or recovery PIN.")

    return render_template("reset_password.html", error=None)

@app.route("/checkout")
def checkout():
    if "username" not in session:
        return redirect(url_for("signup_page"))
    return render_template("checkout.html", username=session["username"])

# --- GAMES LIBRARY & PROTECTED DOWNLOAD ---

@app.route("/library")
def library_page():
    if "username" not in session:
        return redirect(url_for("login_page"))
    
    current_user = session["username"]
    owned = get_user_games(current_user)
    return render_template("library.html", username=current_user, owned_games=owned)

@app.route("/download/<game_slug>")
def download_game(game_slug):
    if "username" not in session:
        return redirect(url_for("login_page"))

    owned_slugs = [g["slug"] for g in get_user_games(session["username"])]
    if game_slug not in owned_slugs:
        return redirect(url_for("checkout"))

    file_path = os.path.join("private_games", f"{game_slug}_full.zip")
    if not os.path.exists(file_path):
        return "Full build archive is currently in development! Check back soon."

    return send_from_directory("private_games", f"{game_slug}_full.zip", as_attachment=True)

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
    return jsonify({"latest_version": "1.0.3"})

if __name__ == "__main__":
    app.run(debug=False)
 
import os
import sqlite3
import psycopg2
from flask import Flask, render_template, request, redirect, url_for, session, jsonify
from werkzeug.security import generate_password_hash, check_password_hash

app = Flask(__name__)
app.secret_key = "matrix_forge_super_secret_key"

DATABASE_URL = os.environ.get("DATABASE_URL")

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
                has_paid INTEGER DEFAULT 0
            )
        """)
        c.execute("""
            CREATE TABLE IF NOT EXISTS friends (
                id SERIAL PRIMARY KEY,
                user_username TEXT NOT NULL,
                friend_username TEXT NOT NULL,
                UNIQUE(user_username, friend_username)
            )
        """)
    else:
        c.execute("""
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT UNIQUE NOT NULL,
                email TEXT UNIQUE NOT NULL,
                password TEXT NOT NULL,
                has_paid INTEGER DEFAULT 0
            )
        """)
        c.execute("""
            CREATE TABLE IF NOT EXISTS friends (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_username TEXT NOT NULL,
                friend_username TEXT NOT NULL,
                UNIQUE(user_username, friend_username)
            )
        """)
    conn.commit()
    conn.close()

init_db()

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
    return render_template("login.html")

@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("home"))

@app.route("/register", methods=["POST"])
def register():
    username = request.form["username"].strip()
    email = request.form["email"].strip()
    hashed_pw = generate_password_hash(request.form["password"])

    try:
        conn = get_db_connection()
        c = conn.cursor()
        if DATABASE_URL:
            c.execute("INSERT INTO users (username, email, password) VALUES (%s, %s, %s)", (username, email, hashed_pw))
        else:
            c.execute("INSERT INTO users (username, email, password) VALUES (?, ?, ?)", (username, email, hashed_pw))
        conn.commit()
        conn.close()
        
        session["username"] = username
        session["email"] = email
        return redirect(url_for("home"))
    except Exception:
        return "Username or Email already registered! Go back and try again."

@app.route("/login", methods=["POST"])
def login():
    email = request.form["email"].strip()
    password = request.form["password"]

    conn = get_db_connection()
    c = conn.cursor()
    if DATABASE_URL:
        c.execute("SELECT username, password FROM users WHERE email = %s", (email,))
    else:
        c.execute("SELECT username, password FROM users WHERE email = ?", (email,))
    user = c.fetchone()
    conn.close()

    if user and check_password_hash(user[1], password):
        session["username"] = user[0]
        session["email"] = email
        return redirect(url_for("home"))
    return "Invalid email or password! Go back and try again."

@app.route("/checkout")
def checkout():
    if "username" not in session:
        return redirect(url_for("signup_page"))
    return render_template("checkout.html", username=session["username"])

# --- FRIENDS LIST & LIVE SEARCH ROUTES ---

@app.route("/friends")
def friends_page():
    if "username" not in session:
        return redirect(url_for("login_page"))
    
    current_user = session["username"]
    conn = get_db_connection()
    c = conn.cursor()
    if DATABASE_URL:
        c.execute("SELECT friend_username FROM friends WHERE user_username = %s", (current_user,))
    else:
        c.execute("SELECT friend_username FROM friends WHERE user_username = ?", (current_user,))
    friends_list = [row[0] for row in c.fetchall()]
    conn.close()

    return render_template("friends.html", username=current_user, friends=friends_list)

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

    if DATABASE_URL:
        c.execute("SELECT username, has_paid FROM users WHERE username = %s", (target_username,))
    else:
        c.execute("SELECT username, has_paid FROM users WHERE username = ?", (target_username,))
    target_user = c.fetchone()

    if not target_user:
        conn.close()
        return "Operator not found."

    if DATABASE_URL:
        c.execute("SELECT 1 FROM friends WHERE user_username = %s AND friend_username = %s", (current_user, target_username))
    else:
        c.execute("SELECT 1 FROM friends WHERE user_username = ? AND friend_username = ?", (current_user, target_username))
    is_friend = c.fetchone() is not None
    conn.close()

    return render_template(
        "profile.html",
        username=current_user,
        target_username=target_user[0],
        owns_grid=(target_user[1] == 1),
        is_friend=is_friend
    )

@app.route("/toggle_friend/<target_username>", methods=["POST"])
def toggle_friend(target_username):
    if "username" not in session:
        return redirect(url_for("login_page"))

    current_user = session["username"]
    if current_user == target_username:
        return redirect(url_for("profile_page", target_username=target_username))

    conn = get_db_connection()
    c = conn.cursor()
    if DATABASE_URL:
        c.execute("SELECT 1 FROM friends WHERE user_username = %s AND friend_username = %s", (current_user, target_username))
        exists = c.fetchone()
        if exists:
            c.execute("DELETE FROM friends WHERE user_username = %s AND friend_username = %s", (current_user, target_username))
        else:
            c.execute("INSERT INTO friends (user_username, friend_username) VALUES (%s, %s)", (current_user, target_username))
    else:
        c.execute("SELECT 1 FROM friends WHERE user_username = ? AND friend_username = ?", (current_user, target_username))
        exists = c.fetchone()
        if exists:
            c.execute("DELETE FROM friends WHERE user_username = ? AND friend_username = ?", (current_user, target_username))
        else:
            c.execute("INSERT INTO friends (user_username, friend_username) VALUES (?, ?)", (current_user, target_username))
    conn.commit()
    conn.close()

    return redirect(url_for("profile_page", target_username=target_username))

if __name__ == "__main__":
    app.run(debug=False)

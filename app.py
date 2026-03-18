
from flask import Flask, render_template, request, redirect, url_for, session, flash
import sqlite3, os
from werkzeug.security import generate_password_hash, check_password_hash
from datetime import datetime

BASE_DIR = os.path.dirname(__file__)
DB_FILE = os.path.join(BASE_DIR, "database.db")

def get_db():
    conn = sqlite3.connect(DB_FILE)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    if not os.path.exists(DB_FILE):
        conn = get_db()
        with open(os.path.join(BASE_DIR, "schema.sql"), "r") as f:
            conn.executescript(f.read())
        # Insert sample events with capacity and price
        sample = [
            ("Art & Craft Bazaar", "Local artists display and sell work.", "2025-11-15", "10:00", "Riverside Park", 50, 5.00),
            ("Tech Summit 2025", "Talks and workshops from industry leaders.", "2025-11-20", "09:00", "Convention Center", 150, 49.00),
            ("Neon Night Concert", "An electrifying evening with top DJs.", "2025-12-05", "19:00", "Skyline Arena", 200, 15.00)
        ]
        conn.executemany("INSERT INTO events (title, description, date, time, location, capacity, price) VALUES (?, ?, ?, ?, ?, ?, ?)", sample)
        # create admin user
        pw = generate_password_hash("Admin@123")
        conn.execute("INSERT INTO users (name, email, password, is_admin) VALUES (?, ?, ?, ?)", ("Admin", "admin@local", pw, 1))
        conn.commit()
        conn.close()


app = Flask(__name__)
app.secret_key = "change_this_secret_for_prod"


@app.before_request
def ensure_db():
    init_db()


def current_user():
    uid = session.get("user_id")
    if not uid:
        return None
    db = get_db()
    user = db.execute("SELECT id, name, email, is_admin FROM users WHERE id = ?", (uid,)).fetchone()
    db.close()
    return user


@app.route("/")
def home():
    if "user_id" not in session:
        return redirect(url_for("login"))
    db = get_db()
    events = db.execute("SELECT * FROM events ORDER BY date").fetchall()
    db.close()
    return render_template("index.html", events=events, user=current_user())


@app.route("/event/<int:event_id>")
def event_detail(event_id):
    if "user_id" not in session:
        return redirect(url_for("login"))
    db = get_db()
    event = db.execute("SELECT * FROM events WHERE id = ?", (event_id,)).fetchone()
    if not event:
        flash("Event not found", "danger")
        return redirect(url_for("home"))
    booked = db.execute("SELECT COALESCE(SUM(quantity),0) AS s FROM bookings WHERE event_id = ?", (event_id,)).fetchone()["s"]
    remaining = event["capacity"] - booked
    db.close()
    return render_template("event.html", event=event, remaining=remaining, user=current_user())


@app.route("/book", methods=["POST"])
def book():
    if "user_id" not in session:
        flash("Please login to book", "danger")
        return redirect(url_for("login"))
    try:
        event_id = int(request.form.get("event_id"))
        qty = int(request.form.get("quantity", 1))
    except Exception:
        flash("Invalid input", "danger")
        return redirect(url_for("home"))
    if qty <= 0:
        flash("Quantity must be at least 1", "danger")
        return redirect(url_for("event_detail", event_id=event_id))
    db = get_db()
    event = db.execute("SELECT * FROM events WHERE id = ?", (event_id,)).fetchone()
    if not event:
        db.close()
        flash("Event not found", "danger")
        return redirect(url_for("home"))
    booked = db.execute("SELECT COALESCE(SUM(quantity),0) AS s FROM bookings WHERE event_id = ?", (event_id,)).fetchone()["s"]
    remaining = event["capacity"] - booked
    if qty > remaining:
        db.close()
        flash(f"Only {remaining} seats remaining", "danger")
        return redirect(url_for("event_detail", event_id=event_id))
    # insert booking
    db.execute("INSERT INTO bookings (user_id, event_id, quantity, booked_at) VALUES (?, ?, ?, ?)", (session["user_id"], event_id, qty, datetime.utcnow().isoformat()))
    db.commit()
    db.close()
    flash("Booking successful!", "success")
    return redirect(url_for("event_detail", event_id=event_id))


@app.route("/register", methods=["GET","POST"])
def register():
    if request.method == "POST":
        name = request.form.get("name").strip()
        email = request.form.get("email").strip().lower()
        password = request.form.get("password")
        if not name or not email or not password:
            flash("All fields required", "danger")
            return render_template("register.html")
        db = get_db()
        existing = db.execute("SELECT id FROM users WHERE email = ?", (email,)).fetchone()
        if existing:
            db.close()
            flash("Email already registered", "danger")
            return render_template("register.html")
        pw_hash = generate_password_hash(password)
        db.execute("INSERT INTO users (name, email, password) VALUES (?, ?, ?)", (name, email, pw_hash))
        db.commit()
        db.close()
        flash("Registered successfully, please login", "success")
        return redirect(url_for("login"))
    return render_template("register.html")


@app.route("/login", methods=["GET","POST"])
def login():
    if request.method == "POST":
        email = request.form.get("email").strip().lower()
        password = request.form.get("password")
        db = get_db()
        user = db.execute("SELECT * FROM users WHERE email = ?", (email,)).fetchone()
        db.close()
        if not user or not check_password_hash(user["password"], password):
            flash("Invalid credentials", "danger")
            return render_template("login.html")
        session.clear()
        session["user_id"] = user["id"]
        session["user_name"] = user["name"]
        session["is_admin"] = bool(user["is_admin"])
        flash("Logged in successfully", "success")
        return redirect(url_for("home"))
    return render_template("login.html")


@app.route("/logout")
def logout():
    session.clear()
    flash("Logged out", "info")
    return redirect(url_for("login"))

def admin_required(fn):
    from functools import wraps
    @wraps(fn)
    def wrapper(*args, **kwargs):
        if not session.get("is_admin"):
            flash("Admin access required", "danger")
            return redirect(url_for("home"))
        return fn(*args, **kwargs)
    return wrapper


@app.route("/admin", methods=["GET","POST"])
@admin_required
def admin_page():
    db = get_db()
    if request.method == "POST":
        title = request.form.get("title")
        description = request.form.get("description")
        date = request.form.get("date")
        time = request.form.get("time")
        location = request.form.get("location")
        capacity = int(request.form.get("capacity") or 0)
        price = float(request.form.get("price") or 0)
        db.execute("INSERT INTO events (title, description, date, time, location, capacity, price) VALUES (?, ?, ?, ?, ?, ?, ?)", (title, description, date, time, location, capacity, price))
        db.commit()
        flash("Event created", "success")
        return redirect(url_for("admin_page"))
    events = db.execute("SELECT * FROM events ORDER BY date DESC").fetchall()
    db.close()
    return render_template("admin.html", events=events, user=current_user())


@app.route("/my_bookings")
def my_bookings():
    if "user_id" not in session:
        return redirect(url_for("login"))
    db = get_db()
    rows = db.execute("SELECT b.quantity, b.booked_at, e.title FROM bookings b JOIN events e ON b.event_id = e.id WHERE b.user_id = ? ORDER BY b.booked_at DESC", (session["user_id"],)).fetchall()
    db.close()
    return render_template("my_bookings.html", bookings=rows, user=current_user())

if __name__ == '__main__':
    init_db()
    app.run(debug=True)

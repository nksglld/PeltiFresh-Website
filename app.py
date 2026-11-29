import csv
import io
from datetime import datetime
from functools import wraps
from flask import Flask, render_template, request, Response, redirect, url_for, session, jsonify
from werkzeug.security import generate_password_hash, check_password_hash
from database import init_db, get_db

app = Flask(__name__)
app.secret_key = "peltifresh-local-thesis-secret"
init_db()


def login_required(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        if "user_id" not in session:
            return redirect(url_for("select_login"))
        return f(*args, **kwargs)
    return decorated


def admin_required(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        if session.get("role") != "admin":
            return redirect(url_for("login_admin"))
        return f(*args, **kwargs)
    return decorated


def format_batches(rows):
    formatted = []
    today = datetime.now().date()
    for b in rows:
        try:
            date_in_obj = datetime.strptime(b["date_in"], "%Y-%m-%d").date()
            days = max(0, (today - date_in_obj).days)
        except ValueError:
            days = 0

        initial = b["initial_weight"] or 0
        current = b["current_weight"] or 0
        loss_pct = ((initial - current) / initial * 100) if initial > 0 else 0.0

        formatted.append({
            "id": b["id"],
            "mangos": b["mangos"],
            "date_in": b["date_in"],
            "days": days,
            "previous": f"{b['previous_weight']:.0f} g",
            "current": f"{current:.0f} g",
            "loss": f"{max(0.0, loss_pct):.1f}%",
        })
    return formatted


# --- Authentication Routes ---

@app.route("/")
def select_login():
    return render_template("select_login.html")


@app.route("/login/admin", methods=["GET", "POST"])
def login_admin():
    error = None
    if request.method == "POST":
        identifier = (
            request.form.get("email")
            or request.form.get("username")
            or request.form.get("identifier")
            or ""
        ).strip().lower()
        password = request.form.get("password") or ""

        conn = get_db()
        admin_user = conn.execute(
            "SELECT * FROM users WHERE (LOWER(email) = ? OR LOWER(name) = ?) AND role = 'admin'",
            (identifier, identifier),
        ).fetchone()
        conn.close()

        if not admin_user or not check_password_hash(admin_user["password_hash"], password):
            error = "Invalid admin credentials."
        else:
            session.clear()
            session["user_id"] = admin_user["id"]
            session["user_name"] = admin_user["name"]
            session["role"] = "admin"
            return redirect(url_for("admin"))

    return render_template("login.html", role="admin", error=error)


@app.route("/login/user", methods=["GET", "POST"])
def login_user():
    error = None
    if request.method == "POST":
        identifier = (
            request.form.get("email")
            or request.form.get("username")
            or request.form.get("identifier")
            or ""
        ).strip().lower()
        password = request.form.get("password") or ""

        conn = get_db()
        user = conn.execute(
            "SELECT * FROM users WHERE (LOWER(email) = ? OR LOWER(name) = ?) AND role = 'user'",
            (identifier, identifier),
        ).fetchone()
        conn.close()

        if not user or not check_password_hash(user["password_hash"], password):
            error = "Invalid email/username or password."
        elif not user["active"]:
            error = "This account is inactive. Contact the admin."
        else:
            session.clear()
            session["user_id"] = user["id"]
            session["user_name"] = user["name"]
            session["role"] = "user"
            return redirect(url_for("dashboard"))

    return render_template("login.html", role="user", error=error)


@app.route("/register", methods=["GET", "POST"])
def register():
    error = None
    if request.method == "POST":
        name = (request.form.get("name") or request.form.get("username") or "").strip()
        email = (request.form.get("email") or "").strip().lower()
        password = request.form.get("password") or ""
        confirm = request.form.get("confirm") or request.form.get("confirm_password")

        if not name or not email or not password:
            error = "All fields are required."
        elif confirm is not None and password != confirm:
            error = "Passwords do not match."
        else:
            conn = get_db()
            existing = conn.execute(
                "SELECT id FROM users WHERE LOWER(email) = ?", (email,)
            ).fetchone()

            if existing:
                error = "That email is already registered."
            else:
                conn.execute(
                    """
                    INSERT INTO users (name, email, password_hash, role, active)
                    VALUES (?, ?, ?, 'user', 1)
                    """,
                    (name, email, generate_password_hash(password)),
                )
                conn.commit()
                conn.close()
                return redirect(url_for("login_user"))
            conn.close()

    return render_template("register.html", error=error)


@app.route("/forgot-password", methods=["GET", "POST"])
def forgot_password():
    error = None
    if request.method == "POST":
        name = (request.form.get("username") or request.form.get("name") or "").strip().lower()
        email = (request.form.get("email") or "").strip().lower()
        password = request.form.get("password") or ""
        confirm = request.form.get("confirm") or request.form.get("confirm_password") or ""

        if not name or not email or not password:
            error = "All fields are required."
        elif password != confirm:
            error = "Passwords do not match."
        else:
            conn = get_db()
            user = conn.execute(
                "SELECT id FROM users WHERE LOWER(name) = ? AND LOWER(email) = ? AND role = 'user'",
                (name, email),
            ).fetchone()

            if not user:
                error = "No user account matched that name and email."
            else:
                conn.execute(
                    "UPDATE users SET password_hash = ? WHERE id = ?",
                    (generate_password_hash(password), user["id"]),
                )
                conn.commit()
                conn.close()
                return redirect(url_for("login_user"))
            conn.close()

    return render_template("forgot_password.html", error=error)


@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("select_login"))


# --- User Pages ---

@app.route("/dashboard")
@login_required
def dashboard():
    conn = get_db()
    settings = conn.execute("SELECT * FROM settings WHERE id = 1").fetchone()
    latest_reading = conn.execute(
        "SELECT * FROM sensor_readings ORDER BY id DESC LIMIT 1"
    ).fetchone()
    reading_rows = conn.execute(
        "SELECT recorded_at, temperature FROM sensor_readings ORDER BY id DESC LIMIT 20"
    ).fetchall()
    active_rows = conn.execute(
        "SELECT slot FROM batches WHERE status = 'active' AND slot IS NOT NULL"
    ).fetchall()
    log_rows = conn.execute(
        "SELECT * FROM batch_logs ORDER BY id DESC LIMIT 10"
    ).fetchall()
    conn.close()

    temp_min = settings["temp_min"] if settings else 10.0
    temp_max = settings["temp_max"] if settings else 13.0

    recent_readings = list(reversed(reading_rows))
    chart_labels = [r["recorded_at"].split(" ")[-1] for r in recent_readings]
    chart_temps = [round(r["temperature"], 1) for r in recent_readings]

    if latest_reading:
        temp = f"{latest_reading['temperature']:.1f}"
        door_open = bool(latest_reading["door_open"])
        last_updated = latest_reading["recorded_at"]
        val = latest_reading["temperature"]
        if val < temp_min:
            temp_status = "Too Cold"
        elif val > temp_max:
            temp_status = "Too Warm"
        else:
            temp_status = "Normal"
    else:
        temp = "--"
        door_open = False
        last_updated = "--"
        temp_status = "--"

    occupied_slots = {r["slot"] for r in active_rows}
    batch_slots = [
        {"name": f"Batch {i}", "present": i in occupied_slots}
        for i in range(1, 5)
    ]

    return render_template(
        "dashboard.html",
        username=session.get("user_name", "User"),
        last_updated=last_updated,
        active="dashboard",
        door_open=door_open,
        temp=temp,
        temp_min=temp_min,
        temp_max=temp_max,
        temp_status=temp_status,
        batches=batch_slots,
        log=log_rows,
        chart_labels=chart_labels,
        chart_temps=chart_temps,
    )


@app.route("/batches")
@login_required
def batches():
    q = request.args.get("q", "").strip()
    conn = get_db()
    if q:
        rows = conn.execute(
            "SELECT * FROM batches WHERE LOWER(id) LIKE ? ORDER BY date_in DESC",
            (f"%{q.lower()}%",),
        ).fetchall()
    else:
        rows = conn.execute("SELECT * FROM batches ORDER BY date_in DESC").fetchall()
    conn.close()

    return render_template(
        "batches.html",
        username=session.get("user_name", "User"),
        last_updated="--",
        active="batches",
        batch_list=format_batches(rows),
        q=q,
    )


@app.route("/batches/export")
@login_required
def export_csv():
    conn = get_db()
    rows = conn.execute("SELECT * FROM batches ORDER BY date_in DESC").fetchall()
    conn.close()

    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(["Batch ID", "# of Mangos", "Date In", "Days",
                     "Previous Weight", "Current Weight", "Loss %"])
    for b in format_batches(rows):
        writer.writerow([b["id"], b["mangos"], b["date_in"], b["days"],
                         b["previous"], b["current"], b["loss"]])

    return Response(
        out.getvalue(),
        mimetype="text/csv",
        headers={"Content-Disposition": "attachment; filename=batches.csv"},
    )


# --- Admin Pages ---

@app.route("/admin", methods=["GET", "POST"])
@admin_required
def admin():
    conn = get_db()
    if request.method == "POST":
        temp_min = float(request.form.get("temp_min", 10.0))
        temp_max = float(request.form.get("temp_max", 13.0))
        cool_on = float(request.form.get("cool_on", 13.0))
        cool_off = float(request.form.get("cool_off", 10.5))
        last_saved = datetime.now().strftime("%Y-%m-%d %H:%M")

        conn.execute(
            """
            UPDATE settings
            SET temp_min = ?, temp_max = ?, cool_on = ?, cool_off = ?, last_saved = ?
            WHERE id = 1
            """,
            (temp_min, temp_max, cool_on, cool_off, last_saved),
        )
        conn.commit()
        conn.close()
        return redirect(url_for("admin"))

    users = conn.execute(
        "SELECT id, name, email, active FROM users WHERE role = 'user' ORDER BY id ASC"
    ).fetchall()
    settings = conn.execute("SELECT * FROM settings WHERE id = 1").fetchone()
    conn.close()

    return render_template(
        "admin.html",
        username=session.get("user_name", "Admin"),
        users=users,
        settings=settings,
    )


@app.route("/admin/reset/<int:user_id>", methods=["POST"])
@admin_required
def admin_reset_user(user_id):
    conn = get_db()
    conn.execute(
        "UPDATE users SET password_hash = ? WHERE id = ? AND role = 'user'",
        (generate_password_hash("peltifresh123"), user_id),
    )
    conn.commit()
    conn.close()
    return redirect(url_for("admin"))


@app.route("/admin/delete/<int:user_id>", methods=["POST"])
@admin_required
def admin_delete_user(user_id):
    conn = get_db()
    conn.execute("DELETE FROM users WHERE id = ? AND role = 'user'", (user_id,))
    conn.commit()
    conn.close()
    return redirect(url_for("admin"))


# --- Automatic ESP32 Sensor & Load Cell Ingestion ---

def process_sensor_payload(temp, door_open, weights):
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    today_str = datetime.now().strftime("%Y-%m-%d")

    conn = get_db()

    # 1. Save chamber temperature & door state
    conn.execute(
        "INSERT INTO sensor_readings (recorded_at, temperature, door_open) VALUES (?, ?, ?)",
        (now_str, float(temp), 1 if door_open else 0),
    )

    # 2. Process 4 load cell slots only when door is closed
    if not door_open and isinstance(weights, list):
        for slot_idx, raw_w in enumerate(weights[:4], start=1):
            weight = round(float(raw_w), 1)
            active_batch = conn.execute(
                "SELECT * FROM batches WHERE slot = ? AND status = 'active'",
                (slot_idx,),
            ).fetchone()

            if active_batch is None and weight >= 50.0:
                # New tray detected -> auto-register batch
                total_batches = conn.execute("SELECT COUNT(*) FROM batches").fetchone()[0]
                new_id = f"B-{total_batches + 1:03d}"

                conn.execute(
                    """
                    INSERT INTO batches
                    (id, slot, mangos, date_in, initial_weight, previous_weight, current_weight, status)
                    VALUES (?, ?, 5, ?, ?, ?, ?, 'active')
                    """,
                    (new_id, slot_idx, today_str, weight, weight, weight),
                )
                conn.execute(
                    """
                    INSERT INTO batch_logs (recorded_at, batch_id, slot, weight_last, weight_latest)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (now_str, new_id, slot_idx, weight, weight),
                )

            elif active_batch is not None and weight < 20.0:
                # Tray removed -> close batch and free slot
                conn.execute(
                    "UPDATE batches SET status = 'completed', slot = NULL WHERE id = ?",
                    (active_batch["id"],),
                )

            elif active_batch is not None and weight >= 50.0:
                # Ongoing batch -> update weights & log if changed by >= 1g
                last_w = active_batch["current_weight"]
                conn.execute(
                    "UPDATE batches SET previous_weight = ?, current_weight = ? WHERE id = ?",
                    (last_w, weight, active_batch["id"]),
                )
                if abs(last_w - weight) >= 1.0:
                    conn.execute(
                        """
                        INSERT INTO batch_logs (recorded_at, batch_id, slot, weight_last, weight_latest)
                        VALUES (?, ?, ?, ?, ?)
                        """,
                        (now_str, active_batch["id"], slot_idx, last_w, weight),
                    )

    settings = conn.execute(
        "SELECT cool_on, cool_off FROM settings WHERE id = 1"
    ).fetchone()
    conn.commit()
    conn.close()

    return {
        "status": "ok",
        "cool_on": settings["cool_on"] if settings else 13.0,
        "cool_off": settings["cool_off"] if settings else 10.5,
    }


@app.route("/api/sensor", methods=["POST"])
def api_sensor():
    data = request.get_json(silent=True) or {}
    temp = data.get("temp")
    door_open = bool(data.get("door_open", False))
    weights = data.get("weights", [])

    if temp is None:
        return jsonify({"status": "error", "message": "Missing temp"}), 400

    result = process_sensor_payload(temp, door_open, weights)
    return jsonify(result)


if __name__ == "__main__":
    app.run(debug=True)
from flask import Flask, request, jsonify, send_from_directory
import sqlite3
from datetime import datetime, date, time

DB = "clinic.db"
app = Flask(__name__)

DAY_MAP = {0:"Monday",1:"Tuesday",2:"Wednesday",3:"Thursday",4:"Friday",5:"Saturday",6:"Sunday"}

def db_conn():
    conn = sqlite3.connect(DB)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")  # important for evaluation
    return conn

def parse_hhmm(s: str) -> time:
    s = (s or "").strip()
    if len(s) >= 5:
        s = s[:5]
    return datetime.strptime(s, "%H:%M").time()

def error(msg, code=400):
    return jsonify({"ok": False, "error": msg}), code

# -------------------------
# API 1: Availability Search
# -------------------------
# GET /api/availability?q=cardiology&date=2026-03-16
@app.get("/api/availability")
def availability():
    q = (request.args.get("q") or "").strip().lower()
    appt_date = (request.args.get("date") or "").strip()

    if not q:
        return error("q is required (doctor name or speciality).")
    try:
        d = datetime.strptime(appt_date, "%Y-%m-%d").date()
    except Exception:
        return error("date must be in YYYY-MM-DD format.")

    day = DAY_MAP[d.weekday()]
    like = f"%{q}%"

    sql = """
    SELECT doc.doctor_id, doc.doctor_name, doc.speciality,
           c.clinic_id, c.clinic_name,
           dc.day, dc.start_time, dc.end_time
    FROM doctors doc
    JOIN doctor_clinic dc ON dc.doctor_id = doc.doctor_id
    JOIN clinics c ON c.clinic_id = dc.clinic_id
    WHERE dc.day = ?
      AND (LOWER(doc.doctor_name) LIKE ? OR LOWER(doc.speciality) LIKE ?)
      AND NOT EXISTS (
        SELECT 1 FROM doctor_leave l
        WHERE l.doctor_id = doc.doctor_id
          AND date(?) BETWEEN date(l.start_date) AND date(l.end_date)
      )
    ORDER BY doc.speciality, doc.doctor_name, c.clinic_name
    """
    with db_conn() as conn:
        rows = conn.execute(sql, (day, like, like, appt_date)).fetchall()

    return jsonify({
        "ok": True,
        "query": q,
        "date": appt_date,
        "day": day,
        "results": [dict(r) for r in rows]
    })

# -------------------------
# API 2: Book Appointment
# -------------------------
# POST /api/appointments
# body: {patient_id, doctor_id, clinic_id, date, time}
@app.post("/api/appointments")
def book():
    data = request.get_json(silent=True) or {}

    required = ["patient_id", "doctor_id", "clinic_id", "date", "time"]
    missing = [k for k in required if k not in data or str(data[k]).strip() == ""]
    if missing:
        return error(f"Missing fields: {missing}")

    try:
        patient_id = int(data["patient_id"])
        doctor_id = int(data["doctor_id"])
        clinic_id = int(data["clinic_id"])
        appt_date = datetime.strptime(data["date"], "%Y-%m-%d").date()
        appt_time = parse_hhmm(str(data["time"]))
    except Exception:
        return error("Invalid input types. patient_id/doctor_id/clinic_id=int, date=YYYY-MM-DD, time=HH:MM.")

    # date >= today
    today = date.today()
    if appt_date < today:
        return error("Appointment date must be today or future.")

    # if today, time >= now
    if appt_date == today:
        now_t = datetime.now().time()
        if appt_time < time(now_t.hour, now_t.minute):
            return error("For today, appointment time must be >= current time.")

    # 15-min slot
    if appt_time.minute % 15 != 0:
        return error("Time must be a 15-minute slot (00/15/30/45).")

    day = DAY_MAP[appt_date.weekday()]
    appt_time_str = f"{appt_time.hour:02d}:{appt_time.minute:02d}"

    with db_conn() as conn:
        # validate patient exists
        if not conn.execute("SELECT 1 FROM patients WHERE patient_id = ?", (patient_id,)).fetchone():
            return error("Invalid patient_id (not found).", 404)

        # validate doctor exists
        if not conn.execute("SELECT 1 FROM doctors WHERE doctor_id = ?", (doctor_id,)).fetchone():
            return error("Invalid doctor_id (not found).", 404)

        # validate clinic exists
        if not conn.execute("SELECT 1 FROM clinics WHERE clinic_id = ?", (clinic_id,)).fetchone():
            return error("Invalid clinic_id (not found).", 404)

        # leave conflict
        leave = conn.execute("""
            SELECT 1 FROM doctor_leave
            WHERE doctor_id = ?
              AND date(?) BETWEEN date(start_date) AND date(end_date)
        """, (doctor_id, appt_date.strftime("%Y-%m-%d"))).fetchone()
        if leave:
            return error("Doctor is on leave on this date.")

        # schedule check
        sched = conn.execute("""
            SELECT start_time, end_time
            FROM doctor_clinic
            WHERE doctor_id = ? AND clinic_id = ? AND day = ?
        """, (doctor_id, clinic_id, day)).fetchone()
        if not sched:
            return error("Doctor not available in this clinic on this day.")

        start_t = parse_hhmm(sched["start_time"])
        end_t = parse_hhmm(sched["end_time"])
        if not (start_t <= appt_time < end_t):
            return error("Time not within doctor available window.")

        # prevent double booking (BOOKED/COMPLETED blocks the slot)
        exists = conn.execute("""
            SELECT 1 FROM appointments
            WHERE doctor_id = ? AND appt_date = ? AND appt_time = ?
              AND status IN ('BOOKED','COMPLETED')
        """, (doctor_id, appt_date.strftime("%Y-%m-%d"), appt_time_str)).fetchone()
        if exists:
            return error("Slot already booked.")

        # appointment_id next
        next_id = conn.execute("SELECT COALESCE(MAX(appointment_id), 0) + 1 AS nxt FROM appointments").fetchone()["nxt"]

        # state transition: CREATED -> BOOKED (we directly insert as BOOKED for demo)
        conn.execute("""
            INSERT INTO appointments(appointment_id, patient_id, doctor_id, location_id, appt_date, appt_time, status)
            VALUES (?, ?, ?, ?, ?, ?, 'BOOKED')
        """, (next_id, patient_id, doctor_id, clinic_id, appt_date.strftime("%Y-%m-%d"), appt_time_str))
        conn.commit()

    return jsonify({"ok": True, "appointment_id": next_id, "status": "BOOKED"})

# -------------------------
# API 3: Update status (state transitions)
# -------------------------
# PATCH /api/appointments/<id>  body: {"status":"CANCELLED"} or "COMPLETED"
ALLOWED_TRANSITIONS = {
    "BOOKED": {"CANCELLED", "COMPLETED"},
    "COMPLETED": set(),
    "CANCELLED": set()
}

@app.patch("/api/appointments/<int:appointment_id>")
def update_status(appointment_id):
    data = request.get_json(silent=True) or {}
    new_status = (data.get("status") or "").strip().upper()
    if new_status not in {"CANCELLED", "COMPLETED"}:
        return error("status must be CANCELLED or COMPLETED.")

    with db_conn() as conn:
        row = conn.execute("SELECT status FROM appointments WHERE appointment_id = ?", (appointment_id,)).fetchone()
        if not row:
            return error("Appointment not found.", 404)

        old_status = row["status"].upper()
        if new_status not in ALLOWED_TRANSITIONS.get(old_status, set()):
            return error(f"Invalid transition {old_status} -> {new_status}")

        conn.execute("UPDATE appointments SET status = ? WHERE appointment_id = ?", (new_status, appointment_id))
        conn.commit()

    return jsonify({"ok": True, "appointment_id": appointment_id, "old_status": old_status, "new_status": new_status})

@app.post("/api/doctors")
def add_doctor():
    data = request.get_json(silent=True) or {}

    required = ["doctor_name", "speciality", "email", "phone"]
    missing = [k for k in required if not str(data.get(k, "")).strip()]
    if missing:
        return error(f"Missing fields: {missing}")

    doctor_name = data["doctor_name"].strip()
    speciality = data["speciality"].strip()
    email = data["email"].strip().lower()
    phone = data["phone"].strip()

    with db_conn() as conn:
        # generate new doctor_id
        row = conn.execute("SELECT COALESCE(MAX(doctor_id),0)+1 AS nxt FROM doctors").fetchone()
        new_id = row["nxt"]

        conn.execute("""
            INSERT INTO doctors(doctor_id, doctor_name, speciality, email, phone)
            VALUES (?, ?, ?, ?, ?)
        """, (new_id, doctor_name, speciality, email, phone))
        conn.commit()

    return jsonify({"ok": True, "doctor_id": new_id})
# -------------------------
# Serve UI
# -------------------------
@app.get("/")
def ui():
    return send_from_directory(".", "index.html")

if __name__ == "__main__":
    app.run(debug=True)
import sqlite3
import pandas as pd
from pathlib import Path
from datetime import datetime, date, time, timedelta

DB = "clinic.db"

DAY_MAP = {0: "Monday", 1: "Tuesday", 2: "Wednesday", 3: "Thursday",
           4: "Friday", 5: "Saturday", 6: "Sunday"}

LEAVE_REASONS = {"sick leave", "conference", "out of station"}


# -------------------------
# Helpers
# -------------------------
def parse_date_series(s: pd.Series) -> pd.Series:
    """Try common date formats and normalize to YYYY-MM-DD. Invalid -> NaN."""
    parsed = pd.to_datetime(s, errors="coerce", dayfirst=False)
    needs = parsed.isna()
    if needs.any():
        parsed2 = pd.to_datetime(s[needs], errors="coerce", dayfirst=True)
        parsed.loc[needs] = parsed2
    return parsed.dt.strftime("%Y-%m-%d")


def hhmm(tval) -> time:
    """Convert 'HH:MM' (or 'HH:MM:SS') to datetime.time."""
    s = str(tval).strip()
    if len(s) >= 5:
        s = s[:5]
    return datetime.strptime(s, "%H:%M").time()


def ensure_tables(conn: sqlite3.Connection):
    cur = conn.cursor()

    cur.execute("""
    CREATE TABLE IF NOT EXISTS doctors(
        doctor_id INTEGER PRIMARY KEY,
        doctor_name TEXT NOT NULL,
        speciality TEXT NOT NULL,
        email TEXT,
        phone TEXT
    )""")

    cur.execute("""
    CREATE TABLE IF NOT EXISTS clinics(
        clinic_id INTEGER PRIMARY KEY,
        clinic_name TEXT NOT NULL
    )""")

    cur.execute("""
    CREATE TABLE IF NOT EXISTS doctor_clinic(
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        doctor_id INTEGER NOT NULL,
        clinic_id INTEGER NOT NULL,
        day TEXT NOT NULL,
        start_time TEXT NOT NULL,
        end_time TEXT NOT NULL,
        UNIQUE(doctor_id, clinic_id, day, start_time, end_time)
    )""")

    cur.execute("""
    CREATE TABLE IF NOT EXISTS doctor_leave(
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        doctor_id INTEGER NOT NULL,
        start_date TEXT NOT NULL,
        end_date TEXT NOT NULL,
        reason TEXT NOT NULL
    )""")

    cur.execute("""
    CREATE TABLE IF NOT EXISTS patients(
        patient_id INTEGER PRIMARY KEY,
        name TEXT NOT NULL,
        dob TEXT,
        email TEXT,
        phone TEXT,
        pincode TEXT,
        latitude REAL,
        longitude REAL
    )""")

    cur.execute("""
    CREATE TABLE IF NOT EXISTS appointments(
        appointment_id INTEGER PRIMARY KEY,
        patient_id INTEGER NOT NULL,
        doctor_id INTEGER NOT NULL,
        location_id INTEGER NOT NULL,
        appt_date TEXT NOT NULL,
        appt_time TEXT NOT NULL,
        status TEXT NOT NULL
    )""")

    conn.commit()


# -------------------------
# Load CSVs (IDEMPOTENT)
# -------------------------
def load_csvs(conn: sqlite3.Connection, base: Path):
    """
    IMPORTANT:
    - Use if_exists='replace' so re-running never causes UNIQUE constraint issues.
    - We are treating these as master seed tables for demo.
    """

    # ----- doctors_seed.csv -----
    d = pd.read_csv(base / "doctors_seed.csv")
    d = d.rename(columns={"id": "doctor_id", "name": "doctor_name", "specialty": "speciality"})
    d = d[["doctor_id", "doctor_name", "speciality", "email", "phone"]]

    d = d.dropna(subset=["doctor_id", "doctor_name", "speciality"])
    d["doctor_id"] = d["doctor_id"].astype(float).astype(int)
    d["doctor_name"] = d["doctor_name"].astype(str).str.strip()
    d["speciality"] = d["speciality"].astype(str).str.strip()

    if "email" in d.columns:
        d["email"] = d["email"].astype(str).str.strip().str.lower()

    d = d.drop_duplicates(subset=["doctor_id"], keep="first")
    d.to_sql("doctors", conn, if_exists="replace", index=False)

    # ----- doctor_locations.csv -> clinics + doctor_clinic -----
    dl = pd.read_csv(base / "doctor_locations.csv")

    # clinics table from unique location_id
    clinics = pd.DataFrame({"clinic_id": sorted(dl["location_id"].dropna().astype(int).unique())})
    clinics["clinic_name"] = clinics["clinic_id"].apply(lambda x: f"Clinic {x}")
    clinics.to_sql("clinics", conn, if_exists="replace", index=False)

    # doctor_clinic mapping
    m = dl.copy()
    m["doctor_id"] = m["doctor_id"].astype(int)
    m["clinic_id"] = m["location_id"].astype(int)
    m["day"] = m["day_of_week"].astype(int).map(DAY_MAP)
    m["start_time"] = m["start_time"].astype(str).str.strip().str[:5]
    m["end_time"] = m["end_time"].astype(str).str.strip().str[:5]
    m = m[["doctor_id", "clinic_id", "day", "start_time", "end_time"]].dropna()

    # Remove duplicate schedules
    m = m.drop_duplicates(subset=["doctor_id", "clinic_id", "day", "start_time", "end_time"], keep="first")
    m.to_sql("doctor_clinic", conn, if_exists="replace", index=False)

    # ----- patients_seed.csv -----
    p = pd.read_csv(base / "patients_seed.csv")
    p = p.rename(columns={"id": "patient_id"})
    p = p.dropna(subset=["patient_id", "name"])
    p["patient_id"] = p["patient_id"].astype(float).astype(int)
    p["name"] = p["name"].astype(str).str.strip()

    if "dob" in p.columns:
        p["dob"] = parse_date_series(p["dob"])

    if "email" in p.columns:
        p["email"] = p["email"].astype(str).str.strip().str.lower()

    keep_cols = ["patient_id", "name", "dob", "email", "phone", "pincode", "latitude", "longitude"]
    for c in keep_cols:
        if c not in p.columns:
            p[c] = None

    p = p[keep_cols].drop_duplicates(subset=["patient_id"], keep="first")
    p.to_sql("patients", conn, if_exists="replace", index=False)


# -------------------------
# Use case rules
# -------------------------
def add_gyne_doctor(conn: sqlite3.Connection):
    """Add one Gynecology doctor + map to an existing clinic schedule."""
    cur = conn.cursor()

    cur.execute("SELECT COALESCE(MAX(doctor_id), 0) + 1 FROM doctors")
    new_id = cur.fetchone()[0]

    cur.execute("""
    INSERT INTO doctors(doctor_id, doctor_name, speciality, email, phone)
    VALUES (?, ?, ?, ?, ?)
    """, (new_id, "Dr. Asha Rao", "Gynecology", "asha.gyn@clinic.com", "9999999999"))

    cur.execute("SELECT clinic_id FROM clinics ORDER BY clinic_id LIMIT 1")
    clinic_id = cur.fetchone()[0]

    cur.execute("""
    INSERT OR IGNORE INTO doctor_clinic(doctor_id, clinic_id, day, start_time, end_time)
    VALUES (?, ?, ?, ?, ?)
    """, (new_id, clinic_id, "Monday", "09:00", "14:00"))

    conn.commit()
    print(f"✅ Added Gynecology doctor: doctor_id={new_id}, clinic_id={clinic_id}, Monday 09:00-14:00")


def add_leave(conn: sqlite3.Connection, doctor_id: int, start_date: str, end_date: str, reason: str):
    reason = reason.strip().lower()
    if reason not in LEAVE_REASONS:
        raise ValueError(f"Invalid reason. Use one of: {sorted(LEAVE_REASONS)}")

    sd = datetime.strptime(start_date, "%Y-%m-%d").date()
    ed = datetime.strptime(end_date, "%Y-%m-%d").date()
    if sd > ed:
        raise ValueError("Invalid leave range: start_date must be <= end_date")

    cur = conn.cursor()
    cur.execute("""
    INSERT INTO doctor_leave(doctor_id, start_date, end_date, reason)
    VALUES (?, ?, ?, ?)
    """, (doctor_id, start_date, end_date, reason))
    conn.commit()
    print("✅ Leave added")


def availability_by_doctor_or_speciality(conn: sqlite3.Connection, q: str, appt_date: str) -> pd.DataFrame:
    d = datetime.strptime(appt_date, "%Y-%m-%d").date()
    day = DAY_MAP[d.weekday()]

    sql = """
    SELECT doc.doctor_name, doc.speciality, c.clinic_name, dc.day,
           (dc.start_time || '-' || dc.end_time) AS available_time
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
    like = f"%{q.strip().lower()}%"
    return pd.read_sql(sql, conn, params=(day, like, like, appt_date))


def book_appointment(conn: sqlite3.Connection, patient_id: int, doctor_id: int,
                     location_id: int, appt_date: str, appt_time: str):
    """Book with key validations."""
    d = datetime.strptime(appt_date, "%Y-%m-%d").date()
    today = date.today()
    if d < today:
        raise ValueError("Appointment date must be today or future.")

    t = hhmm(appt_time)
    if d == today:
        now_t = datetime.now().time()
        if t < time(now_t.hour, now_t.minute):
            raise ValueError("Appointment time must be >= current time (for today).")

    if t.minute % 15 != 0:
        raise ValueError("Appointment time must be on a 15-minute slot (00/15/30/45).")

    day = DAY_MAP[d.weekday()]
    cur = conn.cursor()

    # leave conflict
    cur.execute("""
    SELECT 1 FROM doctor_leave
    WHERE doctor_id = ?
      AND date(?) BETWEEN date(start_date) AND date(end_date)
    """, (doctor_id, appt_date))
    if cur.fetchone():
        raise ValueError("Doctor is on leave on this date.")

    # availability window
    cur.execute("""
    SELECT start_time, end_time
    FROM doctor_clinic
    WHERE doctor_id = ? AND clinic_id = ? AND day = ?
    """, (doctor_id, location_id, day))
    row = cur.fetchone()
    if not row:
        raise ValueError("Doctor not available in this clinic on this day.")

    start_t, end_t = hhmm(row[0]), hhmm(row[1])
    if not (start_t <= t < end_t):
        raise ValueError("Time not within doctor available window.")

    # prevent double booking
    cur.execute("""
    SELECT 1 FROM appointments
    WHERE doctor_id = ? AND appt_date = ? AND appt_time = ?
      AND status IN ('BOOKED','COMPLETED')
    """, (doctor_id, appt_date, appt_time))
    if cur.fetchone():
        raise ValueError("Slot already booked for this doctor.")

    cur.execute("SELECT COALESCE(MAX(appointment_id), 0) + 1 FROM appointments")
    appt_id = cur.fetchone()[0]

    cur.execute("""
    INSERT INTO appointments(appointment_id, patient_id, doctor_id, location_id,
                             appt_date, appt_time, status)
    VALUES (?, ?, ?, ?, ?, ?, 'BOOKED')
    """, (appt_id, patient_id, doctor_id, location_id, appt_date, appt_time))
    conn.commit()
    print(f"✅ Appointment BOOKED. appointment_id={appt_id}")


# -------------------------
# SAFE demo booking (never fails)
# -------------------------
def safe_demo_booking(conn: sqlite3.Connection, start_demo: date = date(2026, 3, 16)):
    cur = conn.cursor()

    cur.execute("SELECT patient_id FROM patients LIMIT 1")
    any_patient = cur.fetchone()[0]

    # pick any doctor schedule row
    cur.execute("SELECT doctor_id, clinic_id, day, start_time, end_time FROM doctor_clinic LIMIT 1")
    doc_id, clinic_id, day_name, st, et = cur.fetchone()

    # find a date matching that day within next 14 days
    demo_date_obj = None
    for i in range(0, 14):
        cand = start_demo + timedelta(days=i)
        if DAY_MAP[cand.weekday()] == day_name:
            demo_date_obj = cand
            break
    if demo_date_obj is None:
        raise ValueError("Could not find matching date for selected doctor schedule in next 14 days.")

    demo_date = demo_date_obj.strftime("%Y-%m-%d")

    # choose the first valid 15-min slot at start_time
    start_t = hhmm(st)
    demo_time = f"{start_t.hour:02d}:{start_t.minute:02d}"

    print("\n--- Booking Example (SAFE) ---")
    print(f"Trying: doctor_id={doc_id}, clinic_id={clinic_id}, date={demo_date}, time={demo_time}, window={st}-{et}")
    book_appointment(conn, any_patient, doc_id, clinic_id, demo_date, demo_time)


# -------------------------
# Main
# -------------------------
def main():
    base = Path(__file__).resolve().parent

    with sqlite3.connect(DB) as conn:
        ensure_tables(conn)

        # Make reruns safe: clear transactional tables (optional but good for demo)
        conn.execute("DELETE FROM doctor_leave")
        conn.execute("DELETE FROM appointments")
        conn.commit()

        # Load master CSV tables (REPLACE avoids UNIQUE constraint errors)
        load_csvs(conn, base)
        print("✅ Loaded CSVs into SQLite")

        # Required rule: add one Gynecology doctor
        add_gyne_doctor(conn)

        # Availability demo
        print("\n--- Availability Example (speciality='Cardiology', date='2026-03-16') ---")
        df = availability_by_doctor_or_speciality(conn, "cardiology", "2026-03-16")
        if df.empty:
            print("(No matching doctors available for that query/date)")
        else:
            print(df.head(10).to_string(index=False))

        # Leave demo (pick first doctor from doctors table)
        cur = conn.cursor()
        cur.execute("SELECT doctor_id FROM doctors LIMIT 1")
        any_doc = cur.fetchone()[0]
        add_leave(conn, any_doc, "2026-03-20", "2026-03-21", "conference")

        # Booking demo (SAFE)
        safe_demo_booking(conn)


if __name__ == "__main__":
    main()
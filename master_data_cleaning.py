import pandas as pd
import numpy as np
import logging
import re

# ---------------------------------------------------
# LOGGING CONFIGURATION (Single Log File)
# ---------------------------------------------------
logging.basicConfig(
    filename="master_cleaning.log",
    filemode="w",
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(message)s"
)

logging.info("===== MASTER DATA CLEANING STARTED =====")

# ---------------------------------------------------
# EMAIL REGEX
# ---------------------------------------------------
EMAIL_PATTERN= r'^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$'
# ===================================================
# 1️⃣ CLEAN DOCTORS SEED
# ===================================================
logging.info("Cleaning doctors_seed.csv")
df = pd.read_csv("doctors_seed.csv")
initial = len(df)

df = df.drop_duplicates()

if "email" in df.columns:
    df["email"] = df["email"].astype(str).str.strip().str.lower()
    df = df[df["email"].str.match(EMAIL_PATTERN, na=False)]

df = df.dropna()

df.to_csv("doctors_seed.csv", index=False)
logging.info(f"doctors_seed cleaned: {initial - len(df)} rows removed")

#CLEAN PATIENTS SEED

logging.info("Cleaning patients_seed.csv")
df = pd.read_csv("patients_seed.csv")
initial = len(df)

df = df.drop_duplicates()

if "dob" in df.columns:
    df["dob"] = pd.to_datetime(df["dob"], errors="coerce", dayfirst=True)
    df["dob"] = df["dob"].dt.strftime("%Y-%m-%d")

if "email" in df.columns:
    df["email"] = df["email"].astype(str).str.strip().str.lower()
    df = df[df["email"].str.match(EMAIL_PATTERN, na=False)]

df = df.dropna()

df.to_csv("patients_seed.csv", index=False)
logging.info(f"patients_seed cleaned: {initial - len(df)} rows removed")


#CLEAN LOCATIONS SEED

logging.info("Cleaning locations_seed.csv")
df = pd.read_csv("locations_seed.csv")
initial = len(df)

for col in ["open_time", "close_time"]:
    if col in df.columns:
        df[col] = pd.to_datetime(df[col], format="%I:%M %p", errors="coerce")
        df[col] = df[col].dt.strftime("%H:%M:%S")

df = df.drop_duplicates()
df = df.dropna()

df.to_csv("locations_seed.csv", index=False)
logging.info(f"locations_seed cleaned: {initial - len(df)} rows removed")


#CLEAN DOCTOR LOCATIONS

logging.info("Cleaning doctor_locations.csv")
df = pd.read_csv("doctor_locations.csv")
initial = len(df)

df = df.drop_duplicates()
df = df.dropna()

if all(col in df.columns for col in ["doctor_id", "location_id"]):
    df = df[(df["doctor_id"] > 0) & (df["location_id"] > 0)]

if "day_of_week" in df.columns:
    df = df[(df["day_of_week"] >= 0) & (df["day_of_week"] <= 6)]

if all(col in df.columns for col in ["start_time", "end_time"]):
    df["start_time"] = pd.to_datetime(df["start_time"], errors="coerce")
    df["end_time"] = pd.to_datetime(df["end_time"], errors="coerce")
    df = df[df["start_time"] < df["end_time"]]
    df["start_time"] = df["start_time"].dt.strftime("%H:%M")
    df["end_time"] = df["end_time"].dt.strftime("%H:%M")

df.to_csv("doctor_locations.csv", index=False)
logging.info(f"doctor_locations cleaned: {initial - len(df)} rows removed")

#CLEAN WAITLIST SEED

logging.info("Cleaning waitlist_seed.csv")
df = pd.read_csv("waitlist_seed.csv")
initial = len(df)

df = df.drop_duplicates()

if "date" in df.columns:
    df["date"] = pd.to_datetime(df["date"], errors="coerce")

if "time" in df.columns:
    df["time"] = pd.to_datetime(df["time"], errors="coerce").dt.time

if "email" in df.columns:
    df["email"] = df["email"].astype(str).str.strip().str.lower()
    df = df[df["email"].str.match(EMAIL_PATTERN, na=False)]

df = df.dropna()

df.to_csv("waitlist_seed.csv", index=False)
logging.info(f"waitlist_seed cleaned: {initial - len(df)} rows removed")

# ===================================================
logging.info("===== MASTER DATA CLEANING COMPLETED =====")
print("✅ All datasets cleaned successfully.")
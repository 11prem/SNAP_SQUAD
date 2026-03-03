from flask import Flask, request, jsonify, send_from_directory
import sqlite3
import pandas as pd
from math import radians, sin, cos, sqrt, atan2
from pathlib import Path
import os

app = Flask(__name__)
DB = "clinic_locator.db"

# File paths
CLINICS_CSV = Path(__file__).parent / "clinics.csv"
PATIENTS_CSV = Path(__file__).parent / "patients_seed.csv"

def haversine_distance(lat1, lon1, lat2, lon2):
    """Calculate distance between two points in kilometers"""
    R = 6371  # Earth's radius in kilometers
    
    lat1, lon1, lat2, lon2 = map(radians, [lat1, lon1, lat2, lon2])
    
    dlat = lat2 - lat1
    dlon = lon2 - lon1
    
    a = sin(dlat/2)**2 + cos(lat1) * cos(lat2) * sin(dlon/2)**2
    c = 2 * atan2(sqrt(a), sqrt(1-a))
    distance = R * c
    
    return round(distance, 2)

def estimate_travel_time(distance_km, mode='driving'):
    """Estimate travel time based on distance and mode"""
    speeds = {
        'driving': 30,
        'public': 20,
        'walking': 5
    }
    
    speed = speeds.get(mode, 30)
    time_hours = distance_km / speed
    time_minutes = round(time_hours * 60)
    
    if time_minutes < 60:
        return f"{time_minutes} mins"
    else:
        hours = time_minutes // 60
        mins = time_minutes % 60
        return f"{hours} hr {mins} mins"

def init_database():
    """Initialize database with clinic and patient data"""
    conn = sqlite3.connect(DB)
    
    # Load clinics
    if CLINICS_CSV.exists():
        clinics_df = pd.read_csv(CLINICS_CSV)
        clinics_df.to_sql("clinics", conn, if_exists="replace", index=False)
        print(f"✅ Loaded {len(clinics_df)} clinics")
    else:
        # Create sample clinics if CSV doesn't exist
        sample_clinics = pd.DataFrame({
            'clinic_id': [1, 2, 3, 4, 5],
            'clinic_name': ['City Heart Clinic', 'Northside Medical', 'Westside Clinic', 
                           'South Hospital', 'Central Clinic'],
            'address': ['123 MG Road', '456 Mount Road', '789 Arcot Road', 
                       '321 Velachery Road', '555 T Nagar'],
            'pincode': ['600042', '600050', '600058', '600042', '600017'],
            'latitude': [13.06, 13.08, 13.04, 13.07, 13.04],
            'longitude': [80.22, 80.16, 80.18, 80.24, 80.24],
            'phone': ['044-12345678', '044-23456789', '044-34567890', '044-45678901', '044-56789012']
        })
        sample_clinics.to_sql("clinics", conn, if_exists="replace", index=False)
        print("✅ Created sample clinics")
    
    # Load patients
    if PATIENTS_CSV.exists():
        patients_df = pd.read_csv(PATIENTS_CSV)
        patients_df.to_sql("patients", conn, if_exists="replace", index=False)
        print(f"✅ Loaded {len(patients_df)} patients")
    
    conn.commit()
    conn.close()

# Initialize database
init_database()

def get_db():
    conn = sqlite3.connect(DB)
    conn.row_factory = sqlite3.Row
    return conn

@app.route('/')
def serve_frontend():
    """Serve the HTML frontend"""
    return send_from_directory('.', 'index1.html')

@app.route('/api/patients')
def get_patients():
    """Get all patients"""
    conn = get_db()
    patients = conn.execute("SELECT patient_id, name, pincode FROM patients ORDER BY name").fetchall()
    conn.close()
    return jsonify([dict(p) for p in patients])

@app.route('/api/nearby-clinics')
def find_nearby_clinics():
    """Find clinics near a patient"""
    patient_id = request.args.get('patient_id')
    pincode = request.args.get('pincode')
    mode = request.args.get('mode', 'driving')
    
    if not patient_id and not pincode:
        return jsonify({'error': 'Patient ID or pincode required'}), 400
    
    conn = get_db()
    
    # Get location coordinates
    if patient_id:
        patient = conn.execute(
            "SELECT name, pincode, latitude, longitude FROM patients WHERE patient_id = ?",
            (patient_id,)
        ).fetchone()
        
        if not patient:
            conn.close()
            return jsonify({'error': 'Patient not found'}), 404
            
        lat, lon = patient['latitude'], patient['longitude']
        location_name = patient['name']
        location_pincode = patient['pincode']
    else:
        # Find any patient with this pincode for coordinates
        patient = conn.execute(
            "SELECT latitude, longitude FROM patients WHERE pincode = ? LIMIT 1",
            (pincode,)
        ).fetchone()
        
        if not patient:
            conn.close()
            return jsonify({'error': f'No location data for pincode {pincode}'}), 404
            
        lat, lon = patient['latitude'], patient['longitude']
        location_name = f"Location (Pincode: {pincode})"
        location_pincode = pincode
    
    # Get all clinics and calculate distances
    clinics = conn.execute("SELECT * FROM clinics").fetchall()
    conn.close()
    
    results = []
    for clinic in clinics:
        clinic_dict = dict(clinic)
        distance = haversine_distance(lat, lon, clinic_dict['latitude'], clinic_dict['longitude'])
        
        if distance <= 50:  # 50km radius
            clinic_dict['distance_km'] = distance
            clinic_dict['travel_time'] = estimate_travel_time(distance, mode)
            results.append(clinic_dict)
    
    # Sort by distance
    results.sort(key=lambda x: x['distance_km'])
    
    return jsonify({
        'location': location_name,
        'pincode': location_pincode,
        'clinics': results,
        'count': len(results)
    })

if __name__ == '__main__':
    print("\n" + "="*50)
    print("🚀 Clinic Locator System Started")
    print("="*50)
    print("📍 Open http://127.0.0.1:5000 in your browser")
    print("📁 Using clinics.csv and patients_seed.csv")
    print("="*50 + "\n")
    app.run(debug=True, port=5000)
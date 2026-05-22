import enum
from datetime import datetime, time, date, timedelta
from flask import Flask, jsonify, request
from flask_sqlalchemy import SQLAlchemy

app = Flask(__name__)

# --- DATABASE CONFIGURATION ---
app.config['SQLALCHEMY_DATABASE_URI'] = 'sqlite:///data.db'
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False

db = SQLAlchemy(app)

# --- GLOBAL SYSTEM SETTINGS ---
# Defines the daily operational cutoff time for morning attendance tracking
ARRIVAL_TIME = time(6, 0, 0)


# ==========================================
# DATABASE SCHEMAS & RELATIONSHIPS
# ==========================================

class Student(db.Model):
    """
    Represents the student registry entity.
    Maintains core demographic data and maps uniquely to physical hardware tokens.
    """
    __tablename__ = 'students'
    
    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    rfid_tag = db.Column(db.String, unique=True, nullable=False)
    name = db.Column(db.String, nullable=False)
    std = db.Column('class', db.Integer, nullable=False)  # Maps local variable to 'class' column in SQLite
    sec = db.Column(db.String, nullable=False)
    roll = db.Column(db.Integer, nullable=False)
    
    # Cascade configuration ensures child attendance records are purged upon student deletion
    attendance_records = db.relationship('Attendance', backref='student', lazy=True, cascade="all, delete-orphan")


class UserRole(enum.Enum):
    """Enumeration defining permissible access tiers for management accounts."""
    TEACHER = "teacher"
    STAFF = "staff"
    ADMIN = "admin"

class User(db.Model):
    """
    Represents internal administrative and teaching staff accounts.
    Authorized to perform management operations via client applications.
    """
    __tablename__ = 'users'
    
    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    name = db.Column(db.String, nullable=False)
    role = db.Column(db.Enum(UserRole), nullable=False)


class AttendanceStatus(enum.Enum):
    """Enumeration defining legal states for daily attendance tracking."""
    PRESENT = "present"
    ABSENT = "absent"
    LATE = "late"

class Attendance(db.Model):
    """
    Represents historical and real-time attendance logs.
    Linked to the Student model via foreign key relational constraints.
    """
    __tablename__ = 'attendance'
    
    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    fk_id = db.Column(db.Integer, db.ForeignKey('students.id', ondelete="CASCADE"), nullable=False)
    date = db.Column(db.Date, nullable=False)
    status = db.Column(db.Enum(AttendanceStatus), nullable=False, default=AttendanceStatus.ABSENT)
    marked_at = db.Column(db.String, nullable=False)  # Persists the immutable raw ISO-8601 string payload
    
    # Composite unique constraint enforcing a single status transaction per student per calendar day
    __table_args__ = (
        db.UniqueConstraint('fk_id', 'date', name='_student_date_uc'),
    )


# Initialize database schema contexts sequentially
with app.app_context():
    db.create_all()


# ==========================================
# API ENDPOINTS & CONTROLLERS
# ==========================================

# --- 0. STATUS ENDPOINT ---
@app.route('/', methods=['GET'])
def system_status():
    """Provides gateway health validation and service diagnostic checks."""
    return jsonify({
        "welcome": "rfid attendance system"
    }), 200


# --- 1. HARDWARE DATA INGESTION ENDPOINT ---
@app.route('/attendance', methods=['POST'])
def record_attendance():
    """
    Ingests raw scanner event payloads transmitted from edge hardware (ESP32).
    Evaluates transactional parameters against standard operational cutoff periods.
    """
    data = request.get_json() or {}
    
    # Validate payload integrity
    if 'rfid_tag' not in data or data['rfid_tag'] is None:
        return jsonify({"error": "rfid_tag missing"}), 400
    if 'timestamp' not in data or data['timestamp'] is None:
        return jsonify({"error": "timestamp missing"}), 400

    # Resolve hardware reference against registered records
    student = Student.query.filter_by(rfid_tag=data['rfid_tag']).first()
    if not student:
        return jsonify({"error": f"No student found registered with rfid_tag '{data['rfid_tag']}'"}), 404

    # Extract temporal values and validate strict ISO-8601 formatting compliance
    try:
        raw_timestamp_str = str(data['timestamp']).strip()
        parsed_structure = datetime.strptime(raw_timestamp_str, "%Y-%m-%dT%H:%M:%S")
        extracted_date = parsed_structure.date()
        extracted_time = parsed_structure.time()
    except ValueError:
        return jsonify({"error": "Invalid timestamp format. Use exact ISO format: 'YYYY-MM-DDTHH:MM:SS'"}), 400

    # Execute logical evaluation against system operational thresholds
    if extracted_time > ARRIVAL_TIME:
        calculated_status = AttendanceStatus.LATE
        status_msg = "LATE"
    else:
        calculated_status = AttendanceStatus.PRESENT
        status_msg = "PRESENT"

    # Query existing transactional records for the specified track date
    existing_attendance = Attendance.query.filter_by(fk_id=student.id, date=extracted_date).first()

    try:
        if existing_attendance:
            # Prevent redundant transaction processing for active attendance states
            if existing_attendance.status in [AttendanceStatus.PRESENT, AttendanceStatus.LATE]:
                return jsonify({"error": f"Attendance already logged as {existing_attendance.status.value.upper()} for '{student.name}' on {extracted_date}"}), 400
            
            # Transition state from default historical ABSENT flag to ACTIVE status
            existing_attendance.status = calculated_status
            existing_attendance.marked_at = raw_timestamp_str
            message = f"Attendance updated from ABSENT to {status_msg}"
            final_status = existing_attendance.status.value
        else:
            # Execute standalone record insertion if no baseline data exists
            new_attendance = Attendance(
                fk_id=student.id,
                date=extracted_date,
                status=calculated_status,
                marked_at=raw_timestamp_str
            )
            db.session.add(new_attendance)
            message = f"Attendance recorded successfully ({status_msg})"
            final_status = new_attendance.status.value
        
        db.session.commit()
        
        return jsonify({
            "message": message,
            "details": {
                "student_id": student.id,
                "student_name": student.name,
                "date": str(extracted_date),
                "time_logged": str(extracted_time),
                "marked_at": raw_timestamp_str,
                "status": final_status
            }
        }), 200
        
    except Exception as e:
        db.session.rollback()
        return jsonify({"error": "Database processing transaction failed", "details": str(e)}), 500


# --- 2. REPORT GENERATION ENDPOINT ---
@app.route('/attendance/<int:student_id>', methods=['GET'])
def get_student_attendance(student_id):
    """
    Compiles complete linear historical timelines for individual student entities.
    Automatically extrapolates missing chronological slots as standard ABSENT entries.
    """
    student = Student.query.get(student_id)
    if not student:
        return jsonify({"error": f"Student with ID {student_id} not found"}), 404

    # Extract all committed entries sequentially by target date
    records = Attendance.query.filter_by(fk_id=student_id).order_by(Attendance.date.asc()).all()
    db_records = {r.date: r for r in records}

    history = []

    if records:
        # Define boundary limits starting from the oldest registered entry up to the current system date
        start_date = records[0].date
        end_date = date.today()
        
        current_date = start_date
        while current_date <= end_date:
            if current_date in db_records:
                record = db_records[current_date]
                history.append({
                    "date": str(current_date),
                    "status": record.status.value,
                    "marked_at": record.marked_at
                })
            else:
                # Extrapolate missing schema nodes dynamically as an unrecorded structural ABSENT day
                history.append({
                    "date": str(current_date),
                    "status": "absent",
                    "marked_at": None
                })
            current_date += timedelta(days=1)

    return jsonify({
        "student_id": student.id,
        "student_name": student.name,
        "class": student.std,
        "sec": student.sec,
        "roll": student.roll,
        "attendance_history": history
    }), 200


# --- 3. STUDENT COLLECTION ACTIONS ---
@app.route('/students', methods=['GET', 'POST'])
def handle_students():
    """Handles master catalog lookups and profile creation for student collections."""
    if request.method == 'GET':
        students = Student.query.all()
        return jsonify([{"id": s.id, "name": s.name} for s in students]), 200

    elif request.method == 'POST':
        data = request.get_json() or {}
        required_fields = ['rfid_tag', 'name', 'class', 'sec', 'roll']
        
        for field in required_fields:
            if field not in data or data[field] is None:
                return jsonify({"error": f"{field} missing"}), 400

        if Student.query.filter_by(rfid_tag=data['rfid_tag']).first():
            return jsonify({"error": "rfid_tag mapping conflict: value already exists"}), 400

        new_student = Student(
            rfid_tag=data['rfid_tag'],
            name=data['name'],
            std=int(data['class']),
            sec=data['sec'],
            roll=int(data['roll'])
        )
        db.session.add(new_student)
        db.session.commit()
        return jsonify({"message": "Student record created successfully", "student": {"id": new_student.id, "name": new_student.name}}), 201


# --- 4. INDIVIDUAL STUDENT PROFILE CRUD ---
@app.route('/students/<int:student_id>', methods=['GET', 'PATCH', 'DELETE'])
def handle_single_student(student_id):
    """Manages individual mutations, deep lookups, and profile lifecycle deconstructions."""
    student = Student.query.get(student_id)
    if not student:
        return jsonify({"error": f"Student with ID {student_id} not found"}), 404

    if request.method == 'GET':
        return jsonify({
            "id": student.id,
            "rfid_tag": student.rfid_tag,
            "name": student.name,
            "class": student.std,
            "sec": student.sec,
            "roll": student.roll
        }), 200

    elif request.method == 'PATCH':
        data = request.get_json() or {}
        
        if 'rfid_tag' in data:
            existing = Student.query.filter_by(rfid_tag=data['rfid_tag']).first()
            if existing and existing.id != student_id:
                return jsonify({"error": "rfid_tag mapping conflict: value already exists"}), 400
            student.rfid_tag = data['rfid_tag']
            
        if 'name' in data: student.name = data['name']
        if 'class' in data: student.std = int(data['class'])
        if 'sec' in data: student.sec = data['sec']
        if 'roll' in data: student.roll = int(data['roll'])

        db.session.commit()
        return jsonify({
            "message": "Student record updated successfully",
            "student": {
                "id": student.id,
                "rfid_tag": student.rfid_tag,
                "name": student.name,
                "class": student.std,
                "sec": student.sec,
                "roll": student.roll
            }
        }), 200

    elif request.method == 'DELETE':
        db.session.delete(student)
        db.session.commit()
        return jsonify({"message": f"Student profile {student_id} and dependencies successfully removed"}), 200


# --- 5. MANAGEMENT ACCOUNTS ACTIONS ---
@app.route('/users', methods=['GET', 'POST'])
def handle_users():
    """Executes directory tracking and staff account instantiation routines."""
    if request.method == 'GET':
        users = User.query.all()
        return jsonify([{"id": u.id, "name": u.name, "role": u.role.value} for u in users]), 200

    elif request.method == 'POST':
        data = request.get_json() or {}
        required_fields = ['name', 'role']
        
        for field in required_fields:
            if field not in data or data[field] is None:
                return jsonify({"error": f"{field} allocation parameter missing"}), 400

        requested_role = str(data['role']).strip().lower()
        if requested_role not in [r.value for r in UserRole]:
            return jsonify({"error": "Invalid role payload context. Legitimate options: teacher, staff, admin"}), 400

        new_user = User(name=data['name'], role=UserRole(requested_role))
        db.session.add(new_user)
        db.session.commit()
        return jsonify({"message": "User account instantiated successfully", "user": {"id": new_user.id, "name": new_user.name, "role": new_user.role.value}}), 201


# --- 6. INDIVIDUAL MANAGEMENT ACCOUNT PROFILE CRUD ---
@app.route('/users/<int:user_id>', methods=['GET', 'PATCH', 'DELETE'])
def handle_single_user(user_id):
    """Executes discrete user profiles inspections, attribute alterations, and account drops."""
    user = User.query.get(user_id)
    if not user:
        return jsonify({"error": f"User with ID {user_id} not found"}), 404

    if request.method == 'GET':
        return jsonify({
            "id": user.id,
            "name": user.name,
            "role": user.role.value
        }), 200

    elif request.method == 'PATCH':
        data = request.get_json() or {}

        if 'name' in data:
            user.name = data['name']
            
        if 'role' in data:
            requested_role = str(data['role']).strip().lower()
            if requested_role not in [r.value for r in UserRole]:
                return jsonify({"error": "Invalid role parameter context. Legitimate options: teacher, staff, admin"}), 400
            user.role = UserRole(requested_role)

        db.session.commit()
        return jsonify({
            "message": "User attributes transformed successfully",
            "user": {
                "id": user.id,
                "name": user.name,
                "role": user.role.value
            }
        }), 200

    elif request.method == 'DELETE':
        db.session.delete(user)
        db.session.commit()
        return jsonify({"message": f"User account profile {user_id} removed from system catalog"}), 200


if __name__ == '__main__':
    # host='0.0.0.0' exposes the socket binding across the local network interface, allowing connectivity from external hardware clients
    app.run(host='0.0.0.0', port=5000, debug=True)

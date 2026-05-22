import enum
from flask import Flask, jsonify, request
from flask_sqlalchemy import SQLAlchemy

app = Flask(__name__)

# Configure SQLite database connection
app.config['SQLALCHEMY_DATABASE_URI'] = 'sqlite:///data.db'
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False

# Initialize the database extension
db = SQLAlchemy(app)

# --- MODELS ---

class Student(db.Model):
    __tablename__ = 'students'
    
    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    rfid_tag = db.Column(db.String, unique=True, nullable=False)
    name = db.Column(db.String, nullable=False)
    std = db.Column('class', db.Integer, nullable=False)
    sec = db.Column(db.String, nullable=False)
    roll = db.Column(db.Integer, nullable=False)


class UserRole(enum.Enum):
    TEACHER = "teacher"
    STAFF = "staff"
    ADMIN = "admin"

class User(db.Model):
    __tablename__ = 'users'
    
    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    name = db.Column(db.String, nullable=False)
    role = db.Column(db.Enum(UserRole), nullable=False)


with app.app_context():
    db.create_all()


# ==========================================
# 0. ROOT ENDPOINT (Moved here)
# ==========================================

@app.route('/', methods=['GET'])
def hello_world():
    return jsonify({
        "message": "Hello World", 
        "database": "Connected",
        "status": "API is live"
    }), 200


# ==========================================
# 1. STUDENT COLLECTION ENDPOINTS
# ==========================================

@app.route('/student', methods=['GET', 'POST'])
def handle_students():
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
            return jsonify({"error": "rfid_tag already exists"}), 400

        new_student = Student(
            rfid_tag=data['rfid_tag'],
            name=data['name'],
            std=int(data['class']),
            sec=data['sec'],
            roll=int(data['roll'])
        )
        db.session.add(new_student)
        db.session.commit()
        return jsonify({"message": "Student created successfully", "student": {"id": new_student.id, "name": new_student.name}}), 201


# ==========================================
# 2. INDIVIDUAL STUDENT ENDPOINTS (GET, PATCH, DELETE)
# ==========================================

@app.route('/student/<int:student_id>', methods=['GET', 'PATCH', 'DELETE'])
def handle_single_student(student_id):
    student = Student.query.get(student_id)
    if not student:
        return jsonify({"error": f"Student with ID {student_id} not found"}), 404

    # --- GET: Fetch all details of a single student ---
    if request.method == 'GET':
        return jsonify({
            "id": student.id,
            "rfid_tag": student.rfid_tag,
            "name": student.name,
            "class": student.std,
            "sec": student.sec,
            "roll": student.roll
        }), 200

    # --- PATCH: Partial Update ---
    elif request.method == 'PATCH':
        data = request.get_json() or {}
        
        if 'rfid_tag' in data:
            existing = Student.query.filter_by(rfid_tag=data['rfid_tag']).first()
            if existing and existing.id != student_id:
                return jsonify({"error": "rfid_tag already exists"}), 400
            student.rfid_tag = data['rfid_tag']
            
        if 'name' in data:
            student.name = data['name']
        if 'class' in data:
            student.std = int(data['class'])
        if 'sec' in data:
            student.sec = data['sec']
        if 'roll' in data:
            student.roll = int(data['roll'])

        db.session.commit()
        return jsonify({
            "message": "Student updated successfully",
            "student": {
                "id": student.id,
                "rfid_tag": student.rfid_tag,
                "name": student.name,
                "class": student.std,
                "sec": student.sec,
                "roll": student.roll
            }
        }), 200

    # --- DELETE: Remove Student ---
    elif request.method == 'DELETE':
        db.session.delete(student)
        db.session.commit()
        return jsonify({"message": f"Student with ID {student_id} deleted successfully"}), 200


# ==========================================
# 3. USER COLLECTION ENDPOINTS
# ==========================================

@app.route('/user', methods=['GET', 'POST'])
def handle_users():
    if request.method == 'GET':
        users = User.query.all()
        return jsonify([{"id": u.id, "name": u.name} for u in users]), 200

    elif request.method == 'POST':
        data = request.get_json() or {}
        required_fields = ['name', 'role']
        
        for field in required_fields:
            if field not in data or data[field] is None:
                return jsonify({"error": f"{field} missing"}), 400

        requested_role = str(data['role']).strip().lower()
        if requested_role not in [r.value for r in UserRole]:
            return jsonify({"error": "Invalid role. Allowed roles are: teacher, staff, admin"}), 400

        new_user = User(name=data['name'], role=UserRole(requested_role))
        db.session.add(new_user)
        db.session.commit()
        return jsonify({"message": "User created successfully", "user": {"id": new_user.id, "name": new_user.name, "role": new_user.role.value}}), 201


# ==========================================
# 4. INDIVIDUAL USER ENDPOINTS (GET, PATCH, DELETE)
# ==========================================

@app.route('/user/<int:user_id>', methods=['GET', 'PATCH', 'DELETE'])
def handle_single_user(user_id):
    user = User.query.get(user_id)
    if not user:
        return jsonify({"error": f"User with ID {user_id} not found"}), 404

    # --- GET: Fetch all details of a single user ---
    if request.method == 'GET':
        return jsonify({
            "id": user.id,
            "name": user.name,
            "role": user.role.value
        }), 200

    # --- PATCH: Partial Update ---
    elif request.method == 'PATCH':
        data = request.get_json() or {}

        if 'name' in data:
            user.name = data['name']
            
        if 'role' in data:
            requested_role = str(data['role']).strip().lower()
            if requested_role not in [r.value for r in UserRole]:
                return jsonify({"error": "Invalid role. Allowed roles are: teacher, staff, admin"}), 400
            user.role = UserRole(requested_role)

        db.session.commit()
        return jsonify({
            "message": "User updated successfully",
            "user": {
                "id": user.id,
                "name": user.name,
                "role": user.role.value
            }
        }), 200

    # --- DELETE: Remove User ---
    elif request.method == 'DELETE':
        db.session.delete(user)
        db.session.commit()
        return jsonify({"message": f"User with ID {user_id} deleted successfully"}), 200


if __name__ == '__main__':
    app.run(debug=True)

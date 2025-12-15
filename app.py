import os
import random
import string
from bson.objectid import ObjectId
from flask import Flask, render_template, request, redirect, url_for, flash, jsonify
from flask_pymongo import PyMongo
from flask_login import LoginManager, UserMixin, login_user, login_required, logout_user, current_user
from werkzeug.security import generate_password_hash, check_password_hash

app = Flask(__name__)

# ENV CONFIG
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY")
app.config["MONGO_URI"] = os.environ.get("MONGO_URI")

mongo = PyMongo(app)

login_manager = LoginManager()
login_manager.init_app(app)
login_manager.login_view = "login"

class User(UserMixin):
    def __init__(self, user_doc):
        self.id = str(user_doc['_id'])
        self.username = user_doc['username']

@login_manager.user_loader
def load_user(user_id):
    user = mongo.db.users.find_one({"_id": ObjectId(user_id)})
    return User(user) if user else None

def generate_room_code():
    return ''.join(random.choices(string.ascii_uppercase + string.digits, k=8))

@app.route('/')
def index():
    return redirect(url_for('dashboard')) if current_user.is_authenticated else redirect(url_for('login'))

@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        user = mongo.db.users.find_one({"username": request.form.get('username')})
        if user and check_password_hash(user['password'], request.form.get('password')):
            login_user(User(user))
            return redirect(url_for('dashboard'))
        flash('Invalid credentials', 'error')
    return render_template('auth.html', mode='login')

@app.route('/register', methods=['GET', 'POST'])
def register():
    if request.method == 'POST':
        username = request.form.get('username')
        if mongo.db.users.find_one({"username": username}):
            flash('Username taken', 'error')
        else:
            hashed_pw = generate_password_hash(request.form.get('password'))
            mongo.db.users.insert_one({"username": username, "password": hashed_pw})
            flash('Account created', 'success')
            return redirect(url_for('login'))
    return render_template('auth.html', mode='register')

@app.route('/logout')
@login_required
def logout():
    logout_user()
    return redirect(url_for('login'))

@app.route('/dashboard', methods=['GET', 'POST'])
@login_required
def dashboard():
    if request.method == 'POST':
        code = generate_room_code()
        prefs = {current_user.id: request.form.get('preferences', '')}

        mongo.db.rooms.insert_one({
            "code": code,
            "name": request.form.get('room_name'),
            "admin_id": current_user.id,
            "exchange_date": request.form.get('exchange_date'),
            "is_locked": False,
            "participants": [current_user.id],
            "preferences": prefs,
            "assignments": {}
        })
        return redirect(url_for('room', code=code))

    user_rooms = list(mongo.db.rooms.find({"participants": current_user.id}))
    return render_template('dashboard.html', rooms=user_rooms)

@app.route('/join', methods=['POST'])
@login_required
def join_room():
    code = request.form.get('room_code').upper()
    room = mongo.db.rooms.find_one({"code": code})

    if not room:
        flash('Room not found', 'error')
        return redirect(url_for('dashboard'))

    if room['is_locked']:
        flash('Room locked', 'error')
        return redirect(url_for('dashboard'))

    if current_user.id not in room['participants']:
        mongo.db.rooms.update_one(
            {"code": code},
            {
                "$push": {"participants": current_user.id},
                "$set": {f"preferences.{current_user.id}": request.form.get('preferences', '')}
            }
        )

    return redirect(url_for('room', code=code))

@app.route('/room/<code>')
@login_required
def room(code):
    room = mongo.db.rooms.find_one({"code": code})
    if not room or current_user.id not in room['participants']:
        return redirect(url_for('dashboard'))

    participants = list(
        mongo.db.users.find({"_id": {"$in": [ObjectId(pid) for pid in room['participants']]}})
    )

    my_assignment = None
    target_prefs = None

    if room['is_locked'] and current_user.id in room.get('assignments', {}):
        target_id = room['assignments'][current_user.id]
        target_user = mongo.db.users.find_one({"_id": ObjectId(target_id)})
        my_assignment = target_user['username']
        target_prefs = room.get('preferences', {}).get(target_id, "No preferences listed.")

    return render_template(
        'room.html',
        room=room,
        participants=participants,
        my_assignment=my_assignment,
        target_prefs=target_prefs
    )

@app.route('/api/room/<code>')
@login_required
def room_status(code):
    room = mongo.db.rooms.find_one({"code": code})
    if not room:
        return jsonify({"error": "Not found"}), 404

    users = list(
        mongo.db.users.find({"_id": {"$in": [ObjectId(pid) for pid in room['participants']]}})
    )

    return jsonify({
        "is_locked": room['is_locked'],
        "participants": [{"username": u['username'], "id": str(u['_id'])} for u in users],
        "count": len(users)
    })

@app.route('/room/<code>/lock', methods=['POST'])
@login_required
def lock_room(code):
    room = mongo.db.rooms.find_one({"code": code})
    if room['admin_id'] != current_user.id:
        return "Unauthorized", 403

    participants = room['participants']
    if len(participants) < 2:
        flash("Need 2+ people", "error")
        return redirect(url_for('room', code=code))

    random.shuffle(participants)
    assignments = {participants[i]: participants[(i + 1) % len(participants)] for i in range(len(participants))}

    mongo.db.rooms.update_one(
        {"code": code},
        {"$set": {"is_locked": True, "assignments": assignments}}
    )

    return redirect(url_for('room', code=code))

@app.route('/credits')
def credits():
    return render_template('credits.html')

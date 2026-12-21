import os
import re
import uuid
import sqlite3
from difflib import SequenceMatcher

from flask import (
    Flask, render_template, request,
    redirect, url_for, session, flash
)

from werkzeug.security import (
    generate_password_hash, check_password_hash
)

from werkzeug.utils import secure_filename
from PIL import Image

from dotenv import load_dotenv
from google import genai


# ==========================================
# ENVIRONMENT CONFIGURATION
# ==========================================

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
ENV_PATH = os.path.join(BASE_DIR, ".env")

load_dotenv(dotenv_path=ENV_PATH, override=True)

GEMINI_API_KEY = os.getenv("GEMINI_API_KEY")

client = None

if GEMINI_API_KEY:
    client = genai.Client(api_key=GEMINI_API_KEY)


# ==========================================
# FLASK CONFIGURATION
# ==========================================

app = Flask(__name__)

app.secret_key = os.getenv(
    "FLASK_SECRET_KEY",
    "ai-lost-found-secret-key"
)

DATABASE = os.path.join(BASE_DIR, "database.db")

UPLOAD_FOLDER = os.path.join(
    BASE_DIR,
    "static",
    "uploads"
)

os.makedirs(UPLOAD_FOLDER, exist_ok=True)

app.config["UPLOAD_FOLDER"] = UPLOAD_FOLDER
app.config["MAX_CONTENT_LENGTH"] = 5 * 1024 * 1024

ALLOWED_EXTENSIONS = {
    "jpg", "jpeg", "png", "webp"
}


# ==========================================
# DATABASE CONNECTION
# ==========================================

def get_db():

    conn = sqlite3.connect(
        DATABASE,
        timeout=30,
        check_same_thread=False
    )

    conn.row_factory = sqlite3.Row

    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA busy_timeout = 30000")

    return conn


def get_db_connection():
    return get_db()


def add_column_if_missing(
    conn,
    table,
    column,
    definition
):

    columns = [
        row["name"]
        for row in conn.execute(
            f"PRAGMA table_info({table})"
        )
    ]

    if column not in columns:

        conn.execute(
            f"ALTER TABLE {table} ADD COLUMN {column} {definition}"
        )


# ==========================================
# DATABASE INITIALIZATION
# ==========================================

def init_db():

    conn = get_db()

    conn.execute("PRAGMA journal_mode=WAL")

    conn.executescript("""

    CREATE TABLE IF NOT EXISTS users (

        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT NOT NULL,
        email TEXT UNIQUE NOT NULL,
        password TEXT NOT NULL

    );


    CREATE TABLE IF NOT EXISTS admin_users (

        id INTEGER PRIMARY KEY AUTOINCREMENT,
        email TEXT UNIQUE NOT NULL,
        password TEXT NOT NULL

    );


    CREATE TABLE IF NOT EXISTS items (

        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER NOT NULL,
        item_type TEXT NOT NULL,
        name TEXT NOT NULL,
        description TEXT NOT NULL,
        location TEXT NOT NULL,
        image TEXT,
        created_at TEXT DEFAULT CURRENT_TIMESTAMP,
        status TEXT DEFAULT 'Active',
        reward_type TEXT DEFAULT 'none',
        reward_amount INTEGER,
        latitude REAL,
        longitude REAL,

        FOREIGN KEY(user_id) REFERENCES users(id)

    );


    CREATE TABLE IF NOT EXISTS conversations (

        id INTEGER PRIMARY KEY AUTOINCREMENT,
        lost_item_id INTEGER NOT NULL,
        found_item_id INTEGER NOT NULL,
        ownership_verified INTEGER DEFAULT 0,
        handover_given INTEGER DEFAULT 0,
        handover_received INTEGER DEFAULT 0,
        created_at TEXT DEFAULT CURRENT_TIMESTAMP,

        UNIQUE(lost_item_id, found_item_id),

        FOREIGN KEY(lost_item_id) REFERENCES items(id),
        FOREIGN KEY(found_item_id) REFERENCES items(id)

    );


    CREATE TABLE IF NOT EXISTS messages (

        id INTEGER PRIMARY KEY AUTOINCREMENT,
        conversation_id INTEGER NOT NULL,
        sender_id INTEGER NOT NULL,
        message TEXT NOT NULL,
        created_at TEXT DEFAULT CURRENT_TIMESTAMP,

        FOREIGN KEY(conversation_id) REFERENCES conversations(id),
        FOREIGN KEY(sender_id) REFERENCES users(id)

    );


    CREATE TABLE IF NOT EXISTS notifications (

        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER NOT NULL,
        item1_id INTEGER NOT NULL,
        item2_id INTEGER NOT NULL,
        message TEXT NOT NULL,
        conversation_id INTEGER,
        is_read INTEGER DEFAULT 0,
        created_at TEXT DEFAULT CURRENT_TIMESTAMP,

        FOREIGN KEY(user_id) REFERENCES users(id),
        FOREIGN KEY(item1_id) REFERENCES items(id),
        FOREIGN KEY(item2_id) REFERENCES items(id),
        FOREIGN KEY(conversation_id) REFERENCES conversations(id),

        UNIQUE(user_id, item1_id, item2_id)

    );


    CREATE TABLE IF NOT EXISTS message_notifications (

        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER NOT NULL,
        item1_id INTEGER NOT NULL,
        item2_id INTEGER NOT NULL,
        message TEXT NOT NULL,
        conversation_id INTEGER,
        is_read INTEGER DEFAULT 0,
        created_at TEXT DEFAULT CURRENT_TIMESTAMP,

        FOREIGN KEY(user_id) REFERENCES users(id),
        FOREIGN KEY(item1_id) REFERENCES items(id),
        FOREIGN KEY(item2_id) REFERENCES items(id),
        FOREIGN KEY(conversation_id) REFERENCES conversations(id)

    );


    CREATE TABLE IF NOT EXISTS reward_requests (

        id INTEGER PRIMARY KEY AUTOINCREMENT,
        conversation_id INTEGER NOT NULL,
        requester_id INTEGER NOT NULL,
        amount INTEGER NOT NULL,
        status TEXT DEFAULT 'Pending',
        created_at TEXT DEFAULT CURRENT_TIMESTAMP,
        updated_at TEXT DEFAULT CURRENT_TIMESTAMP,

        FOREIGN KEY(conversation_id) REFERENCES conversations(id),
        FOREIGN KEY(requester_id) REFERENCES users(id)

    );


    CREATE TABLE IF NOT EXISTS match_reviews (

        id INTEGER PRIMARY KEY AUTOINCREMENT,
        lost_item_id INTEGER NOT NULL,
        found_item_id INTEGER NOT NULL,
        status TEXT NOT NULL DEFAULT 'Pending',
        reviewed_by INTEGER,
        updated_at TEXT DEFAULT CURRENT_TIMESTAMP,

        UNIQUE(lost_item_id, found_item_id),

        FOREIGN KEY(lost_item_id) REFERENCES items(id),
        FOREIGN KEY(found_item_id) REFERENCES items(id),
        FOREIGN KEY(reviewed_by) REFERENCES admin_users(id)

    );

    """)


    # DATABASE MIGRATIONS

    add_column_if_missing(
        conn,
        "items",
        "reward_type",
        "TEXT DEFAULT 'none'"
    )

    add_column_if_missing(
        conn,
        "items",
        "reward_amount",
        "INTEGER"
    )

    add_column_if_missing(
        conn,
        "items",
        "latitude",
        "REAL"
    )

    add_column_if_missing(
        conn,
        "items",
        "longitude",
        "REAL"
    )

    add_column_if_missing(
        conn,
        "conversations",
        "ownership_verified",
        "INTEGER DEFAULT 0"
    )

    add_column_if_missing(
        conn,
        "conversations",
        "handover_given",
        "INTEGER DEFAULT 0"
    )

    add_column_if_missing(
        conn,
        "conversations",
        "handover_received",
        "INTEGER DEFAULT 0"
    )

    add_column_if_missing(
        conn,
        "conversations",
        "created_at",
        "TEXT"
    )

    add_column_if_missing(
        conn,
        "match_reviews",
        "reviewed_by",
        "INTEGER"
    )

    add_column_if_missing(
        conn,
        "match_reviews",
        "updated_at",
        "TEXT"
    )

    conn.execute("""
        UPDATE conversations
        SET created_at = CURRENT_TIMESTAMP
        WHERE created_at IS NULL OR created_at = ''
    """)

    conn.execute("""
        UPDATE match_reviews
        SET updated_at = CURRENT_TIMESTAMP
        WHERE updated_at IS NULL
    """)

    admin_email = "admin@lostfound.com"

    admin_password = generate_password_hash(
        "Admin@12345"
    )

    conn.execute("""
        INSERT OR IGNORE INTO admin_users
        (email, password)
        VALUES (?, ?)
    """, (
        admin_email,
        admin_password
    ))

    conn.commit()
    conn.close()
    # ==========================================
# AUTOMATIC PRODUCT IMAGES
# ==========================================

PRODUCT_IMAGES = {

    "pen": "https://images.unsplash.com/photo-1583485088034-697b5bc54ccd?w=600",
    "pencil": "https://images.unsplash.com/photo-1513364776144-60967b0f800f?w=600",
    "bag": "https://images.unsplash.com/photo-1553062407-98eeb64c6a62?w=600",
    "backpack": "https://images.unsplash.com/photo-1553062407-98eeb64c6a62?w=600",
    "wallet": "https://images.unsplash.com/photo-1627123424574-724758594e93?w=600",
    "phone": "https://images.unsplash.com/photo-1511707171634-5f897ff02aa9?w=600",
    "mobile": "https://images.unsplash.com/photo-1511707171634-5f897ff02aa9?w=600",
    "laptop": "https://images.unsplash.com/photo-1496181133206-80ce9b88a853?w=600",
    "watch": "https://images.unsplash.com/photo-1523275335684-37898b6baf30?w=600",
    "bottle": "https://images.unsplash.com/photo-1602143407151-7111542de6e8?w=600",
    "headphone": "https://images.unsplash.com/photo-1505740420928-5e560c06d30e?w=600",
    "book": "https://images.unsplash.com/photo-1544947950-fa07a98d237f?w=600",
    "camera": "https://images.unsplash.com/photo-1516035069371-29a1b244cc32?w=600",
    "umbrella": "https://images.unsplash.com/photo-1534274988757-a28bf1a57c17?w=600",
    "glasses": "https://images.unsplash.com/photo-1511499767150-a48a237f0083?w=600",
    "shoe": "https://images.unsplash.com/photo-1542291026-7eec264c27ff?w=600",
    "shirt": "https://images.unsplash.com/photo-1521572163474-6864f9cf17ab?w=600",
    "charger": "https://images.unsplash.com/photo-1583863788434-e58a36330cf0?w=600",
    "key": "https://images.unsplash.com/photo-1582139329536-e7284fece509?w=600"

}


def catalogue_image(name):

    name = (name or "").lower()

    for keyword, image_url in PRODUCT_IMAGES.items():

        if keyword in name:
            return image_url

    return "https://images.unsplash.com/photo-1494438639946-1ebd1d20bf85?w=600"


def item_image(item):

    if item["image"]:

        return url_for(
            "static",
            filename="uploads/" + item["image"]
        )

    return catalogue_image(item["name"])


# ==========================================
# ITEM IMAGE TEMPLATE HELPER
# ==========================================

@app.context_processor
def inject_item_image():

    return {
        "item_image": item_image
    }


# ==========================================
# NOTIFICATION COUNT
# ==========================================

@app.context_processor
def inject_notification_count():

    count = 0

    if "user_id" in session:

        conn = get_db()

        count = conn.execute("""
            SELECT
                (
                    SELECT COUNT(*)
                    FROM notifications
                    WHERE user_id = ?
                    AND is_read = 0
                )
                +
                (
                    SELECT COUNT(*)
                    FROM message_notifications
                    WHERE user_id = ?
                    AND is_read = 0
                )
        """, (
            session["user_id"],
            session["user_id"]
        )).fetchone()[0]

        conn.close()

    return {
        "unread_notification_count": count
    }


# ==========================================
# IMAGE UPLOAD VALIDATION
# ==========================================

def allowed_file(filename):

    return (
        "." in filename
        and filename.rsplit(".", 1)[1].lower()
        in ALLOWED_EXTENSIONS
    )


# ==========================================
# IMAGE HASH
# ==========================================

def average_hash(image_path):

    try:

        img = (
            Image.open(image_path)
            .convert("L")
            .resize((8, 8))
        )

        pixels = list(img.getdata())

        avg = sum(pixels) / len(pixels)

        return "".join(
            "1" if pixel >= avg else "0"
            for pixel in pixels
        )

    except Exception:

        return None


# ==========================================
# IMAGE SIMILARITY
# ==========================================

def image_similarity(path1, path2):

    if not path1 or not path2:
        return None

    if (
        not os.path.exists(path1)
        or not os.path.exists(path2)
    ):
        return None

    hash1 = average_hash(path1)
    hash2 = average_hash(path2)

    if not hash1 or not hash2:
        return None

    different = sum(
        a != b
        for a, b in zip(hash1, hash2)
    )

    return ((64 - different) / 64) * 100


# ==========================================
# TEXT MATCHING
# ==========================================

def normalize(value):

    value = str(value or "").lower()

    # Preserve Kannada and other Unicode letters
    value = re.sub(
        r"[^\w\s]",
        " ",
        value,
        flags=re.UNICODE
    )

    return " ".join(value.split())


def text_similarity(value1, value2):

    value1 = normalize(value1)
    value2 = normalize(value2)

    if not value1 or not value2:
        return 0

    sequence_score = SequenceMatcher(
        None,
        value1,
        value2
    ).ratio() * 100

    words1 = set(value1.split())
    words2 = set(value2.split())

    common_words = words1.intersection(words2)
    all_words = words1.union(words2)

    keyword_score = (
        len(common_words) / len(all_words) * 100
        if all_words else 0
    )

    return (
        sequence_score * 0.6
        + keyword_score * 0.4
    )


# ==========================================
# ITEM CATEGORY DETECTION
# ==========================================

def get_item_category(item_name, description=""):

    text = normalize(
        str(item_name or "")
        + " "
        + str(description or "")
    )

    categories = {

        "ball_pen": [
            "ball pen",
            "ballpoint pen"
        ],

        "gel_pen": [
            "gel pen"
        ],

        "fountain_pen": [
            "fountain pen",
            "ink pen"
        ],

        "pen": [
            "pen"
        ],

        "pencil": [
            "pencil",
            "colour pencil",
            "colored pencil"
        ],

        "marker": [
            "marker",
            "highlighter"
        ],

        "book": [
            "book",
            "textbook",
            "diary",
            "register",
            "journal"
        ],

        "notebook": [
            "notebook",
            "writing pad"
        ],

        "school_bag": [
            "school bag",
            "backpack",
            "rucksack"
        ],

        "handbag": [
            "handbag",
            "purse"
        ],

        "laptop_bag": [
            "laptop bag"
        ],

        "bag": [
            "bag"
        ],

        "mobile_phone": [
            "mobile phone",
            "smartphone",
            "iphone",
            "android",
            "mobile",
            "phone"
        ],

        "wallet": [
            "wallet"
        ],

        "laptop": [
            "laptop",
            "computer"
        ],

        "watch": [
            "watch",
            "wristwatch"
        ],

        "water_bottle": [
            "water bottle",
            "bottle",
            "flask"
        ],

        "keys": [
            "keychain",
            "keys",
            "key"
        ],

        "headphones": [
            "headphones",
            "headphone",
            "earphone",
            "earbuds",
            "airpods",
            "headset"
        ],

        "camera": [
            "camera",
            "dslr"
        ],

        "umbrella": [
            "umbrella"
        ],

        "glasses": [
            "sunglasses",
            "spectacles",
            "glasses"
        ]
    }

    for category, keywords in categories.items():

        for keyword in keywords:

            if keyword in text:
                return category

    return "other"


# ==========================================
# FINAL AI MATCH SCORE
# ==========================================

def calculate_match(lost, found):

    lost_name = lost["name"]
    found_name = found["name"]

    lost_description = lost["description"]
    found_description = found["description"]

    lost_location = lost["location"]
    found_location = found["location"]

    # NAME SCORE
    name_score = text_similarity(
        lost_name,
        found_name
    )

    # DESCRIPTION SCORE
    description_score = text_similarity(
        lost_description,
        found_description
    )

    # LOCATION SCORE
    location_score = text_similarity(
        lost_location,
        found_location
    )

    # TEXT MATCH SCORE
    text_score = (
        name_score * 0.45
        + description_score * 0.35
        + location_score * 0.20
    )

    photo_score = None

    # COMPARE ONLY UPLOADED PHOTOS
    if lost["image"] and found["image"]:

        lost_path = os.path.join(
            UPLOAD_FOLDER,
            lost["image"]
        )

        found_path = os.path.join(
            UPLOAD_FOLDER,
            found["image"]
        )

        photo_score = image_similarity(
            lost_path,
            found_path
        )

    # FINAL SCORE
    if photo_score is not None:

        final_score = (
            text_score * 0.70
            + photo_score * 0.30
        )

    else:

        final_score = text_score

    return round(final_score, 2)
    # ==========================================
# CREATE MATCH NOTIFICATIONS
# ==========================================

def create_match_notifications(
    conn,
    user_id,
    item1_id,
    item2_id,
    message,
    conversation_id
):

    try:

        conn.execute("""
            INSERT OR IGNORE INTO notifications
            (
                user_id,
                item1_id,
                item2_id,
                message,
                conversation_id,
                is_read,
                created_at
            )
            VALUES (?, ?, ?, ?, ?, 0, CURRENT_TIMESTAMP)
        """, (
            user_id,
            item1_id,
            item2_id,
            message,
            conversation_id
        ))

        conn.commit()

    except Exception as e:

        print("MATCH NOTIFICATION ERROR:", e)
        conn.rollback()


# ==========================================
# CREATE MESSAGE NOTIFICATION
# ==========================================

def create_message_notification(
    user_id,
    conversation_id,
    message
):

    conn = get_db()

    try:

        conversation = conn.execute("""
            SELECT lost_item_id, found_item_id
            FROM conversations
            WHERE id = ?
        """, (conversation_id,)).fetchone()

        if not conversation:
            return

        conn.execute("""
            INSERT INTO message_notifications
            (
                user_id,
                item1_id,
                item2_id,
                message,
                conversation_id,
                is_read,
                created_at
            )
            VALUES (?, ?, ?, ?, ?, 0, CURRENT_TIMESTAMP)
        """, (
            user_id,
            conversation["lost_item_id"],
            conversation["found_item_id"],
            message,
            conversation_id
        ))

        conn.commit()

    except Exception as e:

        print("MESSAGE NOTIFICATION ERROR:", e)
        conn.rollback()

    finally:
        conn.close()


# ==========================================
# COMPLETE HANDOVER
# ==========================================

def complete_handover_if_confirmed(
    conn,
    conversation_id
):

    conversation = conn.execute("""
        SELECT
            lost_item_id,
            found_item_id,
            handover_given,
            handover_received
        FROM conversations
        WHERE id = ?
    """, (conversation_id,)).fetchone()

    if not conversation:
        return

    if (
        conversation["handover_given"]
        and conversation["handover_received"]
    ):

        conn.execute("""
            UPDATE items
            SET status = 'Returned'
            WHERE id IN (?, ?)
        """, (
            conversation["lost_item_id"],
            conversation["found_item_id"]
        ))

        conn.commit()


# ==========================================
# LOGIN REQUIRED
# ==========================================

def login_required():

    return "user_id" in session


# ==========================================
# HOME / LOGIN
# ==========================================

@app.route("/", methods=["GET", "POST"])
def index():

    if request.method == "POST":

        email = request.form.get(
            "email", ""
        ).strip().lower()

        password = request.form.get(
            "password", ""
        )

        conn = get_db()

        user = conn.execute("""
            SELECT *
            FROM users
            WHERE email = ?
        """, (email,)).fetchone()

        conn.close()

        if user and check_password_hash(
            user["password"],
            password
        ):

            session.clear()

            session["user_id"] = user["id"]
            session["user_name"] = user["name"]

            flash(
                "Login successful.",
                "success"
            )

            return redirect(
                url_for("dashboard")
            )

        flash(
            "Invalid email or password.",
            "error"
        )

        return redirect(url_for("index"))

    if login_required():
        return redirect(url_for("dashboard"))

    return render_template("login.html")


# ==========================================
# REGISTER
# ==========================================

@app.route("/register", methods=["GET", "POST"])
def register():

    if request.method == "POST":

        name = request.form.get(
            "name", ""
        ).strip()

        email = request.form.get(
            "email", ""
        ).strip().lower()

        password = request.form.get(
            "password", ""
        )

        confirm_password = request.form.get(
            "confirm_password", ""
        )

        if not name or not email or not password:

            flash(
                "Please fill all required fields.",
                "error"
            )

            return redirect(url_for("register"))

        if len(password) < 8:

            flash(
                "Password must contain at least 8 characters.",
                "error"
            )

            return redirect(url_for("register"))

        if password != confirm_password:

            flash(
                "Passwords do not match.",
                "error"
            )

            return redirect(url_for("register"))

        conn = get_db()

        existing_user = conn.execute("""
            SELECT id
            FROM users
            WHERE email = ?
        """, (email,)).fetchone()

        if existing_user:

            conn.close()

            flash(
                "Email already registered.",
                "error"
            )

            return redirect(url_for("register"))

        hashed_password = generate_password_hash(password)

        try:

            conn.execute("""
                INSERT INTO users
                (
                    name,
                    email,
                    password
                )
                VALUES (?, ?, ?)
            """, (
                name,
                email,
                hashed_password
            ))

            conn.commit()

            flash(
                "Account created successfully. Please login.",
                "success"
            )

        except sqlite3.IntegrityError:

            conn.rollback()

            flash(
                "This email is already registered.",
                "error"
            )

        finally:
            conn.close()

        return redirect(url_for("index"))

    return render_template("register.html")


# ==========================================
# LOGOUT
# ==========================================

@app.route("/logout")
def logout():

    session.clear()

    flash(
        "You have been logged out.",
        "success"
    )

    return redirect(url_for("index"))


# ==========================================
# USER DASHBOARD
# ==========================================

@app.route("/dashboard")
def dashboard():

    if not login_required():
        return redirect(url_for("index"))

    conn = get_db()

    user_id = session["user_id"]

    total_lost = conn.execute("""
        SELECT COUNT(*)
        FROM items
        WHERE user_id = ?
        AND item_type = 'Lost'
    """, (user_id,)).fetchone()[0]

    total_found = conn.execute("""
        SELECT COUNT(*)
        FROM items
        WHERE user_id = ?
        AND item_type = 'Found'
    """, (user_id,)).fetchone()[0]

    total_items = conn.execute("""
        SELECT COUNT(*)
        FROM items
        WHERE user_id = ?
    """, (user_id,)).fetchone()[0]

    recent_items = conn.execute("""
        SELECT *
        FROM items
        WHERE user_id = ?
        ORDER BY id DESC
        LIMIT 4
    """, (user_id,)).fetchall()

    conn.close()

    return render_template(
        "dashboard.html",
        total_lost=total_lost,
        total_found=total_found,
        total_items=total_items,
        recent_items=recent_items
    )
    # ==========================================
# REPORT LOST / FOUND
# ==========================================

@app.route("/report", methods=["GET", "POST"])
def report():

    if not login_required():
        return redirect(url_for("index"))

    conn = get_db()

    if request.method == "POST":

        item_type = request.form.get(
            "item_type", ""
        ).strip()

        name = request.form.get(
            "name", ""
        ).strip()

        description = request.form.get(
            "description", ""
        ).strip()

        location = request.form.get(
            "location", ""
        ).strip()

        # ======================================
        # VALIDATE ITEM DETAILS
        # ======================================

        if item_type not in ["Lost", "Found"]:

            conn.close()
            flash("Select Lost or Found.", "error")

            return redirect(url_for("report"))

        if not name or not description or not location:

            conn.close()

            flash(
                "Please fill all required fields.",
                "error"
            )

            return redirect(url_for("report"))

        # ======================================
        # GPS LOCATION FOR FOUND ITEM
        # ======================================

        latitude = None
        longitude = None

        if item_type == "Found":

            try:

                latitude = float(
                    request.form.get("latitude", "")
                )

                longitude = float(
                    request.form.get("longitude", "")
                )

                if not (-90 <= latitude <= 90):
                    raise ValueError("Invalid latitude")

                if not (-180 <= longitude <= 180):
                    raise ValueError("Invalid longitude")

            except (ValueError, TypeError):

                conn.close()

                flash(
                    "Please capture Found Item GPS location.",
                    "error"
                )

                return redirect(url_for("report"))

        # ======================================
        # IMAGE UPLOAD
        # ======================================

        image_name = None

        uploaded_file = request.files.get("image")

        if uploaded_file and uploaded_file.filename:

            if not allowed_file(uploaded_file.filename):

                conn.close()

                flash(
                    "Only JPG, JPEG, PNG and WEBP images are allowed.",
                    "error"
                )

                return redirect(url_for("report"))

            extension = uploaded_file.filename.rsplit(
                ".", 1
            )[1].lower()

            image_name = str(uuid.uuid4()) + "." + extension

            image_path = os.path.join(
                app.config["UPLOAD_FOLDER"],
                image_name
            )

            try:

                uploaded_file.save(image_path)

                # Verify that uploaded file is a valid image
                with Image.open(image_path) as img:
                    img.verify()

            except Exception:

                if os.path.exists(image_path):
                    os.remove(image_path)

                conn.close()

                flash(
                    "Invalid image file. Please upload a valid image.",
                    "error"
                )

                return redirect(url_for("report"))

        # ======================================
        # REWARD SETTINGS
        # ======================================

        reward_type = "none"
        reward_amount = 0

        # Reward is available only for Lost reports
        if item_type == "Lost":

            reward_type = request.form.get(
                "reward_type",
                "none"
            ).strip()

            if reward_type not in [
                "none",
                "fixed",
                "finder_request"
            ]:

                reward_type = "none"

            if reward_type == "fixed":

                try:

                    reward_amount = int(
                        request.form.get(
                            "reward_amount",
                            "0"
                        )
                    )

                except (ValueError, TypeError):

                    reward_amount = 0

                if reward_amount < 1 or reward_amount > 1000000:

                    conn.close()

                    flash(
                        "Enter a valid reward amount.",
                        "error"
                    )

                    return redirect(url_for("report"))

        # ======================================
        # SAVE ITEM
        # ======================================

        try:

            conn.execute("""
                INSERT INTO items
                (
                    user_id,
                    item_type,
                    name,
                    description,
                    location,
                    image,
                    latitude,
                    longitude,
                    status,
                    reward_type,
                    reward_amount,
                    created_at
                )
                VALUES (
                    ?, ?, ?, ?, ?, ?, ?, ?,
                    'Active', ?, ?, CURRENT_TIMESTAMP
                )
            """, (
                session["user_id"],
                item_type,
                name,
                description,
                location,
                image_name,
                latitude,
                longitude,
                reward_type,
                reward_amount
            ))

            conn.commit()

            flash(
                item_type + " item reported successfully.",
                "success"
            )

        except Exception as e:

            conn.rollback()

            print("REPORT ERROR:", e)

            flash(
                "Unable to report item. Please try again.",
                "error"
            )

        finally:
            conn.close()

        return redirect(url_for("dashboard"))

    conn.close()

    return render_template("report.html")
    # ==========================================
# AI MATCHES
# ==========================================

@app.route("/matches")
def matches():

    if not login_required():
        return redirect(url_for("index"))

    conn = get_db()
    user_id = session["user_id"]

    all_items = conn.execute("""
        SELECT
            items.*,
            users.name AS owner_name
        FROM items
        JOIN users ON users.id = items.user_id
        WHERE items.status = 'Active'
        ORDER BY items.id DESC
    """).fetchall()

    lost_items = [
        item for item in all_items
        if item["item_type"] == "Lost"
    ]

    found_items = [
        item for item in all_items
        if item["item_type"] == "Found"
    ]

    matching_items = []

    for lost in lost_items:

        for found in found_items:

            if (
                lost["user_id"] != user_id
                and found["user_id"] != user_id
            ):
                continue

            score = calculate_match(lost, found)

            if score < 50:
                continue

            conn.execute("""
                INSERT OR IGNORE INTO conversations
                (
                    lost_item_id,
                    found_item_id,
                    ownership_verified,
                    handover_given,
                    handover_received,
                    created_at
                )
                VALUES (?, ?, 0, 0, 0, CURRENT_TIMESTAMP)
            """, (
                lost["id"],
                found["id"]
            ))

            conn.commit()

            conversation = conn.execute("""
                SELECT id
                FROM conversations
                WHERE lost_item_id = ?
                AND found_item_id = ?
            """, (
                lost["id"],
                found["id"]
            )).fetchone()

            if not conversation:
                continue

            conversation_id = conversation["id"]

            if lost["user_id"] != found["user_id"]:

                create_match_notifications(
                    conn,
                    lost["user_id"],
                    lost["id"],
                    found["id"],
                    "A possible match was found for your lost item.",
                    conversation_id
                )

                create_match_notifications(
                    conn,
                    found["user_id"],
                    found["id"],
                    lost["id"],
                    "A possible match was found for your found item.",
                    conversation_id
                )

            matching_items.append({
                "lost": lost,
                "found": found,
                "score": round(score, 2),
                "lost_owner": lost["owner_name"],
                "found_owner": found["owner_name"],
                "conversation_id": conversation_id,
                "same_user": (
                    lost["user_id"] == found["user_id"]
                ),
                "latest_id": max(
                    lost["id"],
                    found["id"]
                )
            })

    conn.close()

    # Newest matching reports first
    matching_items.sort(
        key=lambda item: item["latest_id"],
        reverse=True
    )

    return render_template(
        "matches.html",
        matching_items=matching_items,
        item_image=item_image
    )


# ==========================================
# PRIVATE CHAT
# ==========================================

@app.route(
    "/chat/<int:conversation_id>",
    methods=["GET", "POST"]
)
def chat(conversation_id):

    if not login_required():
        return redirect(url_for("index"))

    conn = get_db()
    user_id = session["user_id"]

    conversation = conn.execute("""
        SELECT
            c.*,

            l.user_id AS lost_user_id,
            l.name AS lost_name,
            l.description AS lost_description,
            l.location AS lost_location,
            l.image AS lost_image,
            l.status AS lost_status,
            l.reward_type,
            l.reward_amount,

            f.user_id AS found_user_id,
            f.name AS found_name,
            f.description AS found_description,
            f.location AS found_location,
            f.image AS found_image,
            f.status AS found_status

        FROM conversations c

        JOIN items l
            ON l.id = c.lost_item_id

        JOIN items f
            ON f.id = c.found_item_id

        WHERE c.id = ?
    """, (conversation_id,)).fetchone()

    if not conversation:

        conn.close()

        flash(
            "Conversation not found.",
            "error"
        )

        return redirect(url_for("matches"))

    if user_id not in [
        conversation["lost_user_id"],
        conversation["found_user_id"]
    ]:

        conn.close()

        flash(
            "You are not allowed to access this chat.",
            "error"
        )

        return redirect(url_for("matches"))

    is_lost_owner = (
        user_id == conversation["lost_user_id"]
    )

    is_found_owner = (
        user_id == conversation["found_user_id"]
    )

    # ======================================
    # POST ACTIONS
    # ======================================

    if request.method == "POST":

        action = request.form.get("action", "")

        # ==================================
        # SEND MESSAGE
        # ==================================

        if action == "send_message":

            message = request.form.get(
                "message", ""
            ).strip()

            if not message:

                flash(
                    "Please enter a message.",
                    "error"
                )

            elif len(message) > 1000:

                flash(
                    "Message is too long.",
                    "error"
                )

            else:

                try:

                    conn.execute("""
                        INSERT INTO messages
                        (
                            conversation_id,
                            sender_id,
                            message,
                            created_at
                        )
                        VALUES (?, ?, ?, CURRENT_TIMESTAMP)
                    """, (
                        conversation_id,
                        user_id,
                        message
                    ))

                    conn.commit()

                    receiver_id = (
                        conversation["found_user_id"]
                        if is_lost_owner
                        else conversation["lost_user_id"]
                    )

                    if receiver_id != user_id:

                        create_message_notification(
                            receiver_id,
                            conversation_id,
                            "You received a new private message."
                        )

                    flash(
                        "Message sent successfully.",
                        "success"
                    )

                except Exception as e:

                    conn.rollback()

                    print("SEND MESSAGE ERROR:", e)

                    flash(
                        "Message could not be sent.",
                        "error"
                    )

        # ==================================
        # VERIFY OWNER
        # ==================================

        elif action == "verify_owner":

            if not is_found_owner:

                flash(
                    "Only the Found item owner can verify the claimant.",
                    "error"
                )

            else:

                conn.execute("""
                    UPDATE conversations
                    SET ownership_verified = 1
                    WHERE id = ?
                """, (conversation_id,))

                conn.commit()

                flash(
                    "Ownership verification completed.",
                    "success"
                )

        # ==================================
        # FINDER HANDOVER
        # ==================================

        elif action == "finder_handed_over":

            if not is_found_owner:

                flash(
                    "Only the Found item owner can confirm handover.",
                    "error"
                )

            elif not conversation["ownership_verified"]:

                flash(
                    "Verify ownership before handover.",
                    "error"
                )

            else:

                conn.execute("""
                    UPDATE conversations
                    SET handover_given = 1
                    WHERE id = ?
                """, (conversation_id,))

                conn.commit()

                complete_handover_if_confirmed(
                    conn,
                    conversation_id
                )

                flash(
                    "Handover confirmation saved.",
                    "success"
                )

        # ==================================
        # LOST OWNER RECEIPT
        # ==================================

        elif action == "lost_confirm_received":

            if not is_lost_owner:

                flash(
                    "Only the Lost item owner can confirm receipt.",
                    "error"
                )

            elif not conversation["ownership_verified"]:

                flash(
                    "Ownership must be verified first.",
                    "error"
                )

            elif not conversation["handover_given"]:

                flash(
                    "Finder must confirm handover first.",
                    "error"
                )

            else:

                conn.execute("""
                    UPDATE conversations
                    SET handover_received = 1
                    WHERE id = ?
                """, (conversation_id,))

                conn.commit()

                complete_handover_if_confirmed(
                    conn,
                    conversation_id
                )

                flash(
                    "Receipt confirmation saved.",
                    "success"
                )

        # ==================================
        # REQUEST REWARD
        # ==================================

        elif action == "request_reward":

            if not is_found_owner:

                flash(
                    "Only the Finder can request a reward.",
                    "error"
                )

            elif conversation["reward_type"] != "finder_request":

                flash(
                    "This Lost report does not allow a requested reward.",
                    "error"
                )

            else:

                try:

                    amount = int(
                        request.form.get(
                            "reward_amount",
                            "0"
                        )
                    )

                except (ValueError, TypeError):

                    amount = 0

                if amount < 1 or amount > 1000000:

                    flash(
                        "Enter a valid reward amount.",
                        "error"
                    )

                else:

                    conn.execute("""
                        INSERT INTO reward_requests
                        (
                            conversation_id,
                            requester_id,
                            amount,
                            status,
                            created_at
                        )
                        VALUES (
                            ?, ?, ?, 'Pending', CURRENT_TIMESTAMP
                        )
                    """, (
                        conversation_id,
                        user_id,
                        amount
                    ))

                    conn.commit()

                    flash(
                        "Reward request sent.",
                        "success"
                    )

        # ==================================
        # ACCEPT / DECLINE REWARD
        # ==================================

        elif action in [
            "accept_reward",
            "decline_reward"
        ]:

            if not is_lost_owner:

                flash(
                    "Only the Lost item owner can respond to a reward request.",
                    "error"
                )

            else:

                try:

                    request_id = int(
                        request.form.get(
                            "request_id",
                            "0"
                        )
                    )

                except (ValueError, TypeError):

                    request_id = 0

                new_status = (
                    "Accepted"
                    if action == "accept_reward"
                    else "Declined"
                )

                cursor = conn.execute("""
                    UPDATE reward_requests
                    SET
                        status = ?,
                        updated_at = CURRENT_TIMESTAMP
                    WHERE id = ?
                    AND conversation_id = ?
                    AND status = 'Pending'
                """, (
                    new_status,
                    request_id,
                    conversation_id
                ))

                conn.commit()

                if cursor.rowcount:

                    flash(
                        "Reward request " + new_status.lower() + ".",
                        "success"
                    )

                else:

                    flash(
                        "Reward request not found or already updated.",
                        "error"
                    )

        conn.close()

        return redirect(
            url_for(
                "chat",
                conversation_id=conversation_id
            )
        )

    # ======================================
    # LOAD MESSAGES
    # ======================================

    messages = conn.execute("""
        SELECT
            m.*,
            u.name AS sender_name,

            CASE
                WHEN m.sender_id = ? THEN 'LOST'
                ELSE 'FOUND'
            END AS sender_type

        FROM messages m

        JOIN users u
            ON u.id = m.sender_id

        WHERE m.conversation_id = ?

        ORDER BY m.id ASC

    """, (
        conversation["lost_user_id"],
        conversation_id
    )).fetchall()

    # ======================================
    # LOAD REWARD REQUESTS
    # ======================================

    reward_requests = conn.execute("""
        SELECT
            rr.*,
            u.name AS requester_name

        FROM reward_requests rr

        JOIN users u
            ON u.id = rr.requester_id

        WHERE rr.conversation_id = ?

        ORDER BY rr.id DESC

    """, (conversation_id,)).fetchall()

    # ======================================
    # USER NAMES
    # ======================================

    lost_user = conn.execute("""
        SELECT name
        FROM users
        WHERE id = ?
    """, (
        conversation["lost_user_id"],
    )).fetchone()

    found_user = conn.execute("""
        SELECT name
        FROM users
        WHERE id = ?
    """, (
        conversation["found_user_id"],
    )).fetchone()

    # ======================================
    # CONVERSATION DATA
    # ======================================

    conv = {

        "first_type": "Lost",

        "first_item": {
            "name": conversation["lost_name"],
            "image": conversation["lost_image"]
        },

        "first_name": conversation["lost_name"],
        "first_description": conversation["lost_description"],
        "first_location": conversation["lost_location"],

        "first_user_name": (
            lost_user["name"] if lost_user else ""
        ),

        "first_status": conversation["lost_status"],

        "second_type": "Found",

        "second_item": {
            "name": conversation["found_name"],
            "image": conversation["found_image"]
        },

        "second_name": conversation["found_name"],
        "second_description": conversation["found_description"],
        "second_location": conversation["found_location"],

        "second_user_name": (
            found_user["name"] if found_user else ""
        ),

        "second_status": conversation["found_status"],

        "ownership_verified": conversation["ownership_verified"],
        "handover_given": conversation["handover_given"],
        "handover_received": conversation["handover_received"],

        "reward_type": conversation["reward_type"],
        "reward_amount": conversation["reward_amount"]
    }

    conn.close()

    return render_template(
        "chat.html",
        conv=conv,
        messages=messages,
        reward_requests=reward_requests,
        is_lost_found=True,
        is_found_owner=is_found_owner,
        is_lost_owner=is_lost_owner,
        item_image=item_image
    )
    # ==========================================
# NOTIFICATIONS
# ==========================================

@app.route("/notifications")
def notifications():

    if not login_required():
        return redirect(url_for("index"))

    conn = get_db()
    user_id = session["user_id"]

    # MATCH NOTIFICATIONS
    match_notifications = conn.execute("""
        SELECT
            n.*,
            l.name AS lost_item_name,
            f.name AS found_item_name

        FROM notifications n

        LEFT JOIN items l
            ON l.id = n.item1_id

        LEFT JOIN items f
            ON f.id = n.item2_id

        WHERE n.user_id = ?

        ORDER BY n.id DESC

    """, (user_id,)).fetchall()

    # PRIVATE MESSAGE NOTIFICATIONS
    message_notifications = conn.execute("""
        SELECT *
        FROM message_notifications
        WHERE user_id = ?
        ORDER BY id DESC
    """, (user_id,)).fetchall()

    # MARK AS READ
    conn.execute("""
        UPDATE notifications
        SET is_read = 1
        WHERE user_id = ?
    """, (user_id,))

    conn.execute("""
        UPDATE message_notifications
        SET is_read = 1
        WHERE user_id = ?
    """, (user_id,))

    conn.commit()
    conn.close()

    return render_template(
        "notifications.html",
        notifications=match_notifications,
        message_notifications=message_notifications
    )


# ==========================================
# USER HISTORY
# ==========================================

@app.route("/history")
def history():

    if not login_required():
        return redirect(url_for("index"))

    conn = get_db()
    user_id = session["user_id"]

    items = conn.execute("""
        SELECT *
        FROM items
        WHERE user_id = ?
        ORDER BY id DESC
    """, (user_id,)).fetchall()

    conn.close()

    return render_template(
        "history.html",
        items=items
    )


# ==========================================
# GEMINI AI ASSISTANT
# ==========================================

@app.route("/ai-assistant", methods=["GET", "POST"])
def ai_assistant():

    if not login_required():
        return redirect(url_for("index"))

    if request.method == "GET":

        return render_template(
            "ai_assistant.html"
        )

    data = request.get_json(silent=True) or {}

    message = data.get(
        "message",
        ""
    ).strip()

    if not message:

        return {
            "error": "Please enter a message."
        }, 400

    if len(message) > 1000:

        return {
            "error": "Message is too long."
        }, 400

    if client is None:

        return {
            "reply": "Gemini API key is not configured. Check your .env file."
        }

    try:

        response = client.models.generate_content(

            model="gemini-3.8-flash",

            contents=(
                "You are an AI assistant for a Lost and Found website. "

                "Help users with reporting lost/found items, "
                "matches, notifications, private chat and rewards. "

                "Reply in Kannada or English according to the user's language. "

                "Give simple and beginner-friendly answers. "

                "Do not claim to access private user data.\n\n"

                + message
            )
        )

        return {
            "reply": response.text or "Please try again."
        }

    except Exception as e:

        print(
            "AI ASSISTANT ERROR:",
            e
        )

        return {
            "error": "AI Assistant is temporarily unavailable."
        }, 500
        # ==========================================
# ADMIN LOGIN
# ==========================================

@app.route("/admin-login", methods=["GET", "POST"])
def admin_login():

    if request.method == "POST":

        email = request.form.get(
            "email", ""
        ).strip().lower()

        password = request.form.get(
            "password", ""
        )

        conn = get_db()

        admin = conn.execute("""
            SELECT *
            FROM admin_users
            WHERE email = ?
        """, (email,)).fetchone()

        conn.close()

        if admin and check_password_hash(
            admin["password"],
            password
        ):

            session["admin_id"] = admin["id"]
            session["admin_email"] = admin["email"]

            return redirect(
                url_for("admin_dashboard")
            )

        flash(
            "Invalid admin email or password.",
            "error"
        )

        return redirect(
            url_for("admin_login")
        )

    return render_template("admin_login.html")


# ==========================================
# ADMIN REQUIRED
# ==========================================

def admin_required():

    if not session.get("admin_id"):

        flash(
            "Admin login required.",
            "error"
        )

        return False

    return True


# ==========================================
# ADMIN DASHBOARD
# ==========================================

@app.route("/admin")
@app.route("/admin-dashboard")
def admin_dashboard():

    if not admin_required():
        return redirect(url_for("admin_login"))

    conn = get_db()

    total_users = conn.execute("""
        SELECT COUNT(*) AS total
        FROM users
    """).fetchone()["total"]

    total_items = conn.execute("""
        SELECT COUNT(*) AS total
        FROM items
    """).fetchone()["total"]

    total_lost = conn.execute("""
        SELECT COUNT(*) AS total
        FROM items
        WHERE item_type = 'Lost'
    """).fetchone()["total"]

    total_found = conn.execute("""
        SELECT COUNT(*) AS total
        FROM items
        WHERE item_type = 'Found'
    """).fetchone()["total"]

    total_matches = conn.execute("""
        SELECT COUNT(*) AS total
        FROM conversations
    """).fetchone()["total"]

    conn.close()

    return render_template(
        "admin.html",
        total_users=total_users,
        total_items=total_items,
        total_lost=total_lost,
        total_found=total_found,
        total_matches=total_matches
    )


# ==========================================
# ADMIN USERS
# ==========================================

@app.route("/admin-users")
def admin_users():

    if not admin_required():
        return redirect(url_for("admin_login"))

    conn = get_db()

    users = conn.execute("""
        SELECT
            id,
            name,
            email
        FROM users
        ORDER BY id DESC
    """).fetchall()

    conn.close()

    return render_template(
        "admin_users.html",
        users=users
    )


# ==========================================
# ADMIN PRODUCTS
# ==========================================

@app.route("/admin-products")
def admin_products():

    if not admin_required():
        return redirect(url_for("admin_login"))

    conn = get_db()

    category = request.args.get(
        "category",
        "All"
    )

    if category == "Lost":

        products = conn.execute("""
            SELECT
                items.*,
                users.name AS owner_name,
                users.email AS owner_email

            FROM items

            JOIN users
                ON users.id = items.user_id

            WHERE items.item_type = 'Lost'

            ORDER BY items.id DESC

        """).fetchall()

    elif category == "Found":

        products = conn.execute("""
            SELECT
                items.*,
                users.name AS owner_name,
                users.email AS owner_email

            FROM items

            JOIN users
                ON users.id = items.user_id

            WHERE items.item_type = 'Found'

            ORDER BY items.id DESC

        """).fetchall()

    else:

        products = conn.execute("""
            SELECT
                items.*,
                users.name AS owner_name,
                users.email AS owner_email

            FROM items

            JOIN users
                ON users.id = items.user_id

            ORDER BY items.id DESC

        """).fetchall()

    conn.close()

    return render_template(
        "admin_products.html",
        products=products,
        items=products,
        category=category
    )
    # ==========================================
# ADMIN MATCHES
# ==========================================

@app.route("/admin-matches", methods=["GET", "POST"])
def admin_matches():

    if not admin_required():
        return redirect(url_for("admin_login"))

    conn = get_db()

    if request.method == "POST":

        lost_id = request.form.get("lost_id", type=int)
        found_id = request.form.get("found_id", type=int)
        action = request.form.get("action", "").strip().lower()

        if not lost_id or not found_id:
            conn.close()
            flash("Invalid matching item details.")
            return redirect(url_for("admin_matches"))

        if action not in ("approve", "reject"):
            conn.close()
            flash("Invalid review action.")
            return redirect(url_for("admin_matches"))

        lost_item = conn.execute("""
            SELECT *
            FROM items
            WHERE id = ?
              AND item_type = 'Lost'
              AND status IN ('Active', 'Returned')
        """, (lost_id,)).fetchone()

        found_item = conn.execute("""
            SELECT *
            FROM items
            WHERE id = ?
              AND item_type = 'Found'
              AND status IN ('Active', 'Returned')
        """, (found_id,)).fetchone()

        if not lost_item or not found_item:
            conn.close()
            flash("Matching items not found.")
            return redirect(url_for("admin_matches"))

        score = calculate_match(lost_item, found_item)

        if score < 50:
            conn.close()
            flash("Match score is below the required limit.")
            return redirect(url_for("admin_matches"))

        review_status = (
            "Approved" if action == "approve"
            else "Rejected"
        )

        conn.execute("""
            INSERT INTO match_reviews
            (
                lost_item_id,
                found_item_id,
                status,
                reviewed_by,
                updated_at
            )
            VALUES (?, ?, ?, ?, CURRENT_TIMESTAMP)

            ON CONFLICT(lost_item_id, found_item_id)
            DO UPDATE SET
                status = excluded.status,
                reviewed_by = excluded.reviewed_by,
                updated_at = CURRENT_TIMESTAMP
        """, (
            lost_id,
            found_id,
            review_status,
            session["admin_id"]
        ))

        conn.commit()
        conn.close()

        flash(f"Match {review_status.lower()} successfully.")

        return redirect(url_for("admin_matches"))

    lost_items = conn.execute("""
        SELECT
            items.*,
            users.name AS user_name,
            users.email AS user_email
        FROM items
        JOIN users ON users.id = items.user_id
        WHERE items.item_type = 'Lost'
          AND items.status IN ('Active', 'Returned')
        ORDER BY items.id DESC
    """).fetchall()

    found_items = conn.execute("""
        SELECT
            items.*,
            users.name AS user_name,
            users.email AS user_email
        FROM items
        JOIN users ON users.id = items.user_id
        WHERE items.item_type = 'Found'
          AND items.status IN ('Active', 'Returned')
        ORDER BY items.id DESC
    """).fetchall()

    matching_items = []

    for lost in lost_items:

        for found in found_items:

            score = calculate_match(lost, found)

            if score < 50:
                continue

            review = conn.execute("""
                SELECT status
                FROM match_reviews
                WHERE lost_item_id = ?
                  AND found_item_id = ?
            """, (
                lost["id"],
                found["id"]
            )).fetchone()

            review_status = (
                review["status"] if review else "Pending"
            )

            conversation = conn.execute("""
                SELECT id
                FROM conversations
                WHERE lost_item_id = ?
                  AND found_item_id = ?
            """, (
                lost["id"],
                found["id"]
            )).fetchone()

            conversation_id = (
                conversation["id"] if conversation else None
            )

            matching_items.append({

                "lost": lost,
                "found": found,

                "lost_id": lost["id"],
                "found_id": found["id"],

                "lost_name": lost["name"],
                "found_name": found["name"],

                "lost_description": lost["description"],
                "found_description": found["description"],

                "lost_location": lost["location"],
                "found_location": found["location"],

                "lost_owner": lost["user_name"],
                "found_owner": found["user_name"],

                "lost_status": lost["status"],
                "found_status": found["status"],

                "lost_image": item_image(lost),
                "found_image": item_image(found),

                "score": score,
                "review_status": review_status,
                "conversation_id": conversation_id,

                "same_user": (
                    lost["user_id"] == found["user_id"]
                )
            })

    conn.close()

    matching_items.sort(
        key=lambda item: item["score"],
        reverse=True
    )

    return render_template(
        "admin_matches.html",
        matching_items=matching_items,
        matches=matching_items
    )


# ==========================================
# ADMIN REVIEW MATCH
# ==========================================

@app.route(
    "/admin-review-match/<int:lost_id>/<int:found_id>",
    methods=["GET", "POST"]
)
def admin_review_match(lost_id, found_id):

    if not admin_required():
        return redirect(url_for("admin_login"))

    conn = get_db()

    lost_item = conn.execute("""
        SELECT *
        FROM items
        WHERE id = ?
          AND item_type = 'Lost'
    """, (lost_id,)).fetchone()

    found_item = conn.execute("""
        SELECT *
        FROM items
        WHERE id = ?
          AND item_type = 'Found'
    """, (found_id,)).fetchone()

    if not lost_item or not found_item:
        conn.close()
        flash("Items not found.", "error")
        return redirect(url_for("admin_matches"))

    review = conn.execute("""
        SELECT *
        FROM match_reviews
        WHERE lost_item_id = ?
          AND found_item_id = ?
    """, (
        lost_id,
        found_id
    )).fetchone()

    if request.method == "POST":

        decision = request.form.get("decision", "")

        if decision not in ["Approved", "Rejected"]:

            conn.close()

            flash("Invalid review decision.", "error")

            return redirect(url_for(
                "admin_review_match",
                lost_id=lost_id,
                found_id=found_id
            ))

        conn.execute("""
            INSERT INTO match_reviews
            (
                lost_item_id,
                found_item_id,
                status,
                reviewed_by,
                updated_at
            )
            VALUES (?, ?, ?, ?, CURRENT_TIMESTAMP)

            ON CONFLICT(lost_item_id, found_item_id)
            DO UPDATE SET
                status = excluded.status,
                reviewed_by = excluded.reviewed_by,
                updated_at = CURRENT_TIMESTAMP
        """, (
            lost_id,
            found_id,
            decision,
            session["admin_id"]
        ))

        conn.commit()
        conn.close()

        flash("Match review updated.", "success")

        return redirect(url_for("admin_matches"))

    conn.close()

    return render_template(
        "admin_review_match.html",
        lost_item=lost_item,
        found_item=found_item,
        review=review
    )


# ==========================================
# ADMIN LOGOUT
# ==========================================

@app.route("/admin-logout")
def admin_logout():

    session.pop("admin_id", None)
    session.pop("admin_email", None)

    flash("Admin logged out.", "success")

    return redirect(url_for("admin_login"))


# ==========================================
# CUSTOM 404 PAGE
# ==========================================

@app.errorhandler(404)
def page_not_found(error):

    return render_template("404.html"), 404


# ==========================================
# START APPLICATION
# ==========================================
# Initialize database when the app starts
init_db()

if __name__ == "__main__":
    app.run(
        host="0.0.0.0",
        port=5000,
        debug=False
    )
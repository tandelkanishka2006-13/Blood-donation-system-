from flask import Flask, render_template, request, redirect, url_for, session
import mysql.connector
from werkzeug.security import generate_password_hash, check_password_hash
from dotenv import load_dotenv
import os
load_dotenv()

app = Flask(__name__)

app.secret_key = "bloodconnect-secret-key"

# ---------------- MYSQL CONNECTION ----------------

db = mysql.connector.connect(
    host=os.getenv("DB_HOST"),
    user=os.getenv("DB_USER"),
    password=os.getenv("DB_PASSWORD"),
    database=os.getenv("DB_NAME")
)


# ---------------- HOME ----------------

@app.route("/")
def home():
    return render_template("index.html")


# ---------------- REGISTER ----------------

@app.route("/register", methods=["GET", "POST"])
def register():

    if request.method == "POST":

        name = request.form.get("name", "").strip()
        email = request.form.get("email", "").strip()
        password = request.form.get("password", "")
        role = request.form.get("role", "")

        if not name or not email or not password or role not in ["donor", "requester"]:
            return render_template(
                "register.html",
                error="Please fill in all fields correctly."
            )

        cursor = db.cursor()

        cursor.execute(
            "SELECT user_id FROM users WHERE email = %s",
            (email,)
        )

        existing_user = cursor.fetchone()

        if existing_user:
            cursor.close()
            return render_template(
                "register.html",
                error="This email is already registered."
            )

        hashed_password = generate_password_hash(password)

        cursor.execute(
            """
            INSERT INTO users (name, email, password, role)
            VALUES (%s, %s, %s, %s)
            """,
            (name, email, hashed_password, role)
        )

        db.commit()
        cursor.close()

        return render_template(
            "register.html",
            success="Registration successful! You can now log in."
        )

    return render_template("register.html")


# ---------------- LOGIN ----------------

@app.route("/login", methods=["GET", "POST"])
def login():

    if request.method == "POST":

        email = request.form.get("email", "").strip()
        password = request.form.get("password", "")

        cursor = db.cursor(dictionary=True)

        cursor.execute(
            "SELECT * FROM users WHERE email = %s",
            (email,)
        )

        user = cursor.fetchone()
        cursor.close()

        if user and check_password_hash(user["password"], password):

            session["user_id"] = user["user_id"]
            session["name"] = user["name"]
            session["role"] = user["role"]

            return redirect(url_for("dashboard"))

        return render_template(
            "login.html",
            error="Invalid email or password."
        )

    return render_template("login.html")


# ---------------- DASHBOARD ROUTER ----------------

@app.route("/dashboard")
def dashboard():

    if "user_id" not in session:
        return redirect(url_for("login"))

    if session["role"] == "donor":
        return redirect(url_for("donor_dashboard"))

    if session["role"] == "requester":
        return redirect(url_for("requester_dashboard"))

    return redirect(url_for("login"))


# ---------------- DONOR DASHBOARD ----------------

@app.route("/donor-dashboard", methods=["GET", "POST"])
def donor_dashboard():

    if "user_id" not in session:
        return redirect(url_for("login"))

    if session["role"] != "donor":
        return redirect(url_for("dashboard"))

    cursor = db.cursor(dictionary=True)

    # Count unread chat messages
    cursor.execute(
        """
        SELECT COUNT(*) AS unread_count
        FROM messages
        WHERE receiver_id = %s
          AND is_read = 0
        """,
        (session["user_id"],)
    )

    unread_count = cursor.fetchone()["unread_count"]

    if request.method == "POST":

        blood_group = request.form.get("blood_group")
        phone = request.form.get("phone", "").strip()
        location = request.form.get("location", "").strip()
        availability = request.form.get("availability")

        if not blood_group or not phone or not location:
            cursor.close()

            return render_template(
                "donor_dashboard.html",
                name=session["name"],
                error="Please fill in all fields.",
                unread_count=unread_count
            )

        cursor.execute(
            """
            SELECT donor_id
            FROM donor_profiles
            WHERE user_id = %s
            """,
            (session["user_id"],)
        )

        existing_profile = cursor.fetchone()

        if existing_profile:

            cursor.execute(
                """
                UPDATE donor_profiles
                SET blood_group = %s,
                    phone = %s,
                    location = %s,
                    availability = %s
                WHERE user_id = %s
                """,
                (
                    blood_group,
                    phone,
                    location,
                    availability,
                    session["user_id"]
                )
            )

        else:

            cursor.execute(
                """
                INSERT INTO donor_profiles
                (user_id, blood_group, phone, location, availability)
                VALUES (%s, %s, %s, %s, %s)
                """,
                (
                    session["user_id"],
                    blood_group,
                    phone,
                    location,
                    availability
                )
            )

        db.commit()

    # Get donor's current profile
    cursor.execute(
        """
        SELECT blood_group, location, availability
        FROM donor_profiles
        WHERE user_id = %s
        """,
        (session["user_id"],)
    )

    donor = cursor.fetchone()

    matching_requests = []

    # Find pending requests matching this donor
    # Also show requests already accepted by this donor
    if donor and donor["availability"] == 1:

        cursor.execute(
            """
            SELECT
                br.request_id,
                u.name AS requester_name,
                br.blood_group,
                br.location,
                br.hospital,
                br.urgency,
                br.status
            FROM blood_requests br
            JOIN users u
                ON br.user_id = u.user_id
            WHERE br.blood_group = %s
              AND LOWER(TRIM(br.location)) = LOWER(TRIM(%s))
              AND (
                  br.status = 'Pending'
                  OR br.donor_id = (
                      SELECT donor_id
                      FROM donor_profiles
                      WHERE user_id = %s
                  )
              )
            ORDER BY
                CASE br.urgency
                    WHEN 'Critical' THEN 1
                    WHEN 'Urgent' THEN 2
                    WHEN 'Normal' THEN 3
                END,
                br.created_at ASC
            """,
            (
                donor["blood_group"],
                donor["location"],
                session["user_id"]
            )
        )

        matching_requests = cursor.fetchall()

    cursor.close()

    return render_template(
        "donor_dashboard.html",
        name=session["name"],
        donor=donor,
        requests=matching_requests,
        unread_count=unread_count,
        success=(
            "Donor profile saved successfully!"
            if request.method == "POST"
            else None
        )
    )


# ---------------- REQUESTER DASHBOARD ----------------

@app.route("/requester-dashboard", methods=["GET", "POST"])
def requester_dashboard():

    if "user_id" not in session:
        return redirect(url_for("login"))

    if session["role"] != "requester":
        return redirect(url_for("dashboard"))

    cursor = db.cursor(dictionary=True)

    # Count unread chat messages
    cursor.execute(
        """
        SELECT COUNT(*) AS unread_count
        FROM messages
        WHERE receiver_id = %s
          AND is_read = 0
        """,
        (session["user_id"],)
    )

    unread_count = cursor.fetchone()["unread_count"]

    if request.method == "POST":

        blood_group = request.form.get("blood_group")
        location = request.form.get("location", "").strip()
        hospital = request.form.get("hospital", "").strip()
        urgency = request.form.get("urgency")

        if (
            not blood_group
            or not location
            or not hospital
            or urgency not in ["Normal", "Urgent", "Critical"]
        ):

            cursor.execute(
                """
                SELECT *
                FROM blood_requests
                WHERE user_id = %s
                ORDER BY created_at DESC
                """,
                (session["user_id"],)
            )

            requests_list = cursor.fetchall()
            cursor.close()

            return render_template(
                "requester_dashboard.html",
                name=session["name"],
                error="Please fill in all fields correctly.",
                requests=requests_list,
                unread_count=unread_count
            )

        cursor.execute(
            """
            INSERT INTO blood_requests
            (user_id, blood_group, location, hospital, urgency)
            VALUES (%s, %s, %s, %s, %s)
            """,
            (
                session["user_id"],
                blood_group,
                location,
                hospital,
                urgency
            )
        )

        db.commit()

    # Get all requests made by this requester
    cursor.execute(
        """
        SELECT
            br.*,
            u.name AS donor_name,
            dp.phone AS donor_phone,
            dp.location AS donor_location
        FROM blood_requests br
        LEFT JOIN donor_profiles dp
            ON br.donor_id = dp.donor_id
        LEFT JOIN users u
            ON dp.user_id = u.user_id
        WHERE br.user_id = %s
        ORDER BY br.created_at DESC
        """,
        (session["user_id"],)
    )

    requests_list = cursor.fetchall()
    cursor.close()

    if request.method == "POST":
        return render_template(
            "requester_dashboard.html",
            name=session["name"],
            success="Blood request submitted successfully!",
            requests=requests_list,
            unread_count=unread_count
        )

    return render_template(
        "requester_dashboard.html",
        name=session["name"],
        requests=requests_list,
        unread_count=unread_count
    )

            
               

# ---------------- MATCHING DONORS ----------------

@app.route("/matches")
def matches():

    if "user_id" not in session:
        return redirect(url_for("login"))

    if session["role"] != "requester":
        return redirect(url_for("dashboard"))

    cursor = db.cursor(dictionary=True)

    # Get the requester's latest blood request
    cursor.execute(
        """
        SELECT *
        FROM blood_requests
        WHERE user_id = %s
        ORDER BY created_at DESC
        LIMIT 1
        """,
        (session["user_id"],)
    )

    blood_request = cursor.fetchone()

    if not blood_request:
        cursor.close()

        return render_template(
            "matches.html",
            matches=[]
        )

    # Find available donors with matching
    # blood group AND location
    cursor.execute(
        """
        SELECT
            u.name,
            d.blood_group,
            d.phone,
            d.location
        FROM donor_profiles d
        JOIN users u
            ON d.user_id = u.user_id
        WHERE d.blood_group = %s
          AND LOWER(TRIM(d.location)) = LOWER(TRIM(%s))
          AND d.availability = 1
        """,
        (
            blood_request["blood_group"],
            blood_request["location"]
        )
    )

    matching_donors = cursor.fetchall()

    cursor.close()

    return render_template(
        "matches.html",
        matches=matching_donors
    )
    # ---------------- ACCEPT BLOOD REQUEST ----------------

# ---------------- ACCEPT BLOOD REQUEST ----------------

@app.route("/accept-request/<int:request_id>", methods=["POST"])
def accept_request(request_id):

    if "user_id" not in session:
        return redirect(url_for("login"))

    if session["role"] != "donor":
        return redirect(url_for("dashboard"))

    cursor = db.cursor(dictionary=True)

    # Get donor_id of the currently logged-in donor
    cursor.execute(
        """
        SELECT donor_id
        FROM donor_profiles
        WHERE user_id = %s
        """,
        (session["user_id"],)
    )

    donor = cursor.fetchone()

    if not donor:
        cursor.close()
        return redirect(url_for("donor_dashboard"))

    donor_id = donor["donor_id"]

    # Accept the selected request
    cursor.execute(
        """
        UPDATE blood_requests
        SET status = 'Accepted',
            donor_id = %s
        WHERE request_id = %s
          AND status = 'Pending'
        """,
        (
            donor_id,
            request_id
        )
    )

    db.commit()

    cursor.close()

    return redirect(url_for("donor_dashboard"))

    # ---------------- FULFILL BLOOD REQUEST ----------------

@app.route("/fulfill-request/<int:request_id>", methods=["POST"])
def fulfill_request(request_id):

    if "user_id" not in session:
        return redirect(url_for("login"))

    if session["role"] != "requester":
        return redirect(url_for("dashboard"))

    cursor = db.cursor()

    cursor.execute(
        """
        UPDATE blood_requests
        SET status = 'Fulfilled'
        WHERE request_id = %s
          AND user_id = %s
          AND status = 'Accepted'
        """,
        (
            request_id,
            session["user_id"]
        )
    )

    db.commit()
    cursor.close()

    return redirect(url_for("requester_dashboard"))
    # ---------------- CLOSE BLOOD REQUEST ----------------

@app.route("/close-request/<int:request_id>", methods=["POST"])
def close_request(request_id):

    if "user_id" not in session:
        return redirect(url_for("login"))

    if session["role"] != "requester":
        return redirect(url_for("dashboard"))
 

    cursor = db.cursor()

    cursor.execute(
        """
        UPDATE blood_requests
        SET status = 'Closed'
        WHERE request_id = %s
          AND user_id = %s
          AND status = 'Fulfilled'
        """,
        (
            request_id,
            session["user_id"]
        )
    )

    db.commit()
    cursor.close()

    return redirect(url_for("requester_dashboard"))
    # ---------------- CHAT ----------------

@app.route("/chat/<int:request_id>", methods=["GET"])
def chat(request_id):

    if "user_id" not in session:
        return redirect(url_for("login"))

    cursor = db.cursor(dictionary=True)

    # Get request and check the requester/donor
    cursor.execute(
        """
        SELECT
            br.request_id,
            br.status,
            br.user_id AS requester_id,
            br.donor_id,
            ru.name AS requester_name,
            du.name AS donor_name
        FROM blood_requests br
        JOIN users ru
            ON br.user_id = ru.user_id
        LEFT JOIN donor_profiles dp
            ON br.donor_id = dp.donor_id
        LEFT JOIN users du
            ON dp.user_id = du.user_id
        WHERE br.request_id = %s
        """,
        (request_id,)
    )

    blood_request = cursor.fetchone()

    if not blood_request:
        cursor.close()
        return redirect(url_for("dashboard"))

    # Only requester or assigned donor can access the chat
    donor_user_id = None

    cursor.execute(
        """
        SELECT user_id
        FROM donor_profiles
        WHERE donor_id = %s
        """,
        (blood_request["donor_id"],)
    )

    donor = cursor.fetchone()

    if donor:
        donor_user_id = donor["user_id"]

    if session["user_id"] not in [
        blood_request["requester_id"],
        donor_user_id
    ]:
        cursor.close()
        return redirect(url_for("dashboard"))

    # Mark messages sent TO the current user as read
    cursor.execute(
        """
        UPDATE messages
        SET is_read = 1
        WHERE request_id = %s
          AND receiver_id = %s
          AND is_read = 0
        """,
        (
            request_id,
            session["user_id"]
        )
    )

    db.commit()

    # Get all messages for this request
    cursor.execute(
        """
        SELECT
            m.message_id,
            m.sender_id,
            m.receiver_id,
            m.message,
            m.sent_at,
            m.is_read,
            u.name AS sender_name
        FROM messages m
        JOIN users u
            ON m.sender_id = u.user_id
        WHERE m.request_id = %s
        ORDER BY m.sent_at ASC
        """,
        (request_id,)
    )

    messages = cursor.fetchall()

    cursor.close()

    return render_template(
        "chat.html",
        request_data=blood_request,
        messages=messages
    )


# ---------------- SEND MESSAGE ----------------

@app.route("/send-message/<int:request_id>", methods=["POST"])
def send_message(request_id):

    if "user_id" not in session:
        return redirect(url_for("login"))

    message = request.form.get("message", "").strip()

    if not message:
        return redirect(url_for("chat", request_id=request_id))

    cursor = db.cursor(dictionary=True)

    # Get request information
    cursor.execute(
        """
        SELECT
            br.request_id,
            br.status,
            br.user_id AS requester_id,
            br.donor_id
        FROM blood_requests br
        WHERE br.request_id = %s
        """,
        (request_id,)
    )

    blood_request = cursor.fetchone()

    if not blood_request:
        cursor.close()
        return redirect(url_for("dashboard"))

    # Find donor's user ID
    cursor.execute(
        """
        SELECT user_id
        FROM donor_profiles
        WHERE donor_id = %s
        """,
        (blood_request["donor_id"],)
    )

    donor = cursor.fetchone()

    if not donor:
        cursor.close()
        return redirect(url_for("dashboard"))

    donor_user_id = donor["user_id"]

    # Only requester or assigned donor can send messages
    if session["user_id"] == blood_request["requester_id"]:
        receiver_id = donor_user_id

    elif session["user_id"] == donor_user_id:
        receiver_id = blood_request["requester_id"]

    else:
        cursor.close()
        return redirect(url_for("dashboard"))

    # Save message
    cursor.execute(
        """
        INSERT INTO messages
        (request_id, sender_id, receiver_id, message,is_read)
        VALUES (%s, %s, %s, %s,0)
        """,
        (
            request_id,
            session["user_id"],
            receiver_id,
            message
        )
    )

    db.commit()
    cursor.close()

    return redirect(url_for("chat", request_id=request_id))
# ---------------- LOGOUT ----------------

@app.route("/logout")
def logout():

    session.clear()

    return redirect(url_for("login"))


# ---------------- RUN APPLICATION ----------------

if __name__ == "__main__":
    app.run(debug=True)
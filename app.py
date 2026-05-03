from email.mime import image
from email.mime.text import MIMEText
import smtplib

from flask import Flask, render_template, request, redirect, session, flash, make_response, url_for
from flask_mail import Mail, Message
import sqlite3   # ✅ changed
import random
import config
import os
from werkzeug.utils import secure_filename
from flask_bcrypt import Bcrypt
import razorpay
import traceback
from utils.pdf_generator import generate_pdf
from io import BytesIO
from xhtml2pdf import pisa

app = Flask(__name__)
app.secret_key = config.SECRET_KEY

bcrypt = Bcrypt(app)   # ✅ attach to app

# ✅ SQLite DB path
DATABASE = "database.db"

# ✅ DB connection function (IMPORTANT)
def get_db_connection():
    conn = sqlite3.connect(config.DB_NAME)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn

# Upload folder
app.config['USER_UPLOAD_FOLDER'] = os.path.join('static', 'uploads', 'users')

# Razorpay
razorpay_client = razorpay.Client(
    auth=(config.RAZORPAY_KEY_ID, config.RAZORPAY_KEY_SECRET)
)
#---------------------------------------------------------------
app.config['MAIL_SERVER'] = config.MAIL_SERVER
app.config['MAIL_PORT'] = config.MAIL_PORT
app.config['MAIL_USE_TLS'] = config.MAIL_USE_TLS
app.config['MAIL_USERNAME'] = config.MAIL_USERNAME
app.config['MAIL_PASSWORD'] = config.MAIL_PASSWORD

mail = Mail(app)
#------------------------------------------------------------
# ---------------- RAZORPAY ----------------
razorpay_client = razorpay.Client(
    auth=(config.RAZORPAY_KEY_ID, config.RAZORPAY_KEY_SECRET)
)

# ------------ HOME ROUTE ----------------
@app.route('/')
def home():
    return render_template('user/user_login.html')


# ---------------------------------------------------------
# ROUTE: ADMIN SIGNUP (SEND OTP)
# ---------------------------------------------------------
@app.route('/admin-signup', methods=['GET', 'POST'])
def admin_signup():

    if request.method == "GET":
        return render_template("admin/admin_signup.html")

    name = request.form['name']
    email = request.form['email']

    conn = get_db_connection()
    cursor = conn.cursor()

    # ✅ SQLite query
    cursor.execute("SELECT admin_id FROM admin WHERE email = ?", (email,))
    existing_admin = cursor.fetchone()

    cursor.close()
    conn.close()

    if existing_admin:
        flash("This email is already registered. Please login instead.", "danger")
        return redirect('/admin-signup')

    session['signup_name'] = name
    session['signup_email'] = email

    otp = random.randint(100000, 999999)
    session['otp'] = otp

    message = Message(
        subject="SmartCart Admin OTP",
        sender=app.config['MAIL_USERNAME'],
        recipients=[email]
    )
    message.body = f"Your OTP for SmartCart Admin Registration is: {otp}"

    try:
        mail.send(message)
        print("✅ OTP mail sent successfully")
    except Exception as e:
        print("❌ OTP mail error:", e)
        flash("OTP mail not sent. Check your mail configuration.", "danger")
        return redirect('/admin-signup')

    flash("OTP sent to your email!", "success")
    return redirect('/verify-otp')
# ---------------------------------------------------------
# ROUTE 2: DISPLAY OTP PAGE
# ---------------------------------------------------------
@app.route('/verify-otp', methods=['GET'])
def verify_otp_get():
    return render_template("admin/verify_otp.html")


# ============================================================
# ROUTE 3: VERIFY OTP + SAVE ADMIN + SEND APPROVAL MAIL
# ============================================================
@app.route('/verify-otp', methods=['POST'])
def verify_otp_post():

    user_otp = request.form.get('otp')          # ✅ safe
    password = request.form.get('password')     # ✅ safe

    # 🔥 validation
    if not user_otp or not password:
        flash("Enter OTP and Password", "danger")
        return redirect('/verify-otp')

    if str(session.get('otp')) != str(user_otp):
        flash("Invalid OTP. Try again!", "danger")
        return redirect('/verify-otp')

    hashed_password = bcrypt.generate_password_hash(password).decode('utf-8')

    conn = get_db_connection()
    cursor = conn.cursor()

    cursor.execute("""
        INSERT INTO admin (name, email, password, status)
        VALUES (?, ?, ?, ?)
    """, (
        session.get('signup_name'),
        session.get('signup_email'),
        hashed_password,
        'pending'
    ))

    conn.commit()
    admin_id = cursor.lastrowid

    cursor.close()
    conn.close()

    approve_link = url_for('approve_admin', admin_id=admin_id, _external=True)
    reject_link = url_for('reject_admin', admin_id=admin_id, _external=True)

    message = Message(
        subject="New Admin Approval Request",
        sender=app.config['MAIL_USERNAME'],
        recipients=[app.config['MAIL_USERNAME']]
    )

    message.body = f"""
New admin registered and is waiting for approval.

Name: {session.get('signup_name')}
Email: {session.get('signup_email')}

Approve Admin:
{approve_link}

Reject Admin:
{reject_link}
"""

    try:
        mail.send(message)
    except Exception as e:
        print("Mail error:", e)

    session.pop('otp', None)
    session.pop('signup_name', None)
    session.pop('signup_email', None)

    flash("Registration successful! Wait for approval.", "info")
    return redirect('/admin-login')


# ============================================================
# ROUTE 4: ADMIN LOGIN
# ============================================================
@app.route('/admin-login', methods=['GET', 'POST'])
def admin_login():

    if request.method == 'POST':

        email = request.form['email']
        password = request.form['password']

        conn = get_db_connection()
        cursor = conn.cursor()

        cursor.execute("SELECT * FROM admin WHERE email = ?", (email,))
        admin = cursor.fetchone()

        cursor.close()
        conn.close()

        if admin is None:
            flash("Email not found!", "danger")
            return redirect('/admin-login')

        # 🔥 IMPORTANT: APPROVAL CHECK
        if admin['status'] != 'approved':
            flash("Your account is not approved yet!", "warning")
            return redirect('/admin-login')

        # Password check
        if not bcrypt.check_password_hash(admin['password'], password):
            flash("Incorrect password!", "danger")
            return redirect('/admin-login')

        # Session
        session.clear()
        session['admin_logged_in'] = True
        session['admin_id'] = admin['admin_id']
        session['admin_name'] = admin['name']

        flash("Login successful!", "success")
        return redirect('/admin-dashboard')

    return render_template("admin/admin_login.html")

# =================================================================
# ROUTE 5: ADMIN DASHBOARD (PROTECTED ROUTE)
# =================================================================
@app.route('/admin-dashboard')
def admin_dashboard():

    if 'admin_id' not in session:
        flash("Please login to access dashboard!", "danger")
        return redirect('/admin-login')

    conn = get_db_connection()
    cursor = conn.cursor()

    # ✅ SQLite uses ?
    cursor.execute("""
        SELECT COUNT(*) FROM products
        WHERE admin_id = ?
    """, (session['admin_id'],))

    total_products = cursor.fetchone()[0]

    cursor.close()
    conn.close()

    return render_template(
        "admin/dashboard.html",
        admin_name=session['admin_name'],
        total_products=total_products
    )


# =================================================================
# ROUTE 6: ADMIN LOGOUT
# =================================================================
@app.route('/admin-logout')
def admin_logout():
    session.clear()   # ✅ FULL RESET
    return redirect('/admin-login')


# ------------------- IMAGE UPLOAD PATH -------------------
UPLOAD_FOLDER = 'static/uploads/product_images'
app.config['UPLOAD_FOLDER'] = UPLOAD_FOLDER

# =================================================================
# ROUTE 7: SHOW ADD PRODUCT PAGE (Protected Route)
# =================================================================
@app.route('/admin/add-item', methods=['GET'])
def add_item_page():

    if 'admin_id' not in session:
        flash("Please login first!", "danger")
        return redirect('/admin-login')

    flash("You can add a new product here!", "success")
    return render_template("admin/add_item.html")


# =================================================================
# ROUTE 8: ADD PRODUCT INTO DATABASE
# =================================================================
@app.route('/admin/add-item', methods=['GET', 'POST'])
def add_item():

    if 'admin_id' not in session:
        flash("Please login first!", "danger")
        return redirect('/admin-login')

    if request.method == 'GET':
        return render_template('admin/add_item.html')

    name = request.form['name']
    description = request.form['description']
    category = request.form['category']
    price = request.form['price']
    image_file = request.files['image']

    if image_file.filename == "":
        flash("Please upload a product image!", "danger")
        return redirect('/admin/add-item')

    filename = secure_filename(image_file.filename)

    image_path = os.path.join(app.config['UPLOAD_FOLDER'], filename)
    image_file.save(image_path)

    conn = get_db_connection()
    cursor = conn.cursor()

    admin_id = session['admin_id']

    # ✅ SQLite uses ?
    cursor.execute("""
        INSERT INTO products (admin_id, name, description, category, price, image)
        VALUES (?, ?, ?, ?, ?, ?)
    """, (admin_id, name, description, category, price, filename))

    conn.commit()
    cursor.close()
    conn.close()

    flash("Product added successfully!", "success")
    return redirect('/admin/add-item')


# =================================================================
# ROUTE 9: DISPLAY ALL PRODUCTS (Admin)
# =================================================================
@app.route('/admin/item-list')
def item_list():

    if 'admin_id' not in session:
        flash("Please login!", "danger")
        return redirect('/admin-login')

    search = request.args.get('search', '')
    category_filter = request.args.get('category', '')

    conn = get_db_connection()
    cursor = conn.cursor()

    # ✅ categories (SQLite)
    cursor.execute("""
        SELECT DISTINCT category 
        FROM products 
        WHERE admin_id = ?
    """, (session['admin_id'],))
    categories = cursor.fetchall()

    # ✅ base query
    query = "SELECT * FROM products WHERE admin_id = ?"
    params = [session['admin_id']]

    if search:
        query += " AND name LIKE ?"
        params.append("%" + search + "%")

    if category_filter:
        query += " AND category = ?"
        params.append(category_filter)

    query += " ORDER BY product_id DESC"

    cursor.execute(query, params)
    products = cursor.fetchall()

    cursor.close()
    conn.close()

    return render_template(
        "admin/item_list.html",
        products=products,
        categories=categories,
        selected_category=category_filter,
        search_value=search
    )

# =================================================================
# ROUTE 10: VIEW SINGLE PRODUCT DETAILS
# =================================================================
@app.route('/admin/view-item/<int:item_id>')
def view_item(item_id):

    if 'admin_id' not in session:
        flash("Please login first!", "danger")
        return redirect('/admin-login')

    conn = get_db_connection()
    cursor = conn.cursor()

    # ✅ SQLite uses ?
    cursor.execute("SELECT * FROM products WHERE product_id = ?", (item_id,))
    product = cursor.fetchone()

    cursor.close()
    conn.close()

    if not product:
        flash("Product not found!", "danger")
        return redirect('/admin/item-list')

    return render_template("admin/view_item.html", product=product)


# =================================================================
# ROUTE 11: SHOW UPDATE FORM WITH EXISTING DATA
# =================================================================
@app.route('/admin/update-item/<int:item_id>', methods=['GET'])
def update_item_page(item_id):

    if 'admin_id' not in session:
        flash("Please login!", "danger")
        return redirect('/admin-login')

    conn = get_db_connection()
    cursor = conn.cursor()

    # ✅ SQLite query
    cursor.execute("SELECT * FROM products WHERE product_id = ?", (item_id,))
    product = cursor.fetchone()

    cursor.close()
    conn.close()

    if not product:
        flash("Product not found!", "danger")
        return redirect('/admin/item-list')

    return render_template("admin/update_item.html", product=product)


# =================================================================
# ROUTE-12: UPDATE PRODUCT + OPTIONAL IMAGE REPLACE
# =================================================================
@app.route('/admin/update-item/<int:item_id>', methods=['POST'])
def update_item(item_id):

    if 'admin_id' not in session:
        flash("Please login!", "danger")
        return redirect('/admin-login')

    # 1️⃣ Form data
    name = request.form['name']
    description = request.form['description']
    category = request.form['category']
    price = request.form['price']

    new_image = request.files['image']

    conn = get_db_connection()
    cursor = conn.cursor()

    # 2️⃣ Fetch old product
    cursor.execute("SELECT * FROM products WHERE product_id = ?", (item_id,))
    product = cursor.fetchone()

    if not product:
        flash("Product not found!", "danger")
        return redirect('/admin/item-list')

    old_image_name = product['image']

    # 3️⃣ Handle image replace
    if new_image and new_image.filename != "":
        new_filename = secure_filename(new_image.filename)

        new_image_path = os.path.join(app.config['UPLOAD_FOLDER'], new_filename)
        new_image.save(new_image_path)

        old_image_path = os.path.join(app.config['UPLOAD_FOLDER'], old_image_name)
        if os.path.exists(old_image_path):
            os.remove(old_image_path)

        final_image_name = new_filename
    else:
        final_image_name = old_image_name

    # 4️⃣ Update query (SQLite)
    cursor.execute("""
        UPDATE products
        SET name=?, description=?, category=?, price=?, image=?
        WHERE product_id=?
    """, (name, description, category, price, final_image_name, item_id))

    conn.commit()
    cursor.close()
    conn.close()

    flash("Product updated successfully!", "success")
    return redirect('/admin/item-list')

# =================================================================
# ROUTE-13 DELETE PRODUCT
# =================================================================
@app.route('/admin/delete-item/<int:item_id>')
def delete_item(item_id):

    if 'admin_id' not in session:
        flash("Please login first!", "danger")
        return redirect('/admin-login')

    conn = get_db_connection()
    cursor = conn.cursor()

    # ✅ SQLite
    cursor.execute("SELECT image FROM products WHERE product_id = ?", (item_id,))
    product = cursor.fetchone()

    if not product:
        flash("Product not found!", "danger")
        return redirect('/admin/item-list')

    image_name = product['image']

    # delete child
    cursor.execute("DELETE FROM order_items WHERE product_id = ?", (item_id,))
    conn.commit()

    # delete image file
    image_path = os.path.join(app.config['UPLOAD_FOLDER'], image_name)
    if os.path.exists(image_path):
        os.remove(image_path)

    # delete product
    cursor.execute("DELETE FROM products WHERE product_id = ?", (item_id,))
    conn.commit()

    cursor.close()
    conn.close()

    flash("Product deleted successfully!", "success")
    return redirect('/admin/item-list')


# ---------------- ADMIN UPLOAD ----------------
ADMIN_UPLOAD_FOLDER = 'static/uploads/admin_profiles'
app.config['ADMIN_UPLOAD_FOLDER'] = ADMIN_UPLOAD_FOLDER


# =================================================================
# ROUTE 14: ADMIN PROFILE
# =================================================================
@app.route('/admin/profile', methods=['GET'])
def admin_profile():

    if 'admin_id' not in session:
        flash("Please login!", "danger")
        return redirect('/admin-login')

    conn = get_db_connection()
    cursor = conn.cursor()

    cursor.execute("SELECT * FROM admin WHERE admin_id = ?", (session['admin_id'],))
    admin = cursor.fetchone()

    cursor.close()
    conn.close()

    return render_template("admin/admin_profile.html", admin=admin)


# =================================================================
# UPDATE ADMIN PROFILE
# =================================================================
@app.route('/admin/profile', methods=['POST'])
def admin_profile_update():

    if 'admin_id' not in session:
        flash("Please login!", "danger")
        return redirect('/admin-login')

    admin_id = session['admin_id']

    name = request.form['name']
    email = request.form['email']
    new_password = request.form['password']
    new_image = request.files['profile_image']

    conn = get_db_connection()
    cursor = conn.cursor()

    # get old data
    cursor.execute("SELECT * FROM admin WHERE admin_id = ?", (admin_id,))
    admin = cursor.fetchone()

    # password
    if new_password:
        hashed_password = bcrypt.generate_password_hash(new_password).decode('utf-8')
    else:
        hashed_password = admin['password']

    # image
    if new_image and new_image.filename != "":
        filename = secure_filename(new_image.filename)

        upload_folder = os.path.join(app.root_path, 'static/uploads/admin')
        os.makedirs(upload_folder, exist_ok=True)

        filepath = os.path.join(upload_folder, filename)
        new_image.save(filepath)

        final_image = filename
    else:
        final_image = admin['profile_image']

    # update DB (SQLite)
    cursor.execute("""
        UPDATE admin
        SET name=?, email=?, password=?, profile_image=?
        WHERE admin_id=?
    """, (name, email, hashed_password, final_image, admin_id))

    conn.commit()
    cursor.close()
    conn.close()

    session['admin_name'] = name
    session['admin_email'] = email

    flash("Profile updated!", "success")
    return redirect('/admin/profile')


# ================= OTP =================
otp_store = {}


# FORGOT PASSWORD
@app.route('/admin/forgot', methods=['GET', 'POST'])
def forgot():
    if request.method == "POST":
        email = request.form['email']

        otp = random.randint(100000, 999999)
        otp_store[email] = otp

        session['otp_email'] = email

        msg = Message(
            subject="Your OTP Code",
            sender=app.config['MAIL_USERNAME'],
            recipients=[email]
        )
        msg.body = f"Your OTP is: {otp}"

        try:
            mail.send(msg)
            flash("OTP sent!", "success")
        except:
            flash("Failed to send OTP!", "danger")

        return redirect('/admin/verify')

    return render_template("admin/forgot.html")


# VERIFY OTP
@app.route('/admin/verify', methods=['GET', 'POST'])
def verify():

    # 🔒 check session first
    if 'otp_email' not in session:
        return redirect('/')

    if request.method == "POST":

        otp = request.form.get('otp')   # ✅ safe

        # 🔥 validation
        if not otp or not otp.isdigit():
            flash("Enter valid OTP", "danger")
            return redirect('/admin/verify')

        otp = int(otp)
        email = session.get('otp_email')

        # 🔥 check OTP exists
        stored_otp = otp_store.get(email)

        if stored_otp and stored_otp == otp:
            session['reset_email'] = email

            # 🔥 optional cleanup
            otp_store.pop(email, None)
            session.pop('otp_email', None)

            flash("OTP verified!", "success")
            return redirect('/admin/reset')

        flash("Invalid OTP", "danger")
        return redirect('/admin/verify')

    return render_template("admin/verify.html")


# RESET PASSWORD---------------------------------------------------------------
@app.route('/admin/reset', methods=['GET', 'POST'])
def reset():

    if "reset_email" not in session:
        return redirect('/')

    if request.method == "POST":
        password = request.form.get('password')
        confirm_password = request.form.get('confirm_password')

        if not password or not confirm_password:
            flash("All fields required", "danger")
            return redirect('/admin/reset')

        if password != confirm_password:
            flash("Passwords do not match", "danger")
            return redirect('/admin/reset')

        hashed_password = bcrypt.generate_password_hash(password).decode('utf-8')

        conn = get_db_connection()
        cursor = conn.cursor()

        cursor.execute(
            "UPDATE admin SET password=? WHERE email=?",
            (hashed_password, session['reset_email'])
        )

        conn.commit()
        cursor.close()
        conn.close()

        session.pop('reset_email', None)
        flash("Password reset successful!", "success")
        return redirect('/admin-login')

    return render_template("admin/reset.html")

# RESEND OTP
@app.route('/admin/resend-otp')
def resend_otp():

    email = session.get('otp_email')

    if not email:
        flash("Session expired!", "danger")
        return redirect('/admin/forgot')

    otp = random.randint(100000, 999999)
    otp_store[email] = otp

    msg = Message(
        subject="Your New OTP Code",
        sender=app.config['MAIL_USERNAME'],
        recipients=[email]
    )
    msg.body = f"Your new OTP is: {otp}"

    try:
        mail.send(msg)
        flash("OTP resent!", "success")
    except:
        flash("Failed!", "danger")

    return redirect('/admin/verify')


# CONTACT
@app.route('/admin/contact', methods=['GET', 'POST'])
def contact():

    if request.method == "POST":
        name = request.form.get('name')
        email = request.form.get('email')
        message = request.form.get('message')

        if not name or not email or not message:
            flash("All fields required!", "danger")
            return redirect('/admin/contact')

        msg = Message(
            subject="New Contact Message",
            sender=app.config['MAIL_USERNAME'],
            recipients=[app.config['MAIL_USERNAME']]
        )

        msg.body = f"Name: {name}\nEmail: {email}\n\nMessage:\n{message}"

        try:
            mail.send(msg)
            flash("Message sent!", "success")
        except:
            flash("Failed!", "danger")

        return redirect('/admin/contact')

    return render_template("admin/contact.html")

#------------------------admin about---------------------------
@app.route('/admin/about')
def Home():
    return render_template("admin/about.html")


# ================================================================
# ADMIN: VIEW ONLY THIS ADMIN'S ORDERS
# ================================================================
@app.route('/admin/orders')
def admin_orders():

    if 'admin_id' not in session:
        flash("Please login as admin!", "danger")
        return redirect('/admin-login')

    conn = get_db_connection()
    cursor = conn.cursor()

    # ✅ SQLite query
    cursor.execute("""
        SELECT DISTINCT 
            o.order_id, o.user_id, o.amount,
            o.payment_status, o.order_status, o.created_at,
            u.name AS username
        FROM orders o
        LEFT JOIN users u ON o.user_id = u.user_id
        INNER JOIN order_items oi ON o.order_id = oi.order_id
        INNER JOIN products p ON oi.product_id = p.product_id
        WHERE p.admin_id = ?
        ORDER BY o.created_at DESC
    """, (session['admin_id'],))

    orders = cursor.fetchall()

    cursor.close()
    conn.close()

    return render_template("admin/order_list.html", orders=orders)


# ================================================================
# ADMIN: VIEW ONLY THIS ADMIN'S ORDER DETAILS
# ================================================================
@app.route('/admin/order/<int:order_id>')
def admin_order_details(order_id):

    if 'admin_id' not in session:
        flash("Please login!", "danger")
        return redirect('/admin-login')

    conn = get_db_connection()
    cursor = conn.cursor()

    cursor.execute("""
        SELECT DISTINCT o.*
        FROM orders o
        INNER JOIN order_items oi ON o.order_id = oi.order_id
        INNER JOIN products p ON oi.product_id = p.product_id
        WHERE o.order_id = ? AND p.admin_id = ?
    """, (order_id, session['admin_id']))

    order = cursor.fetchone()

    if not order:
        cursor.close()
        conn.close()
        flash("Order not found or no permission!", "danger")
        return redirect('/admin/orders')

    cursor.execute("""
        SELECT oi.*, p.name, p.image
        FROM order_items oi
        INNER JOIN products p ON oi.product_id = p.product_id
        WHERE oi.order_id = ? AND p.admin_id = ?
    """, (order_id, session['admin_id']))

    items = cursor.fetchall()

    cursor.close()
    conn.close()

    return render_template("admin/order_details.html", order=order, items=items)


# ================================================================
# ADMIN: UPDATE ORDER STATUS
# ================================================================
@app.route("/admin/update-order-status/<int:order_id>", methods=['POST'])
def update_order_status(order_id):

    if 'admin_id' not in session:
        flash("Please login!", "danger")
        return redirect('/admin-login')

    new_status = request.form.get('status')

    conn = get_db_connection()
    cursor = conn.cursor()

    # ✅ SQLite update
    cursor.execute(
        "UPDATE orders SET order_status=? WHERE order_id=?",
        (new_status, order_id)
    )

    conn.commit()
    cursor.close()
    conn.close()

    flash("Order status updated successfully!", "success")
    return redirect(f"/admin/order/{order_id}")

# =================================================================
# USER ROUTE 1: USER SIGNUP (SEND OTP)
# =================================================================
@app.route('/user-signup', methods=['GET', 'POST'])
def user_signup():

    if request.method == 'GET':
        return render_template('user/user_signup.html')

    name = request.form['name']
    email = request.form['email']

    conn = get_db_connection()
    cursor = conn.cursor()

    # ✅ SQLite query
    cursor.execute("SELECT user_id FROM users WHERE email = ?", (email,))
    existing_user = cursor.fetchone()

    cursor.close()
    conn.close()

    if existing_user:
        flash("This email is already registered. Please login instead.", "danger")
        return redirect('/user-signup')

    session['user_signup_name'] = name
    session['user_signup_email'] = email

    otp = random.randint(100000, 999999)
    session['user_otp'] = otp

    message = Message(
        subject="SmartCart Registration OTP",
        sender=config.MAIL_USERNAME,
        recipients=[email]
    )
    message.body = f"Your OTP for SmartCart Registration is: {otp}"
    mail.send(message)

    flash("OTP sent to your email!", "success")
    return redirect('/user-verify-otp')


# =================================================================
# USER ROUTE 2: VERIFY OTP PAGE (GET)
# =================================================================
@app.route('/user-verify-otp', methods=['GET'])
def user_verify_otp_get():
    return render_template('user/user_verify_otp.html')


# =================================================================
# USER ROUTE 3: VERIFY OTP + SAVE USER (POST)
# =================================================================
@app.route('/user-verify-otp', methods=['POST'])
def user_verify_otp_post():

    user_otp = request.form['otp']
    password = request.form['password']
    confirm_password = request.form['confirm_password']

    if password != confirm_password:
        flash("Passwords do not match!", "danger")
        return redirect('/user-verify-otp')

    if str(session.get('user_otp')) != str(user_otp):
        flash("Invalid OTP. Try again!", "danger")
        return redirect('/user-verify-otp')

    hashed_password = bcrypt.generate_password_hash(confirm_password).decode('utf-8')

    conn = get_db_connection()
    cursor = conn.cursor()

    # ✅ SQLite insert
    cursor.execute(
        "INSERT INTO users (name, email, password) VALUES (?, ?, ?)",
        (session['user_signup_name'], session['user_signup_email'], hashed_password)
    )

    conn.commit()
    cursor.close()
    conn.close()

    session.pop('user_otp', None)
    session.pop('user_signup_name', None)
    session.pop('user_signup_email', None)

    flash("Registration Successful! Please login.", "success")
    return redirect('/user-login')

# =================================================================
# USER ROUTE 4: USER LOGIN
# =================================================================
@app.route('/user-login', methods=['GET', 'POST'])
def user_login():

    if request.method == 'GET':
        return render_template('user/user_login.html')

    email = request.form['email']
    password = request.form['password']

    conn = get_db_connection()
    cursor = conn.cursor()

    # ✅ SQLite query
    cursor.execute("SELECT * FROM users WHERE email = ?", (email,))
    user = cursor.fetchone()

    cursor.close()
    conn.close()

    if user is None:
        flash("Email not found!", "danger")
        return redirect('/user-login')

    if not bcrypt.check_password_hash(user['password'], password):
        flash("Incorrect password!", "danger")
        return redirect('/user-login')

    session['user_id'] = user['user_id']
    session['user_name'] = user['name']
    session['user_email'] = user['email']

    flash("Login Successful!", "success")
    return redirect('/user-dashboard')


# =================================================================
# USER ROUTE 5: USER DASHBOARD
# =================================================================
@app.route('/user-dashboard')
def user_dashboard():

    if 'user_id' not in session:
        flash("Please login!", "danger")
        return redirect('/user-login')

    search_query = request.args.get('search')

    conn = get_db_connection()
    cursor = conn.cursor()

    if search_query:
        cursor.execute("""
            SELECT * FROM products 
            WHERE name LIKE ? OR category LIKE ?
        """, ("%" + search_query + "%", "%" + search_query + "%"))
    else:
        cursor.execute("SELECT * FROM products")

    products = cursor.fetchall()

    cursor.close()
    conn.close()

    return render_template(
        'user/user_dashboard.html',
        user_name=session.get('user_name'),
        products=products
    )


# =================================================================
# ADD ITEM TO CART
# =================================================================
@app.route('/user/add-to-cart/<int:product_id>')
def add_to_cart(product_id):

    if 'user_id' not in session:
        flash("Please login first!", "danger")
        return redirect('/user-login')

    if 'cart' not in session:
        session['cart'] = {}

    cart = session['cart']

    conn = get_db_connection()
    cursor = conn.cursor()

    # ✅ SQLite
    cursor.execute("SELECT * FROM products WHERE product_id = ?", (product_id,))
    product = cursor.fetchone()

    cursor.close()
    conn.close()

    if not product:
        flash("Product not found.", "danger")
        return redirect(request.referrer)

    pid = str(product_id)

    if pid in cart:
        cart[pid]['quantity'] += 1
    else:
        cart[pid] = {
            'name': product['name'],
            'price': float(product['price']),
            'image': product['image'],
            'quantity': 1
        }

    session['cart'] = cart

    flash("Item added!", "success")
    return redirect(request.referrer)


# =================================================================
# USER ROUTE 6: USER LOGOUT
# =================================================================
@app.route('/user-logout')
def user_logout():

    session.pop('user_id', None)
    session.pop('user_name', None)
    session.pop('user_email', None)

    flash("Logged out!", "success")
    return redirect('/user-login')

# =================================================================
# USER ROUTE 7: USER PROFILE (GET + POST)
# =================================================================
@app.route('/user/profile', methods=['GET', 'POST'])
def user_profile():

    if 'user_id' not in session:
        flash("Please login!", "danger")
        return redirect('/user-login')

    user_id = session['user_id']

    conn = get_db_connection()
    cursor = conn.cursor()

    # ================= GET =================
    if request.method == 'GET':
        cursor.execute("SELECT * FROM users WHERE user_id = ?", (user_id,))
        user_data = cursor.fetchone()

        cursor.close()
        conn.close()

        return render_template('user/user_profile.html', user=user_data)

    # ================= POST =================
    name = request.form['name']
    email = request.form['email']
    new_password = request.form.get('new_password')
    profile_image = request.files.get('profile_image')

    cursor.execute("SELECT * FROM users WHERE user_id = ?", (user_id,))
    user_data = cursor.fetchone()

    image_filename = user_data['profile_image'] if user_data['profile_image'] else None
    hashed_password = user_data['password']

    # ✅ IMAGE
    if profile_image and profile_image.filename != '':
        filename = secure_filename(profile_image.filename)

        os.makedirs(app.config['USER_UPLOAD_FOLDER'], exist_ok=True)
        path = os.path.join(app.config['USER_UPLOAD_FOLDER'], filename)
        profile_image.save(path)

        if image_filename:
            old = os.path.join(app.config['USER_UPLOAD_FOLDER'], image_filename)
            if os.path.exists(old):
                os.remove(old)

        image_filename = filename

    # ✅ PASSWORD
    if new_password and new_password.strip() != "":
        hashed_password = bcrypt.generate_password_hash(new_password).decode('utf-8')

    # ✅ EMAIL CHECK
    if email != user_data['email']:
        cursor.execute(
            "SELECT * FROM users WHERE email = ? AND user_id != ?",
            (email, user_id)
        )
        if cursor.fetchone():
            flash("Email already used!", "danger")
            cursor.close()
            conn.close()
            return redirect('/user/profile')

    # ✅ UPDATE
    cursor.execute("""
        UPDATE users 
        SET name=?, email=?, password=?, profile_image=? 
        WHERE user_id=?
    """, (name, email, hashed_password, image_filename, user_id))

    conn.commit()
    cursor.close()
    conn.close()

    session['user_name'] = name
    session['user_email'] = email

    flash("Profile updated!", "success")
    return redirect('/user/profile')


# =================================================================
# USER ROUTE 8: FORGOT PASSWORD (SEND OTP)
# =================================================================
@app.route('/user-forgot-password', methods=['GET', 'POST'])
def user_forgot_password():

    if request.method == 'GET':
        return render_template('user/forgot_password.html')

    email = request.form['email']

    conn = get_db_connection()
    cursor = conn.cursor()

    # ✅ SQLite query
    cursor.execute("SELECT user_id FROM users WHERE email = ?", (email,))
    user = cursor.fetchone()

    cursor.close()
    conn.close()

    if not user:
        flash("No account found!", "danger")
        return redirect('/user-forgot-password')

    otp = random.randint(100000, 999999)
    session['reset_otp'] = otp
    session['reset_email'] = email

    message = Message(
        subject="SmartCart Password Reset OTP",
        sender=config.MAIL_USERNAME,
        recipients=[email]
    )
    message.body = f"Your OTP is: {otp}"

    mail.send(message)

    flash("OTP sent!", "success")
    return redirect('/user-reset-password')

# =================================================================
# USER ROUTE 9: RESET PASSWORD
# =================================================================
@app.route('/user-reset-password', methods=['GET', 'POST'])
def user_reset_password():

    if request.method == 'GET':
        return render_template('user/reset_password_otp.html')

    user_otp = request.form['otp']
    new_password = request.form['new_password']
    confirm_password = request.form['confirm_password']

    if new_password != confirm_password:
        flash("Passwords do not match!", "danger")
        return redirect('/user-reset-password')

    if str(session.get('reset_otp')) != str(user_otp):
        flash("Invalid OTP!", "danger")
        return redirect('/user-reset-password')

    hashed_password = bcrypt.generate_password_hash(new_password).decode('utf-8')

    conn = get_db_connection()
    cursor = conn.cursor()

    # ✅ SQLite update
    cursor.execute(
        "UPDATE users SET password=? WHERE email=?",
        (hashed_password, session['reset_email'])
    )

    conn.commit()
    cursor.close()
    conn.close()

    session.pop('reset_otp', None)
    session.pop('reset_email', None)

    flash("Password reset successful!", "success")
    return redirect('/user-login')


# =================================================================
# USER ROUTE: BROWSE ALL PRODUCTS
# =================================================================
@app.route('/user/products')
def user_products():

    if 'user_id' not in session:
        flash("Please login!", "danger")
        return redirect('/user-login')

    search = request.args.get('search', '')
    category_filter = request.args.get('category', '')

    conn = get_db_connection()
    cursor = conn.cursor()

    # categories
    cursor.execute("SELECT DISTINCT category FROM products")
    categories = cursor.fetchall()

    # query
    query = "SELECT * FROM products WHERE 1=1"
    params = []

    if search:
        query += " AND name LIKE ?"
        params.append("%" + search + "%")

    if category_filter:
        query += " AND category = ?"
        params.append(category_filter)

    cursor.execute(query, params)
    products = cursor.fetchall()

    cursor.close()
    conn.close()

    return render_template(
        "user/products.html",
        products=products,
        categories=categories
    )


# =================================================================
# USER ROUTE: VIEW SINGLE PRODUCT
# =================================================================
@app.route('/user/product/<int:product_id>')
def user_view_product(product_id):

    if 'user_id' not in session:
        flash("Please login!", "danger")
        return redirect('/user-login')

    conn = get_db_connection()
    cursor = conn.cursor()

    cursor.execute("SELECT * FROM products WHERE product_id = ?", (product_id,))
    product = cursor.fetchone()

    cursor.close()
    conn.close()

    if not product:
        flash("Product not found!", "danger")
        return redirect('/user/products')

    product = dict(product)   # 🔥 ADD THIS

    return render_template('user/view_product.html', product=product)

#------------------about page-------------------------
@app.route('/user/about')
def user_about():
    return render_template("user/user_about.html")


#----------------------contact page-------------------
@app.route('/user/contact', methods=['GET', 'POST'])
def user_contact():

    if request.method == "POST":
        name = request.form.get('name')
        email = request.form.get('email')
        message = request.form.get('message')

        if not name or not email or not message:
            flash("All fields are required!", "danger")
            return redirect('/user/contact')

        msg = Message(
            subject="New Contact Message",
            sender=app.config['MAIL_USERNAME'],
            recipients=[app.config['MAIL_USERNAME']]
        )

        msg.body = f"Name: {name}\nEmail: {email}\n\nMessage:\n{message}"

        try:
            mail.send(msg)
            flash("Message sent successfully!", "success")
        except Exception as e:
            print(e)
            flash("Email sending failed!", "danger")

        return redirect('/user/contact')

    return render_template("user/user_contact.html")


# =================================================================
# VIEW CART PAGE
# =================================================================
@app.route('/user/cart')
def view_cart():

    if 'user_id' not in session:
        flash("Please login first!", "danger")
        return redirect('/user-login')

    cart = session.get('cart', {})

    grand_total = sum(item['price'] * item['quantity'] for item in cart.values())

    return render_template("user/cart.html", cart=cart, grand_total=grand_total)


# =================================================================
# INCREASE QUANTITY
# =================================================================
@app.route('/user/cart/increase/<pid>')
def increase_quantity(pid):

    cart = session.get('cart', {})

    if pid in cart:
        cart[pid]['quantity'] += 1

    session['cart'] = cart
    return redirect('/user/cart')


# =================================================================
# DECREASE QUANTITY
# =================================================================
@app.route('/user/cart/decrease/<pid>')
def decrease_quantity(pid):

    cart = session.get('cart', {})

    if pid in cart:
        cart[pid]['quantity'] -= 1

        if cart[pid]['quantity'] <= 0:
            cart.pop(pid)

    session['cart'] = cart
    return redirect('/user/cart')

# =================================================================
# REMOVE ITEM
# =================================================================
@app.route('/user/cart/remove/<pid>')
def remove_from_cart(pid):

    cart = session.get('cart', {})

    if pid in cart:
        cart.pop(pid)

    session['cart'] = cart

    flash("Item removed!", "success")
    return redirect('/user/cart')


# ---------------- CART COUNT ----------------
@app.context_processor
def inject_cart_count():
    cart = session.get('cart', {})
    count = sum(item['quantity'] for item in cart.values())
    return dict(cart_count=count)


# =================================================================
# ROUTE: CREATE RAZORPAY ORDER
# =================================================================
@app.route('/user/pay')
def user_pay():

    if 'user_id' not in session:
        flash("Please login!", "danger")
        return redirect('/user-login')

    if 'shipping_address_id' not in session:
        flash("Select address first!", "warning")
        return redirect('/user/shipping-address')

    selected_items = session.get('selected_items')
    selected_total = session.get('selected_total', 0)
    cart = session.get('cart', {})

    if selected_items:
        total_amount = float(selected_total)
    elif cart:
        total_amount = sum(float(i['price']) * int(i['quantity']) for i in cart.values())
    else:
        flash("Cart empty!", "danger")
        return redirect('/user/products')

    conn = get_db_connection()
    cursor = conn.cursor()

    # ✅ SQLite
    cursor.execute(
        "SELECT * FROM addresses WHERE address_id = ? AND user_id = ?",
        (session['shipping_address_id'], session['user_id'])
    )
    shipping_address = cursor.fetchone()

    cursor.close()
    conn.close()

    if not shipping_address:
        flash("Address not found!", "danger")
        return redirect('/user/shipping-address')

    razorpay_amount = int(total_amount * 100)

    razorpay_order = razorpay_client.order.create({
        "amount": razorpay_amount,
        "currency": "INR",
        "payment_capture": "1"
    })

    session['razorpay_order_id'] = razorpay_order['id']
    session['amount'] = total_amount

    return render_template(
        "user/payment.html",
        amount=total_amount,
        key_id=config.RAZORPAY_KEY_ID,
        order_id=razorpay_order['id'],
        shipping_address=shipping_address
    )


# =================================================================
# PAYMENT SUCCESS
# =================================================================
@app.route('/payment-success')
def payment_success():

    if 'user_id' not in session:
        return redirect('/user-login')

    payment_id = request.args.get('payment_id')
    razorpay_order_id = request.args.get('order_id')

    if not payment_id:
        flash("Payment failed!", "danger")
        return redirect('/user/cart')

    conn = get_db_connection()
    cursor = conn.cursor()

    addr = session.get('address_data')

    if not addr:
        address_id = session.get('shipping_address_id')

        if address_id:
            cursor.execute(
                "SELECT * FROM addresses WHERE address_id = ?",
                (address_id,)
            )
            addr = cursor.fetchone()

    if not addr:
        flash("Address not found!", "danger")
        return redirect('/user/shipping-address')

    amount = session.get('amount', 0)

    cursor.execute("""
        INSERT INTO orders (
            user_id, razorpay_order_id, razorpay_payment_id,
            amount, payment_status,
            full_name, phone,
            address_line1, address_line2,
            city, state, pincode
        )
        VALUES (?,?,?,?,?,?,?,?,?,?,?,?)
    """, (
        session['user_id'],
        razorpay_order_id,
        payment_id,
        amount,
        "Paid",
        addr['full_name'],
        addr['phone'],
        addr['address_line1'],
        addr['address_line2'],
        addr['city'],
        addr['state'],
        addr['pincode']
    ))

    conn.commit()

    order_id = cursor.lastrowid

    cursor.close()
    conn.close()

    session.pop('address_data', None)
    session.pop('shipping_address_id', None)

    return redirect(f"/user/order-success/{order_id}")

#----------------------------------------------------------------
# ROUTE: SHIPPING ADDRESS
#---------------------------------------------------------------
@app.route('/user/shipping-address', methods=['GET', 'POST'])
def shipping_address():

    if 'user_id' not in session:
        flash("Please login first!", "danger")
        return redirect('/user-login')

    user_id = session['user_id']

    conn = get_db_connection()
    cursor = conn.cursor()

    if request.method == 'POST':

        # ✅ SELECT EXISTING ADDRESS
        selected_address_id = request.form.get('selected_address_id')

        if selected_address_id:
            session['shipping_address_id'] = selected_address_id

            cursor.execute(
                "SELECT * FROM addresses WHERE address_id = ? AND user_id = ?",
                (selected_address_id, user_id)
            )
            addr = cursor.fetchone()

            if not addr:
                flash("Invalid address!", "danger")
                return redirect('/user/shipping-address')

            session['address_data'] = dict(addr)

            cursor.close()
            conn.close()

            return redirect('/user/pay')

        # ✅ ADD NEW ADDRESS
        full_name = request.form.get('full_name')
        phone = request.form.get('phone')
        address_line1 = request.form.get('address_line1')
        address_line2 = request.form.get('address_line2', '')
        city = request.form.get('city')
        state = request.form.get('state')
        pincode = request.form.get('pincode')

        if not full_name or not phone or not address_line1:
            flash("Fill required fields!", "warning")
            return redirect('/user/shipping-address')

        cursor.execute("""
            INSERT INTO addresses
            (user_id, full_name, phone, address_line1, address_line2, city, state, pincode)
            VALUES (?,?,?,?,?,?,?,?)
        """, (user_id, full_name, phone, address_line1, address_line2, city, state, pincode))

        conn.commit()

        session['address_data'] = {
            'full_name': full_name,
            'phone': phone,
            'address_line1': address_line1,
            'address_line2': address_line2,
            'city': city,
            'state': state,
            'pincode': pincode
        }

        cursor.close()
        conn.close()

        return redirect('/user/pay')

    # ✅ GET ALL ADDRESSES
    cursor.execute(
        "SELECT * FROM addresses WHERE user_id = ? ORDER BY address_id DESC",
        (user_id,)
    )
    addresses = cursor.fetchall()

    cursor.close()
    conn.close()

    return render_template('user/shipping_address.html', addresses=addresses)


#----------------------calculate-selected item---------------------
@app.route('/user/calculate-selected', methods=['POST'])
def calculate_selected():

    selected_ids = request.form.getlist('selected_items')

    cart = session.get('cart', {})
    total = 0

    for pid in selected_ids:
        if pid in cart:
            item = cart[pid]
            total += item['price'] * item['quantity']

    return render_template(
        "user/cart.html",
        cart=cart,
        grand_total=total,
        selected_ids=selected_ids
    )


# =================================================================
# BUY SELECTED ITEMS
# =================================================================
@app.route('/user/buy-selected', methods=['POST'])
def buy_selected():

    selected_ids = request.form.getlist('selected_items')

    if not selected_ids:
        flash("Select at least one item!", "danger")
        return redirect('/user/cart')

    cart = session.get('cart', {})
    selected_items = []
    total = 0

    for pid in selected_ids:
        if pid in cart:
            item = cart[pid]
            selected_items.append(item)
            total += item['price'] * item['quantity']

    session['selected_items'] = selected_items
    session['selected_total'] = total

    return redirect('/user/pay')

# ------------------------------
# Route: Verify Payment and Store Order
# ------------------------------
@app.route('/verify-payment', methods=['POST'])
def verify_payment():

    if 'user_id' not in session:
        return redirect('/user-login')

    razorpay_payment_id = request.form.get('razorpay_payment_id')
    razorpay_order_id = request.form.get('razorpay_order_id')
    razorpay_signature = request.form.get('razorpay_signature')

    payload = {
        'razorpay_order_id': razorpay_order_id,
        'razorpay_payment_id': razorpay_payment_id,
        'razorpay_signature': razorpay_signature
    }

    try:
        razorpay_client.utility.verify_payment_signature(payload)
    except:
        return redirect('/user/cart')

    user_id = session['user_id']
    cart = session.get('cart', {})
    addr = session.get('address_data')

    if not cart or not addr:
        return redirect('/user/cart')

    total_amount = sum(item['price'] * item['quantity'] for item in cart.values())

    conn = get_db_connection()
    cursor = conn.cursor()

    # ✅ SQLite INSERT ORDER
    cursor.execute("""
        INSERT INTO orders (
            user_id, razorpay_order_id, razorpay_payment_id,
            amount, payment_status,
            full_name, phone,
            address_line1, address_line2,
            city, state, pincode
        )
        VALUES (?,?,?,?,?,?,?,?,?,?,?,?)
    """, (
        user_id,
        razorpay_order_id,
        razorpay_payment_id,
        total_amount,
        'paid',
        addr.get('full_name'),
        addr.get('phone'),
        addr.get('address_line1'),
        addr.get('address_line2'),
        addr.get('city'),
        addr.get('state'),
        addr.get('pincode')
    ))

    order_db_id = cursor.lastrowid

    # ✅ SQLite INSERT ITEMS
    for pid, item in cart.items():
        cursor.execute("""
            INSERT INTO order_items (order_id, product_id, product_name, quantity, price)
            VALUES (?,?,?,?,?)
        """, (order_db_id, int(pid), item['name'], item['quantity'], item['price']))

    conn.commit()
    cursor.close()
    conn.close()

    session.pop('cart', None)
    session.pop('address_data', None)
    session.pop('shipping_address_id', None)

    return redirect(f"/user/order-success/{order_db_id}")

# ----------------- ORDER SUCCESS -----------------
@app.route('/user/order-success/<int:order_db_id>')
def order_success(order_db_id):

    if 'user_id' not in session:
        flash("Please login!", "danger")
        return redirect('/user-login')

    conn = get_db_connection()
    cursor = conn.cursor()

    # ✅ SQLite query
    cursor.execute(
        "SELECT * FROM orders WHERE order_id = ? AND user_id = ?",
        (order_db_id, session['user_id'])
    )
    order = cursor.fetchone()

    if not order:
        cursor.close()
        conn.close()
        flash("Order not found.", "danger")
        return redirect('/user/products')

    # ✅ Get items
    cursor.execute(
        "SELECT * FROM order_items WHERE order_id = ?",
        (order_db_id,)
    )
    items = cursor.fetchall()

    cursor.close()
    conn.close()

    # ✅ Convert to dict (important for .get())
    order = dict(order)

    # ✅ Replace None values
    for key in [
        'full_name', 'phone',
        'address_line1', 'address_line2',
        'city', 'state', 'pincode'
    ]:
        if order.get(key) is None:
            order[key] = ""

    return render_template(
        "user/order_success.html",
        order=order,
        items=items
    )

#------------- MY ORDERS ------------------
@app.route('/user/my-orders')
def my_orders():

    if 'user_id' not in session:
        flash("Please login!", "danger")
        return redirect('/user-login')

    conn = get_db_connection()
    cursor = conn.cursor()

    # ✅ SQLite
    cursor.execute(
        "SELECT * FROM orders WHERE user_id = ? ORDER BY created_at DESC",
        (session['user_id'],)
    )
    orders = cursor.fetchall()

    cursor.close()
    conn.close()

    return render_template("user/my_orders.html", orders=orders)


# ----------------------------
# DOWNLOAD INVOICE PDF
# ----------------------------
@app.route("/user/download-invoice/<int:order_id>")
def download_invoice(order_id):

    if 'user_id' not in session:
        return redirect('/user-login')

    conn = get_db_connection()
    cursor = conn.cursor()

    # ✅ SQLite
    cursor.execute("""
        SELECT *
        FROM orders
        WHERE order_id = ? AND user_id = ?
    """, (order_id, session['user_id']))
    order = cursor.fetchone()

    cursor.execute("""
        SELECT product_name, quantity, price
        FROM order_items
        WHERE order_id = ?
    """, (order_id,))
    items = cursor.fetchall()

    cursor.close()
    conn.close()

    if not order:
        return "Order not found"

    html = render_template("user/invoice.html", order=order, items=items)

    pdf = BytesIO()
    pisa.CreatePDF(html, dest=pdf)

    response = make_response(pdf.getvalue())
    response.headers['Content-Type'] = 'application/pdf'
    response.headers['Content-Disposition'] = f'attachment; filename=invoice_{order_id}.pdf'

    return response


#---------------- USER BUY NOW ----------------
@app.route('/user/buy-now/<int:product_id>')
def buy_now(product_id):

    if 'user_id' not in session:
        return redirect('/user-login')

    conn = get_db_connection()
    cursor = conn.cursor()

    # ✅ SQLite
    cursor.execute("SELECT * FROM products WHERE product_id = ?", (product_id,))
    product = cursor.fetchone()

    cursor.close()
    conn.close()

    if not product:
        return "Product not found"

    # ✅ FIX: use correct column name
    session['cart'] = {
        str(product_id): {
            'name': product['name'],   # 🔥 FIXED (was product_name)
            'price': float(product['price']),
            'quantity': 1
        }
    }

    return redirect('/user/shipping-address')

# ============================================================
# SUPER ADMIN REGISTER
# ============================================================
@app.route('/superadmin-register', methods=['GET', 'POST'])
def superadmin_register():

    if request.method == 'POST':
        name = request.form['name']
        email = request.form['email']
        password = request.form['password']

        conn = get_db_connection()
        cursor = conn.cursor()

        # ✅ SQLite
        cursor.execute("SELECT * FROM superadmins WHERE email = ?", (email,))
        existing_superadmin = cursor.fetchone()

        if existing_superadmin:
            flash("Super Admin already exists!", "danger")
            cursor.close()
            conn.close()
            return redirect('/superadmin-register')

        # ✅ Use same bcrypt method (recommended)
        hashed_password = bcrypt.generate_password_hash(password).decode('utf-8')

        cursor.execute(
            "INSERT INTO superadmins (name, email, password) VALUES (?, ?, ?)",
            (name, email, hashed_password)
        )

        conn.commit()
        cursor.close()
        conn.close()

        flash("Registered successfully!", "success")
        return redirect('/superadmin-login')

    return render_template('superadmin/sa_register.html', hide_superadmin_nav=True)


# ============================================================
# SUPER ADMIN LOGIN
# ============================================================
@app.route('/superadmin-login', methods=['GET', 'POST'])
def superadmin_login():

    if request.method == 'POST':
        email = request.form['email']
        password = request.form['password']

        conn = get_db_connection()
        cursor = conn.cursor()

        # ✅ SQLite
        cursor.execute("SELECT * FROM superadmins WHERE email = ?", (email,))
        superadmin = cursor.fetchone()

        cursor.close()
        conn.close()

        if superadmin and bcrypt.check_password_hash(superadmin['password'], password):
            session['superadmin_id'] = superadmin['superadmin_id']
            session['superadmin_name'] = superadmin['name']

            flash("Login successful!", "success")
            return redirect('/superadmin/dashboard')

        else:
            flash("Invalid credentials!", "danger")
            return redirect('/superadmin-login')

    return render_template('superadmin/sa_login.html', hide_superadmin_nav=True)

# ============================================================
# SUPER ADMIN LOGIN CHECK DECORATOR
# ============================================================
def superadmin_required():
    if 'superadmin_id' not in session:
        flash("Please login as Super Admin!", "danger")
        return False
    return True


# ============================================================
# SUPER ADMIN DASHBOARD
# ============================================================
@app.route('/superadmin/dashboard')
def superadmin_dashboard():

    if not superadmin_required():
        return redirect('/superadmin-login')

    conn = get_db_connection()
    cursor = conn.cursor()

    # ✅ SQLite
    cursor.execute("SELECT COUNT(*) FROM admin")
    total_admins = cursor.fetchone()[0]

    cursor.execute("SELECT COUNT(*) FROM products")
    total_products = cursor.fetchone()[0]

    cursor.execute("SELECT COUNT(*) FROM orders")
    total_orders = cursor.fetchone()[0]

    cursor.execute("SELECT IFNULL(SUM(amount), 0) FROM orders")
    total_revenue = cursor.fetchone()[0]

    cursor.close()
    conn.close()

    return render_template(
        'superadmin/sa_dashboard.html',
        total_admins=total_admins,
        total_products=total_products,
        total_orders=total_orders,
        total_revenue=total_revenue
    )


# ============================================================
# VIEW ALL ADMINS
# ============================================================
@app.route('/superadmin/admins')
def superadmin_admins():

    if not superadmin_required():
        return redirect('/superadmin-login')

    conn = get_db_connection()
    cursor = conn.cursor()

    cursor.execute("SELECT * FROM admin ORDER BY admin_id DESC")
    admins = cursor.fetchall()

    cursor.close()
    conn.close()

    return render_template('superadmin/admins.html', admins=admins)


# ============================================================
# APPROVE ADMIN
# ============================================================
@app.route('/superadmin/approve-admin/<int:admin_id>')
def approve_admin(admin_id):

    if 'superadmin_id' not in session:
        flash("Please login!", "danger")
        return redirect('/superadmin-login')

    conn = get_db_connection()
    cursor = conn.cursor()

    # ✅ SQLite
    cursor.execute("SELECT * FROM admin WHERE admin_id = ?", (admin_id,))
    admin = cursor.fetchone()

    if not admin:
        cursor.close()
        conn.close()
        flash("Admin not found!", "danger")
        return redirect('/superadmin/admins')

    cursor.execute(
        "UPDATE admin SET status = 'approved' WHERE admin_id = ?",
        (admin_id,)
    )

    conn.commit()
    cursor.close()
    conn.close()

    # convert row → dict for email
    admin = dict(admin)

    message = Message(
        subject="Admin Approved",
        sender=app.config['MAIL_USERNAME'],
        recipients=[admin['email']]
    )
    message.body = "Your admin account is approved."

    try:
        mail.send(message)
    except Exception as e:
        print(e)

    flash("Admin approved!", "success")
    return redirect('/superadmin/admins')


# ============================================================
# REJECT ADMIN
# ============================================================
@app.route('/superadmin/reject-admin/<int:admin_id>')
def reject_admin(admin_id):

    if 'superadmin_id' not in session:
        flash("Please login!", "danger")
        return redirect('/superadmin-login')

    conn = get_db_connection()
    cursor = conn.cursor()

    # ✅ SQLite
    cursor.execute("SELECT * FROM admin WHERE admin_id = ?", (admin_id,))
    admin = cursor.fetchone()

    if not admin:
        cursor.close()
        conn.close()
        flash("Admin not found!", "danger")
        return redirect('/superadmin/admins')

    cursor.execute(
        "UPDATE admin SET status = 'rejected' WHERE admin_id = ?",
        (admin_id,)
    )

    conn.commit()
    cursor.close()
    conn.close()

    admin = dict(admin)

    message = Message(
        subject="Admin Rejected",
        sender=app.config['MAIL_USERNAME'],
        recipients=[admin['email']]
    )
    message.body = "Your admin account is rejected."

    try:
        mail.send(message)
    except Exception as e:
        print(e)

    flash("Admin rejected!", "success")
    return redirect('/superadmin/admins')

# ============================================================
# VIEW ALL PRODUCTS
# ============================================================
@app.route('/superadmin/products')
def superadmin_products():

    if not superadmin_required():
        return redirect('/superadmin-login')

    conn = get_db_connection()
    cursor = conn.cursor()

    # ✅ SQLite
    cursor.execute("""
        SELECT products.*, admin.name AS admin_name
        FROM products
        LEFT JOIN admin ON products.admin_id = admin.admin_id
        ORDER BY products.product_id DESC
    """)
    products = cursor.fetchall()

    cursor.close()
    conn.close()

    return render_template('superadmin/sa_products.html', products=products)


# ============================================================
# VIEW ALL ORDERS
# ============================================================
@app.route('/superadmin/orders')
def superadmin_orders():

    if not superadmin_required():
        return redirect('/superadmin-login')

    conn = get_db_connection()
    cursor = conn.cursor()

    cursor.execute("""
        SELECT *
        FROM orders
        ORDER BY order_id DESC
    """)
    orders = cursor.fetchall()

    cursor.close()
    conn.close()

    return render_template('superadmin/sa_orders.html', orders=orders)


# ============================================================
# VIEW REVENUE
# ============================================================
@app.route('/superadmin/revenue')
def superadmin_revenue():

    if not superadmin_required():
        return redirect('/superadmin-login')

    conn = get_db_connection()
    cursor = conn.cursor()

    # total revenue
    cursor.execute("SELECT IFNULL(SUM(amount), 0) FROM orders")
    total_revenue = cursor.fetchone()[0]

    # FIXED QUERY
    cursor.execute("""
        SELECT 
            admin.name AS admin_name,
            IFNULL(SUM(order_items.price * order_items.quantity), 0) AS revenue
        FROM admin
        LEFT JOIN products ON admin.admin_id = products.admin_id
        LEFT JOIN order_items ON products.product_id = order_items.product_id
        LEFT JOIN orders ON order_items.order_id = orders.order_id
        GROUP BY admin.admin_id
    """)

    admin_revenue = cursor.fetchall()

    cursor.close()
    conn.close()

    return render_template(
        'superadmin/sa_revenue.html',
        total_revenue=total_revenue,
        admin_revenue=admin_revenue
    )
#=========================================================
# SUPER ADMIN FORGOT PASSWORD
#=========================================================

@app.route('/sa-forgot-password', methods=['GET', 'POST'])
def sa_forgot_password():

    if request.method == 'GET':
        return render_template("superadmin/sa_forgot_password.html", hide_superadmin_nav=True)

    email = request.form['email']

    conn = get_db_connection()
    cursor = conn.cursor()

    # ✅ SQLite
    cursor.execute("SELECT * FROM superadmins WHERE email = ?", (email,))
    admin = cursor.fetchone()

    cursor.close()
    conn.close()

    if not admin:
        flash("Email not found!", "danger")
        return redirect('/sa-forgot-password')

    otp = random.randint(100000, 999999)

    session['reset_email'] = email
    session['reset_otp'] = str(otp)

    msg = Message(
        subject="Password Reset OTP",
        sender=config.MAIL_USERNAME,
        recipients=[email]
    )
    msg.body = f"Your OTP is: {otp}"

    mail.send(msg)

    flash("OTP sent!", "success")
    return redirect('/sa-verify-reset-otp')


# ============================================================
# VERIFY RESET OTP
# ============================================================
@app.route('/sa-verify-reset-otp', methods=['GET', 'POST'])
def sa_verify_reset_otp():

    if 'reset_email' not in session:
        flash("Start forgot password first!", "warning")
        return redirect('/sa-forgot-password')

    if request.method == 'GET':
        return render_template(
            "superadmin/sa_verify_reset_otp.html",
            hide_superadmin_nav=True
        )

    user_otp = request.form['otp']

    if user_otp != session.get('reset_otp'):
        flash("Invalid OTP!", "danger")
        return redirect('/sa-verify-reset-otp')

    session['otp_verified'] = True

    flash("OTP verified!", "success")
    return redirect('/sa-reset-password')


# ============================================================
# RESET PASSWORD
# ============================================================
@app.route('/sa-reset-password', methods=['GET', 'POST'])
def sa_reset_password():

    if 'reset_email' not in session:
        flash("Start from forgot password!", "warning")
        return redirect('/sa-forgot-password')

    if not session.get('otp_verified'):
        flash("Verify OTP first!", "warning")
        return redirect('/sa-verify-reset-otp')

    if request.method == 'GET':
        return render_template(
            "superadmin/sa_reset_password.html",
            hide_superadmin_nav=True
        )

    new_password = request.form['password']

    hashed_password = bcrypt.generate_password_hash(new_password).decode('utf-8')

    conn = get_db_connection()
    cursor = conn.cursor()

    # ✅ SQLite update
    cursor.execute(
        "UPDATE superadmins SET password = ? WHERE email = ?",
        (hashed_password, session.get('reset_email'))
    )

    conn.commit()
    cursor.close()
    conn.close()

    session.pop('reset_email', None)
    session.pop('reset_otp', None)
    session.pop('otp_verified', None)

    flash("Password updated!", "success")
    return redirect('/superadmin-login')

# ============================================================
# SUPER ADMIN LOGOUT
# ============================================================
@app.route('/superadmin/logout')
def superadmin_logout():
    session.clear()
    flash("Logged out successfully!", "success")
    return redirect('/superadmin-login')


# ============================================================
# RUN APP
# ============================================================
if __name__ == '__main__':
    app.run(debug=True)
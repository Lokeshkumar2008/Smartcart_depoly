# config.py
# ------------------------------------
# SQLite Configuration Version
# ------------------------------------

# ================= SECRET =================
SECRET_KEY = "abc@123"


# ================= DATABASE (SQLITE) =================
# Instead of MySQL (host/user/password),
# SQLite uses a single file

DB_NAME = "smartcart.db"


# ================= EMAIL =================
MAIL_SERVER = 'smtp.gmail.com'
MAIL_PORT = 587
MAIL_USE_TLS = True
MAIL_USERNAME = 'lokeshkumarloki580@gmail.com'
MAIL_PASSWORD = 'femn iawv ckpl oqhy'   # Gmail App Password


# ================= FILE UPLOAD =================
ADMIN_UPLOAD_FOLDER = "static/uploads/admin_profiles"


# ================= RAZORPAY =================
RAZORPAY_KEY_ID = "rzp_test_SgsdZqH3kA7V8x"
RAZORPAY_KEY_SECRET = "ddvCrG7YhYlPTyWchiNLk5zT"
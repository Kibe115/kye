import base64
import json
import os
import sqlite3
from datetime import datetime
from io import BytesIO

import openpyxl
import requests
from flask import (
    Flask,
    flash,
    g,
    jsonify,
    redirect,
    render_template,
    request,
    send_file,
    session,
    url_for,
)
from werkzeug.security import check_password_hash, generate_password_hash

from config import Config


app = Flask(__name__)
config = Config()
app.config["SECRET_KEY"] = config.SECRET_KEY

PACKAGES = {
    "30GB": {
        "name": "30GB Monthly",
        "amount": 299,
        "description": "30GB Safaricom monthly browsing package",
    },
    "50GB": {
        "name": "50GB Monthly",
        "amount": 500,
        "description": "50GB Safaricom monthly browsing package",
    },
}


def get_db():
    if "db" not in g:
        os.makedirs(config.INSTANCE_DIR, exist_ok=True)
        g.db = sqlite3.connect(config.DB_PATH)
        g.db.row_factory = sqlite3.Row
    return g.db


@app.teardown_appcontext
def close_db(exception=None):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db():
    db = get_db()
    db.execute(
        """
        CREATE TABLE IF NOT EXISTS payments (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            customer_phone TEXT NOT NULL,
            package_code TEXT NOT NULL,
            package_name TEXT NOT NULL,
            amount INTEGER NOT NULL,
            merchant_request_id TEXT,
            checkout_request_id TEXT,
            mpesa_receipt_number TEXT,
            result_code INTEGER,
            result_desc TEXT,
            status TEXT NOT NULL DEFAULT 'PENDING',
            fulfillment_status TEXT NOT NULL DEFAULT 'NOT_STARTED',
            raw_callback_json TEXT,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )
        """
    )
    db.execute(
        """
        CREATE TABLE IF NOT EXISTS admins (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT UNIQUE NOT NULL,
            password_hash TEXT NOT NULL,
            created_at TEXT NOT NULL
        )
        """
    )
    db.commit()
    seed_admin()


def seed_admin():
    db = get_db()
    existing = db.execute("SELECT id FROM admins WHERE username = ?", (config.ADMIN_USERNAME,)).fetchone()
    if existing:
        return

    db.execute(
        "INSERT INTO admins (username, password_hash, created_at) VALUES (?, ?, ?)",
        (
            config.ADMIN_USERNAME,
            generate_password_hash(config.ADMIN_PASSWORD),
            datetime.utcnow().isoformat(),
        ),
    )
    db.commit()


with app.app_context():
    init_db()


def normalize_phone(phone: str) -> str:
    phone = phone.strip().replace(" ", "")
    if phone.startswith("0") and len(phone) == 10:
        return "254" + phone[1:]
    if phone.startswith("+"):
        phone = phone[1:]
    return phone


def valid_phone(phone: str) -> bool:
    import re

    return bool(re.fullmatch(r"254(7|1)\d{8}", phone))


def get_access_token() -> str:
    response = requests.get(
        config.token_url,
        auth=(config.MPESA_CONSUMER_KEY, config.MPESA_CONSUMER_SECRET),
        timeout=30,
    )
    response.raise_for_status()
    return response.json()["access_token"]


def generate_password(timestamp: str) -> str:
    raw = f"{config.MPESA_SHORTCODE}{config.MPESA_PASSKEY}{timestamp}"
    return base64.b64encode(raw.encode()).decode()


def initiate_stk_push(phone: str, amount: int, account_reference: str, transaction_desc: str):
    token = get_access_token()
    timestamp = datetime.utcnow().strftime("%Y%m%d%H%M%S")
    password = generate_password(timestamp)

    payload = {
        "BusinessShortCode": config.MPESA_SHORTCODE,
        "Password": password,
        "Timestamp": timestamp,
        "TransactionType": "CustomerPayBillOnline",
        "Amount": amount,
        "PartyA": phone,
        "PartyB": config.MPESA_SHORTCODE,
        "PhoneNumber": phone,
        "CallBackURL": config.mpesa_callback_url,
        "AccountReference": account_reference,
        "TransactionDesc": transaction_desc,
    }

    response = requests.post(
        config.stk_push_url,
        json=payload,
        headers={"Authorization": f"Bearer {token}"},
        timeout=30,
    )
    response.raise_for_status()
    return response.json()


@app.route("/")
def index():
    return render_template(
        "index.html",
        packages=PACKAGES,
        business_name=config.BUSINESS_NAME,
        receiving_till=config.RECEIVING_TILL,
    )


@app.post("/api/pay")
def api_pay():
    data = request.get_json(silent=True) or {}
    package_code = data.get("package_code", "").strip()
    phone = normalize_phone(data.get("phone", ""))

    if package_code not in PACKAGES:
        return jsonify({"ok": False, "message": "Invalid package selected."}), 400

    if not valid_phone(phone):
        return jsonify({"ok": False, "message": "Enter a valid Safaricom number."}), 400

    package = PACKAGES[package_code]
    now = datetime.utcnow().isoformat()

    db = get_db()
    cursor = db.execute(
        """
        INSERT INTO payments (
            customer_phone, package_code, package_name, amount,
            status, fulfillment_status, created_at, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            phone,
            package_code,
            package["name"],
            package["amount"],
            "PENDING",
            "NOT_STARTED",
            now,
            now,
        ),
    )
    payment_id = cursor.lastrowid
    db.commit()

    try:
        stk_response = initiate_stk_push(
            phone=phone,
            amount=package["amount"],
            account_reference=f"KENTECH-{payment_id}",
            transaction_desc=package["name"],
        )

        db.execute(
            """
            UPDATE payments
            SET merchant_request_id = ?, checkout_request_id = ?, result_desc = ?, updated_at = ?
            WHERE id = ?
            """,
            (
                stk_response.get("MerchantRequestID"),
                stk_response.get("CheckoutRequestID"),
                stk_response.get("CustomerMessage") or stk_response.get("ResponseDescription"),
                datetime.utcnow().isoformat(),
                payment_id,
            ),
        )
        db.commit()

        return jsonify(
            {
                "ok": True,
                "message": stk_response.get("CustomerMessage", "STK push sent successfully."),
                "payment_id": payment_id,
                "checkout_request_id": stk_response.get("CheckoutRequestID"),
            }
        )
    except requests.HTTPError as exc:
        db.execute(
            "UPDATE payments SET status = ?, result_desc = ?, updated_at = ? WHERE id = ?",
            ("FAILED", str(exc), datetime.utcnow().isoformat(), payment_id),
        )
        db.commit()
        return jsonify({"ok": False, "message": "Failed to initiate STK push. Check credentials and configuration."}), 500
    except Exception as exc:
        db.execute(
            "UPDATE payments SET status = ?, result_desc = ?, updated_at = ? WHERE id = ?",
            ("FAILED", str(exc), datetime.utcnow().isoformat(), payment_id),
        )
        db.commit()
        return jsonify({"ok": False, "message": "Unexpected error while initiating payment."}), 500


@app.get("/payment-status/<int:payment_id>")
def payment_status(payment_id: int):
    db = get_db()
    payment = db.execute("SELECT * FROM payments WHERE id = ?", (payment_id,)).fetchone()
    if not payment:
        flash("Payment record not found.", "error")
        return redirect(url_for("index"))
    return render_template("payment_status.html", payment=payment)


@app.post(config.MPESA_CALLBACK_PATH)
def mpesa_callback():
    payload = request.get_json(silent=True) or {}
    body = payload.get("Body", {}).get("stkCallback", {})

    merchant_request_id = body.get("MerchantRequestID")
    checkout_request_id = body.get("CheckoutRequestID")
    result_code = body.get("ResultCode")
    result_desc = body.get("ResultDesc")
    callback_items = body.get("CallbackMetadata", {}).get("Item", [])

    metadata = {}
    for item in callback_items:
        name = item.get("Name")
        value = item.get("Value")
        metadata[name] = value

    receipt = metadata.get("MpesaReceiptNumber")

    status = "PAID" if result_code == 0 else "FAILED"
    fulfillment_status = "READY_FOR_FULFILLMENT" if result_code == 0 else "NOT_STARTED"

    db = get_db()
    db.execute(
        """
        UPDATE payments
        SET mpesa_receipt_number = ?,
            result_code = ?,
            result_desc = ?,
            status = ?,
            fulfillment_status = ?,
            raw_callback_json = ?,
            updated_at = ?
        WHERE merchant_request_id = ? OR checkout_request_id = ?
        """,
        (
            receipt,
            result_code,
            result_desc,
            status,
            fulfillment_status,
            json.dumps(payload),
            datetime.utcnow().isoformat(),
            merchant_request_id,
            checkout_request_id,
        ),
    )
    db.commit()

    return jsonify({"ResultCode": 0, "ResultDesc": "Accepted"})


@app.get("/admin/login")
def admin_login_page():
    if session.get("admin_logged_in"):
        return redirect(url_for("admin_dashboard"))
    return render_template("admin_login.html")


@app.post("/admin/login")
def admin_login():
    username = request.form.get("username", "").strip()
    password = request.form.get("password", "")

    db = get_db()
    admin = db.execute("SELECT * FROM admins WHERE username = ?", (username,)).fetchone()

    if not admin or not check_password_hash(admin["password_hash"], password):
        flash("Invalid admin credentials.", "error")
        return redirect(url_for("admin_login_page"))

    session["admin_logged_in"] = True
    session["admin_username"] = username
    return redirect(url_for("admin_dashboard"))


@app.get("/admin/logout")
def admin_logout():
    session.clear()
    return redirect(url_for("admin_login_page"))


@app.get("/admin")
def admin_dashboard():
    if not session.get("admin_logged_in"):
        return redirect(url_for("admin_login_page"))

    db = get_db()
    payments = db.execute("SELECT * FROM payments ORDER BY id DESC").fetchall()

    totals = {
        "total_orders": len(payments),
        "paid_orders": sum(1 for row in payments if row["status"] == "PAID"),
        "pending_orders": sum(1 for row in payments if row["status"] == "PENDING"),
        "failed_orders": sum(1 for row in payments if row["status"] == "FAILED"),
        "revenue": sum(row["amount"] for row in payments if row["status"] == "PAID"),
    }

    return render_template("admin_dashboard.html", payments=payments, totals=totals)


@app.get("/admin/export/payments.xlsx")
def export_payments_excel():
    if not session.get("admin_logged_in"):
        return redirect(url_for("admin_login_page"))

    db = get_db()
    payments = db.execute("SELECT * FROM payments ORDER BY id DESC").fetchall()

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Payments"

    headers = [
        "ID",
        "Customer Phone",
        "Package Code",
        "Package Name",
        "Amount",
        "Status",
        "Fulfillment Status",
        "M-Pesa Receipt",
        "Merchant Request ID",
        "Checkout Request ID",
        "Result Code",
        "Result Description",
        "Created At",
        "Updated At",
    ]
    ws.append(headers)

    for row in payments:
        ws.append([
            row["id"],
            row["customer_phone"],
            row["package_code"],
            row["package_name"],
            row["amount"],
            row["status"],
            row["fulfillment_status"],
            row["mpesa_receipt_number"],
            row["merchant_request_id"],
            row["checkout_request_id"],
            row["result_code"],
            row["result_desc"],
            row["created_at"],
            row["updated_at"],
        ])

    for col in ws.columns:
        max_len = 0
        col_letter = col[0].column_letter
        for cell in col:
            value = "" if cell.value is None else str(cell.value)
            max_len = max(max_len, len(value))
        ws.column_dimensions[col_letter].width = min(max_len + 2, 35)

    output = BytesIO()
    wb.save(output)
    output.seek(0)

    return send_file(
        output,
        as_attachment=True,
        download_name="kentech_payments.xlsx",
        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )


if __name__ == "__main__":
    app.run(debug=True)

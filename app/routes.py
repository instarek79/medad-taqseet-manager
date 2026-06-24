from datetime import date, datetime
from pathlib import Path
import io
import shutil
import sqlite3
import tempfile
import uuid

from flask import (
    Blueprint, current_app, flash, redirect, render_template, request, send_file,
    send_from_directory, url_for,
)
from werkzeug.security import check_password_hash, generate_password_hash
from werkzeug.utils import secure_filename

from .db import (
    close_db, database_path, get_db, get_setting, init_db, set_setting,
)
from .services import create_contract, money, record_payment, refresh_statuses


main = Blueprint("main", __name__)
main.add_app_template_filter(money, "money")
ALLOWED_IDENTITY_EXTENSIONS = {"png", "jpg", "jpeg", "webp"}


def save_identity_image(file):
    if not file or not file.filename:
        return ""
    extension = secure_filename(file.filename).rsplit(".", 1)[-1].lower()
    if extension not in ALLOWED_IDENTITY_EXTENSIONS:
        raise ValueError("صورة تحقيق الشخصية يجب أن تكون PNG أو JPG أو WEBP")
    filename = f"{uuid.uuid4().hex}.{extension}"
    file.save(Path(current_app.config["IDENTITY_UPLOAD_FOLDER"]) / filename)
    return filename


def valid_admin_password(password):
    password_hash = get_setting("payment_password")
    return bool(password_hash and check_password_hash(password_hash, password or ""))


def as_float(value, field_name):
    try:
        return float(value)
    except (TypeError, ValueError):
        raise ValueError(f"قيمة {field_name} غير صحيحة")


def as_int(value, field_name):
    try:
        return int(value)
    except (TypeError, ValueError):
        raise ValueError(f"قيمة {field_name} غير صحيحة")


@main.before_app_request
def update_automatic_statuses():
    refresh_statuses()


@main.route("/")
def dashboard():
    db = get_db()
    today = date.today().isoformat()
    month = today[:7]

    metrics = db.execute(
        """
        SELECT
            (SELECT COUNT(*) FROM clients) AS clients_count,
            (SELECT COALESCE(SUM(amount), 0) FROM installments
             WHERE due_date = ?) AS due_today,
            (SELECT COUNT(*) FROM installments
             WHERE due_date = ? AND status != 'paid') AS due_today_count,
            (SELECT COALESCE(SUM(amount - paid_amount), 0) FROM installments
             WHERE status IN ('overdue', 'partial_overdue')) AS overdue_total,
            (SELECT COUNT(*) FROM installments
             WHERE status IN ('overdue', 'partial_overdue')) AS overdue_count,
            (SELECT COALESCE(SUM(amount), 0) FROM payments
             WHERE substr(payment_date, 1, 7) = ?) AS collected_month
        """,
        (today, today, month),
    ).fetchone()

    due_today = db.execute(
        """
        SELECT i.*, c.item_name, cl.id AS client_id, cl.name, cl.phone
        FROM installments i
        JOIN contracts c ON c.id = i.contract_id
        JOIN clients cl ON cl.id = c.client_id
        WHERE i.due_date = ?
        ORDER BY i.status = 'paid', cl.name
        """,
        (today,),
    ).fetchall()

    overdue = db.execute(
        """
        SELECT i.*, c.item_name, cl.id AS client_id, cl.name, cl.phone,
               CAST(julianday(?) - julianday(i.due_date) AS INTEGER) AS late_days
        FROM installments i
        JOIN contracts c ON c.id = i.contract_id
        JOIN clients cl ON cl.id = c.client_id
        WHERE i.status IN ('overdue', 'partial_overdue')
        ORDER BY i.due_date
        LIMIT 8
        """,
        (today,),
    ).fetchall()

    recent_payments = db.execute(
        """
        SELECT p.*, cl.name, c.item_name
        FROM payments p
        JOIN installments i ON i.id = p.installment_id
        JOIN contracts c ON c.id = i.contract_id
        JOIN clients cl ON cl.id = c.client_id
        ORDER BY p.payment_date DESC, p.id DESC
        LIMIT 6
        """
    ).fetchall()
    return render_template(
        "dashboard.html",
        metrics=metrics,
        due_today=due_today,
        overdue=overdue,
        recent_payments=recent_payments,
        today=today,
    )


@main.route("/clients")
def clients():
    db = get_db()
    query = request.args.get("q", "").strip()
    status = request.args.get("status", "")
    sql = """
        SELECT cl.*,
               COUNT(DISTINCT c.id) AS contracts_count,
               COALESCE(SUM(i.amount - i.paid_amount), 0) AS balance
        FROM clients cl
        LEFT JOIN contracts c ON c.client_id = cl.id
        LEFT JOIN installments i ON i.contract_id = c.id
        WHERE 1 = 1
    """
    params = []
    if query:
        sql += " AND (cl.name LIKE ? OR cl.phone LIKE ? OR cl.national_id LIKE ?)"
        term = f"%{query}%"
        params.extend([term, term, term])
    if status:
        sql += " AND cl.status = ?"
        params.append(status)
    sql += " GROUP BY cl.id ORDER BY cl.id DESC"
    rows = db.execute(sql, params).fetchall()
    return render_template("clients.html", clients=rows, query=query, status=status)


@main.route("/clients/new", methods=["GET", "POST"])
def new_client():
    if request.method == "POST":
        name = request.form.get("name", "").strip()
        phone = request.form.get("phone", "").strip()
        if not name or not phone:
            flash("الاسم ورقم الهاتف مطلوبان", "error")
            return render_template("client_form.html")
        db = get_db()
        try:
            identity_image = save_identity_image(request.files.get("identity_image"))
        except ValueError as error:
            flash(str(error), "error")
            return render_template("client_form.html")
        cursor = db.execute(
            """
            INSERT INTO clients (
                name, phone, national_id, address, notes, identity_image
            ) VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                name,
                phone,
                request.form.get("national_id", "").strip(),
                request.form.get("address", "").strip(),
                request.form.get("notes", "").strip(),
                identity_image,
            ),
        )
        db.commit()
        flash("تمت إضافة العميل بنجاح", "success")
        return redirect(url_for("main.client_detail", client_id=cursor.lastrowid))
    return render_template("client_form.html")


@main.route("/clients/<int:client_id>")
def client_detail(client_id):
    db = get_db()
    client = db.execute(
        "SELECT * FROM clients WHERE id = ?", (client_id,)
    ).fetchone()
    if not client:
        return ("العميل غير موجود", 404)
    contracts = db.execute(
        """
        SELECT c.*,
               COALESCE(SUM(i.amount), 0) AS installments_total,
               COALESCE(SUM(i.paid_amount), 0) AS paid_total
        FROM contracts c
        LEFT JOIN installments i ON i.contract_id = c.id
        WHERE c.client_id = ?
        GROUP BY c.id
        ORDER BY c.id DESC
        """,
        (client_id,),
    ).fetchall()
    installments = db.execute(
        """
        SELECT i.*, c.item_name
        FROM installments i
        JOIN contracts c ON c.id = i.contract_id
        WHERE c.client_id = ?
        ORDER BY i.due_date DESC
        """,
        (client_id,),
    ).fetchall()
    payments = db.execute(
        """
        SELECT p.*, i.installment_no, c.item_name
        FROM payments p
        JOIN installments i ON i.id = p.installment_id
        JOIN contracts c ON c.id = i.contract_id
        WHERE c.client_id = ?
        ORDER BY p.payment_date DESC, p.id DESC
        """,
        (client_id,),
    ).fetchall()
    return render_template(
        "client_detail.html",
        client=client,
        contracts=contracts,
        installments=installments,
        payments=payments,
        today=date.today().isoformat(),
    )


@main.route("/clients/<int:client_id>/contracts/new", methods=["GET", "POST"])
def new_contract(client_id):
    db = get_db()
    client = db.execute(
        "SELECT * FROM clients WHERE id = ?", (client_id,)
    ).fetchone()
    if not client:
        return ("العميل غير موجود", 404)

    if request.method == "POST":
        try:
            create_contract(
                client_id=client_id,
                item_type=request.form.get("item_type", "other").strip(),
                item_name=request.form.get("item_name", "").strip(),
                original_price=as_float(
                    request.form.get("original_price"), "القيمة الأصلية"
                ),
                total_amount=as_float(request.form.get("total_amount"), "الإجمالي"),
                down_payment=as_float(request.form.get("down_payment", 0), "المقدم"),
                installment_count=as_int(
                    request.form.get("installment_count"), "عدد الأقساط"
                ),
                start_date=request.form.get("start_date", ""),
                brand=request.form.get("brand", "").strip(),
                model=request.form.get("model", "").strip(),
                ram=request.form.get("ram", "").strip(),
                storage=request.form.get("storage", "").strip(),
                serial_number=request.form.get("serial_number", "").strip(),
                notes=request.form.get("notes", "").strip(),
            )
            flash("تم إنشاء العقد وجدول الأقساط تلقائيًا", "success")
            return redirect(url_for("main.client_detail", client_id=client_id))
        except (ValueError, TypeError) as error:
            flash(str(error), "error")
    return render_template(
        "contract_form.html", client=client, today=date.today().isoformat()
    )


@main.route("/installments/<int:installment_id>/pay", methods=["POST"])
def pay_installment(installment_id):
    db = get_db()
    installment = db.execute(
        """
        SELECT i.*, c.client_id
        FROM installments i
        JOIN contracts c ON c.id = i.contract_id
        WHERE i.id = ?
        """,
        (installment_id,),
    ).fetchone()
    if not installment:
        return ("القسط غير موجود", 404)
    if not valid_admin_password(request.form.get("payment_password", "")):
        flash("كلمة سر تأكيد السداد غير صحيحة", "error")
        return redirect(
            request.form.get("next")
            or url_for("main.client_detail", client_id=installment["client_id"])
        )
    try:
        payment_id = record_payment(
            installment_id,
            as_float(request.form.get("amount"), "الدفعة"),
            request.form.get("payment_date", date.today().isoformat()),
            request.form.get("method", "cash"),
            request.form.get("notes", "").strip(),
        )
        flash("تم تسجيل الدفعة وتحديث الرصيد", "success")
        return redirect(url_for("main.payment_receipt", payment_id=payment_id))
    except ValueError as error:
        flash(str(error), "error")
    next_url = request.form.get("next") or url_for(
        "main.client_detail", client_id=installment["client_id"]
    )
    return redirect(next_url)


@main.route("/payments/<int:payment_id>/receipt")
def payment_receipt(payment_id):
    payment = get_db().execute(
        """
        SELECT p.*, i.installment_no, i.amount AS installment_amount,
               c.item_name, c.brand, c.model, c.client_id,
               cl.name AS client_name, cl.phone, cl.national_id
        FROM payments p
        JOIN installments i ON i.id = p.installment_id
        JOIN contracts c ON c.id = i.contract_id
        JOIN clients cl ON cl.id = c.client_id
        WHERE p.id = ?
        """,
        (payment_id,),
    ).fetchone()
    if not payment:
        return ("الإيصال غير موجود", 404)
    return render_template("receipt.html", payment=payment)


@main.route("/clients/<int:client_id>/identity")
def client_identity(client_id):
    client = get_db().execute(
        "SELECT identity_image FROM clients WHERE id = ?", (client_id,)
    ).fetchone()
    if not client or not client["identity_image"]:
        return ("لا توجد صورة", 404)
    return send_from_directory(
        current_app.config["IDENTITY_UPLOAD_FOLDER"],
        client["identity_image"],
    )


@main.route("/clients/<int:client_id>/identity", methods=["POST"])
def update_client_identity(client_id):
    db = get_db()
    client = db.execute(
        "SELECT identity_image FROM clients WHERE id = ?", (client_id,)
    ).fetchone()
    if not client:
        return ("العميل غير موجود", 404)
    try:
        filename = save_identity_image(request.files.get("identity_image"))
        if not filename:
            raise ValueError("اختر صورة أولًا")
        db.execute(
            "UPDATE clients SET identity_image = ? WHERE id = ?",
            (filename, client_id),
        )
        db.commit()
        old_file = client["identity_image"]
        if old_file:
            old_path = Path(current_app.config["IDENTITY_UPLOAD_FOLDER"]) / old_file
            old_path.unlink(missing_ok=True)
        flash("تم حفظ صورة تحقيق الشخصية", "success")
    except ValueError as error:
        flash(str(error), "error")
    return redirect(url_for("main.client_detail", client_id=client_id))


@main.route("/search")
def search():
    db = get_db()
    query = request.args.get("q", "").strip()
    results = []
    if query:
        term = f"%{query}%"
        results = db.execute(
            """
            SELECT cl.*,
                   COALESCE(SUM(i.amount - i.paid_amount), 0) AS balance
            FROM clients cl
            LEFT JOIN contracts c ON c.client_id = cl.id
            LEFT JOIN installments i ON i.contract_id = c.id
            WHERE cl.name LIKE ? OR cl.phone LIKE ? OR cl.national_id LIKE ?
                  OR c.item_name LIKE ? OR c.brand LIKE ? OR c.model LIKE ?
                  OR c.serial_number LIKE ?
            GROUP BY cl.id
            ORDER BY cl.name
            """,
            (term, term, term, term, term, term, term),
        ).fetchall()
    return render_template("search.html", query=query, results=results)


@main.route("/reports")
def reports():
    db = get_db()
    today = date.today()
    period_type = request.args.get("type", "monthly")
    default_period = (
        today.strftime("%Y") if period_type == "yearly" else today.strftime("%Y-%m")
    )
    period = request.args.get("period", default_period)
    prefix = period[:4] if period_type == "yearly" else period[:7]

    summary = db.execute(
        """
        SELECT
            COALESCE((SELECT SUM(amount) FROM payments
                      WHERE substr(payment_date, 1, ?) = ?), 0) AS collected,
            COALESCE((SELECT SUM(amount) FROM installments
                      WHERE substr(due_date, 1, ?) = ?), 0) AS scheduled,
            COALESCE((SELECT SUM(amount - paid_amount) FROM installments
                      WHERE substr(due_date, 1, ?) = ?
                      AND status IN ('overdue', 'partial_overdue')), 0) AS overdue
        """,
        (len(prefix), prefix, len(prefix), prefix, len(prefix), prefix),
    ).fetchone()

    rows = db.execute(
        """
        SELECT substr(p.payment_date, 1, 10) AS payment_date,
               cl.name, c.item_name, p.amount, p.method
        FROM payments p
        JOIN installments i ON i.id = p.installment_id
        JOIN contracts c ON c.id = i.contract_id
        JOIN clients cl ON cl.id = c.client_id
        WHERE substr(p.payment_date, 1, ?) = ?
        ORDER BY p.payment_date DESC, p.id DESC
        """,
        (len(prefix), prefix),
    ).fetchall()

    trend = db.execute(
        """
        SELECT substr(payment_date, 1, 7) AS label, SUM(amount) AS total
        FROM payments
        WHERE payment_date >= date('now', '-11 months', 'start of month')
        GROUP BY substr(payment_date, 1, 7)
        ORDER BY label
        """
    ).fetchall()
    return render_template(
        "reports.html",
        summary=summary,
        rows=rows,
        trend=trend,
        period=period,
        period_type=period_type,
    )


@main.route("/admin")
def admin():
    db = get_db()
    stats = db.execute(
        """
        SELECT
            (SELECT COUNT(*) FROM clients) AS clients_count,
            (SELECT COUNT(*) FROM contracts) AS contracts_count,
            (SELECT COUNT(*) FROM installments) AS installments_count,
            (SELECT COUNT(*) FROM payments) AS payments_count
        """
    ).fetchone()
    integrity = db.execute("PRAGMA integrity_check").fetchone()[0]
    db_path = database_path()
    return render_template(
        "admin.html",
        stats=stats,
        integrity=integrity,
        database_size=db_path.stat().st_size if db_path.exists() else 0,
        default_password_warning=valid_admin_password("1234"),
    )


@main.route("/admin/password", methods=["POST"])
def change_admin_password():
    current_password = request.form.get("current_password", "")
    new_password = request.form.get("new_password", "")
    confirmation = request.form.get("confirm_password", "")
    if not valid_admin_password(current_password):
        flash("كلمة السر الحالية غير صحيحة", "error")
    elif len(new_password) < 4:
        flash("كلمة السر الجديدة يجب ألا تقل عن 4 أحرف أو أرقام", "error")
    elif new_password != confirmation:
        flash("تأكيد كلمة السر الجديدة غير مطابق", "error")
    else:
        set_setting("payment_password", generate_password_hash(new_password))
        flash("تم تغيير كلمة سر السداد والإدارة", "success")
    return redirect(url_for("main.admin"))


@main.route("/admin/database/backup", methods=["POST"])
def database_backup():
    if not valid_admin_password(request.form.get("admin_password", "")):
        flash("كلمة السر غير صحيحة", "error")
        return redirect(url_for("main.admin"))
    backup_file = tempfile.NamedTemporaryFile(
        suffix=".db", delete=False, dir=Path(current_app.root_path).parent
    )
    backup_file.close()
    destination = sqlite3.connect(backup_file.name)
    try:
        get_db().backup(destination)
    finally:
        destination.close()
    backup_bytes = io.BytesIO(Path(backup_file.name).read_bytes())
    Path(backup_file.name).unlink(missing_ok=True)
    filename = f"taqseet-backup-{datetime.now():%Y-%m-%d-%H%M}.db"
    return send_file(
        backup_bytes,
        as_attachment=True,
        download_name=filename,
        mimetype="application/vnd.sqlite3",
    )


@main.route("/admin/database/restore", methods=["POST"])
def database_restore():
    if not valid_admin_password(request.form.get("admin_password", "")):
        flash("كلمة السر غير صحيحة", "error")
        return redirect(url_for("main.admin"))
    uploaded = request.files.get("database_file")
    if not uploaded or not uploaded.filename.lower().endswith(".db"):
        flash("اختر ملف قاعدة بيانات بصيغة DB", "error")
        return redirect(url_for("main.admin"))

    temp_file = tempfile.NamedTemporaryFile(
        suffix=".db", delete=False, dir=Path(current_app.root_path).parent
    )
    temp_path = Path(temp_file.name)
    temp_file.close()
    uploaded.save(temp_path)
    required_tables = {
        "clients", "contracts", "installments", "payments",
    }
    try:
        candidate = sqlite3.connect(temp_path)
        tables = {
            row[0] for row in candidate.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            ).fetchall()
        }
        integrity = candidate.execute("PRAGMA integrity_check").fetchone()[0]
        candidate.close()
        if integrity != "ok" or not required_tables.issubset(tables):
            raise ValueError("ملف قاعدة البيانات غير صالح أو غير متوافق")

        target = database_path()
        safety_copy = target.with_name(
            f"taqseet-before-restore-{datetime.now():%Y%m%d-%H%M%S}.db"
        )
        close_db()
        if target.exists():
            shutil.copy2(target, safety_copy)
        shutil.copy2(temp_path, target)
        init_db()
        flash("تمت استعادة قاعدة البيانات وإنشاء نسخة أمان من البيانات السابقة", "success")
    except (sqlite3.DatabaseError, ValueError) as error:
        flash(str(error), "error")
    finally:
        temp_path.unlink(missing_ok=True)
    return redirect(url_for("main.admin"))

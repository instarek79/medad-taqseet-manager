import calendar
from datetime import date, datetime

from .db import get_db


def add_months(value, months):
    month_index = value.month - 1 + months
    year = value.year + month_index // 12
    month = month_index % 12 + 1
    day = min(value.day, calendar.monthrange(year, month)[1])
    return date(year, month, day)


def money(value):
    return f"{float(value or 0):,.2f}"


def refresh_statuses():
    db = get_db()
    today = date.today().isoformat()
    db.execute(
        """
        UPDATE installments
        SET status = CASE
            WHEN paid_amount >= amount THEN 'paid'
            WHEN paid_amount > 0 AND due_date < ? THEN 'partial_overdue'
            WHEN paid_amount > 0 THEN 'partial'
            WHEN due_date < ? THEN 'overdue'
            ELSE 'pending'
        END
        """,
        (today, today),
    )
    db.execute(
        """
        UPDATE contracts
        SET status = CASE
            WHEN NOT EXISTS (
                SELECT 1 FROM installments i
                WHERE i.contract_id = contracts.id AND i.status != 'paid'
            ) THEN 'completed'
            WHEN EXISTS (
                SELECT 1 FROM installments i
                WHERE i.contract_id = contracts.id
                AND i.status IN ('overdue', 'partial_overdue')
            ) THEN 'late'
            ELSE 'active'
        END
        """
    )
    db.execute(
        """
        UPDATE clients
        SET status = CASE
            WHEN EXISTS (
                SELECT 1 FROM contracts c
                WHERE c.client_id = clients.id AND c.status = 'late'
            ) THEN 'late'
            WHEN EXISTS (
                SELECT 1 FROM contracts c
                WHERE c.client_id = clients.id AND c.status = 'active'
            ) THEN 'active'
            WHEN EXISTS (
                SELECT 1 FROM contracts c
                WHERE c.client_id = clients.id
            ) THEN 'completed'
            ELSE 'new'
        END,
        updated_at = CURRENT_TIMESTAMP
        """
    )
    db.commit()


def create_contract(
    client_id, item_type, item_name, original_price, total_amount,
    down_payment, installment_count, start_date, brand="", model="",
    ram="", storage="", serial_number="", notes=""
):
    db = get_db()
    financed = total_amount - down_payment
    if financed < 0:
        raise ValueError("المقدم لا يمكن أن يكون أكبر من سعر التقسيط")
    if original_price < 0:
        raise ValueError("القيمة الأصلية لا يمكن أن تكون أقل من صفر")
    if item_type == "mobile" and not all(
        [brand, model, ram, storage, serial_number]
    ):
        raise ValueError(
            "الماركة والموديل والذاكرة والتخزين والسيريال مطلوبة للهاتف"
        )

    cursor = db.execute(
        """
        INSERT INTO contracts (
            client_id, item_type, item_name, brand, model, ram, storage,
            serial_number, original_price, total_amount, down_payment,
            installment_count, start_date, notes
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            client_id, item_type, item_name, brand, model, ram, storage,
            serial_number, original_price, total_amount, down_payment,
            installment_count, start_date, notes,
        ),
    )
    contract_id = cursor.lastrowid
    first_date = datetime.strptime(start_date, "%Y-%m-%d").date()
    base_amount = round(financed / installment_count, 2)
    allocated = 0.0

    for index in range(installment_count):
        amount = base_amount
        if index == installment_count - 1:
            amount = round(financed - allocated, 2)
        allocated += amount
        db.execute(
            """
            INSERT INTO installments (
                contract_id, installment_no, due_date, amount
            ) VALUES (?, ?, ?, ?)
            """,
            (
                contract_id,
                index + 1,
                add_months(first_date, index).isoformat(),
                amount,
            ),
        )

    db.commit()
    refresh_statuses()
    return contract_id


def record_payment(installment_id, amount, payment_date, method, notes=""):
    db = get_db()
    installment = db.execute(
        "SELECT * FROM installments WHERE id = ?", (installment_id,)
    ).fetchone()
    if not installment:
        raise ValueError("القسط غير موجود")

    remaining = round(installment["amount"] - installment["paid_amount"], 2)
    if amount <= 0:
        raise ValueError("قيمة الدفعة يجب أن تكون أكبر من صفر")
    if amount > remaining:
        raise ValueError(f"قيمة الدفعة أكبر من المتبقي ({money(remaining)})")

    db.execute(
        """
        INSERT INTO payments (installment_id, amount, payment_date, method, notes)
        VALUES (?, ?, ?, ?, ?)
        """,
        (installment_id, amount, payment_date, method, notes),
    )
    payment_id = db.execute("SELECT last_insert_rowid() AS id").fetchone()["id"]
    db.execute(
        """
        UPDATE installments
        SET paid_amount = paid_amount + ?,
            paid_at = CASE WHEN paid_amount + ? >= amount THEN ? ELSE paid_at END
        WHERE id = ?
        """,
        (amount, amount, payment_date, installment_id),
    )
    db.commit()
    refresh_statuses()
    return payment_id

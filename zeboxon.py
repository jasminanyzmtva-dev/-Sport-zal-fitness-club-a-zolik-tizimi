from __future__ import annotations

from datetime import date, datetime, timedelta
import sqlite3

DB_PATH = "gym_membership.db"


def parse_date(value: str) -> date:
    return datetime.strptime(value.strip(), "%Y-%m-%d").date()


def get_conn() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    return conn


def init_db() -> None:
    with get_conn() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS members (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                full_name TEXT NOT NULL,
                phone TEXT NOT NULL UNIQUE,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );

            CREATE TABLE IF NOT EXISTS plans (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL UNIQUE,
                duration_days INTEGER NOT NULL CHECK(duration_days > 0),
                visit_limit INTEGER, -- NULL = cheksiz tashrif
                price REAL NOT NULL CHECK(price >= 0)
            );

            CREATE TABLE IF NOT EXISTS memberships (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                member_id INTEGER NOT NULL REFERENCES members(id),
                plan_id INTEGER NOT NULL REFERENCES plans(id),
                start_date TEXT NOT NULL,
                end_date TEXT NOT NULL,
                remaining_visits INTEGER, -- NULL = cheksiz
                frozen_at TEXT,
                status TEXT NOT NULL DEFAULT 'active'
                    CHECK(status IN ('active', 'frozen', 'expired', 'cancelled'))
            );

            CREATE TABLE IF NOT EXISTS check_ins (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                membership_id INTEGER NOT NULL REFERENCES memberships(id),
                checked_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );
            """
        )
        conn.commit()


def add_member(full_name: str, phone: str) -> int:
    with get_conn() as conn:
        cur = conn.execute(
            "INSERT INTO members (full_name, phone) VALUES (?, ?)",
            (full_name.strip(), phone.strip()),
        )
        conn.commit()
        return int(cur.lastrowid)


def add_plan(name: str, duration_days: int, price: float, visit_limit: int | None = None) -> int:
    with get_conn() as conn:
        cur = conn.execute(
            """
            INSERT INTO plans (name, duration_days, visit_limit, price)
            VALUES (?, ?, ?, ?)
            """,
            (name.strip(), duration_days, visit_limit, price),
        )
        conn.commit()
        return int(cur.lastrowid)


def assign_membership(member_id: int, plan_id: int, start_str: str) -> int:
    start = parse_date(start_str)
    with get_conn() as conn:
        plan = conn.execute(
            "SELECT duration_days, visit_limit FROM plans WHERE id = ?",
            (plan_id,),
        ).fetchone()
        if not plan:
            raise ValueError("Tarif topilmadi.")

        end = start + timedelta(days=int(plan["duration_days"]) - 1)
        cur = conn.execute(
            """
            INSERT INTO memberships (member_id, plan_id, start_date, end_date, remaining_visits, status)
            VALUES (?, ?, ?, ?, ?, 'active')
            """,
            (member_id, plan_id, start.isoformat(), end.isoformat(), plan["visit_limit"]),
        )
        conn.commit()
        return int(cur.lastrowid)


def freeze_membership(membership_id: int, freeze_date_str: str) -> None:
    freeze_dt = parse_date(freeze_date_str)
    with get_conn() as conn:
        row = conn.execute(
            "SELECT status FROM memberships WHERE id = ?",
            (membership_id,),
        ).fetchone()
        if not row or row["status"] != "active":
            raise ValueError("Faqat faol abonementni muzlatish mumkin.")
        conn.execute(
            "UPDATE memberships SET status = 'frozen', frozen_at = ? WHERE id = ?",
            (freeze_dt.isoformat(), membership_id),
        )
        conn.commit()


def unfreeze_membership(membership_id: int, resume_date_str: str) -> date:
    resume_dt = parse_date(resume_date_str)
    with get_conn() as conn:
        row = conn.execute(
            "SELECT status, frozen_at, end_date FROM memberships WHERE id = ?",
            (membership_id,),
        ).fetchone()
        if not row or row["status"] != "frozen" or not row["frozen_at"]:
            raise ValueError("Abonement muzlatilgan holatda emas.")

        frozen_dt = parse_date(row["frozen_at"])
        paused_days = max(0, (resume_dt - frozen_dt).days)
        new_end = parse_date(row["end_date"]) + timedelta(days=paused_days)
        conn.execute(
            """
            UPDATE memberships
            SET status = 'active', frozen_at = NULL, end_date = ?
            WHERE id = ?
            """,
            (new_end.isoformat(), membership_id),
        )
        conn.commit()
        return new_end


def check_in(member_id: int, today_str: str) -> tuple[bool, str]:
    today = parse_date(today_str)
    with get_conn() as conn:
        conn.execute("BEGIN IMMEDIATE;")
        m = conn.execute(
            """
            SELECT id, end_date, remaining_visits, status
            FROM memberships
            WHERE member_id = ? AND status = 'active'
            ORDER BY id DESC
            LIMIT 1
            """,
            (member_id,),
        ).fetchone()

        if not m:
            conn.rollback()
            return False, "Faol abonement topilmadi."

        end_dt = parse_date(m["end_date"])
        if today > end_dt:
            conn.execute("UPDATE memberships SET status = 'expired' WHERE id = ?", (m["id"],))
            conn.commit()
            return False, "Abonement muddati tugagan."

        rem = m["remaining_visits"]
        if rem is not None:
            if int(rem) <= 0:
                conn.rollback()
                return False, "Tashrif limiti tugagan."
            conn.execute(
                "UPDATE memberships SET remaining_visits = remaining_visits - 1 WHERE id = ?",
                (m["id"],),
            )

        conn.execute("INSERT INTO check_ins (membership_id) VALUES (?)", (m["id"],))
        conn.commit()
        return True, f"Kirish ruxsat etildi (abonement #{m['id']})."


def demo() -> None:
    init_db()
    with get_conn() as conn:
        conn.execute("INSERT OR IGNORE INTO plans (name, duration_days, visit_limit, price) VALUES ('12 tashrif', 30, 12, 350000)")
        conn.execute("INSERT OR IGNORE INTO plans (name, duration_days, visit_limit, price) VALUES ('Cheksiz 1 oy', 30, NULL, 550000)")
        conn.execute("INSERT OR IGNORE INTO members (full_name, phone) VALUES ('Madina Rasulova', '+998905551122')")
        conn.commit()
        plan_id = conn.execute("SELECT id FROM plans WHERE name = '12 tashrif'").fetchone()["id"]
        member_id = conn.execute("SELECT id FROM members WHERE phone = '+998905551122'").fetchone()["id"]

    m_id = assign_membership(member_id, plan_id, "2026-12-19")
    print(f"Abonement yaratildi: #{m_id}")
    print(check_in(member_id, "2026-12-19"))
    freeze_membership(m_id, "2026-12-21")
    new_end = unfreeze_membership(m_id, "2026-12-26")
    print(f"Muzlatishdan keyingi yangi tugash sanasi: {new_end}")


if __name__ == "__main__":
    demo()

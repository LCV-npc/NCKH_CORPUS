"""Authentication primitives and idempotent MySQL schema for corpus review.

The project uses direct MySQL access rather than an ORM.  This module keeps
password hashing, opaque sessions and schema setup in one place so API routes
never need to handle a plaintext password or a raw session token directly.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import os
import re
import secrets
from datetime import datetime, timedelta
from typing import Any

import mysql.connector
from fastapi import HTTPException

from config.env import load_backend_env


load_backend_env()

ROLE_ADMIN = "ADMIN"
ROLE_EXPERT = "EXPERT"
ROLE_REVIEWER = "REVIEWER"
PASSWORD_MIN_LENGTH = 10
PBKDF2_ITERATIONS = 600_000
SESSION_HOURS = int(os.getenv("AUTH_SESSION_HOURS", "12"))
_EMAIL_RE = re.compile(r"^[^\s@]+@[^\s@]+\.[^\s@]+$")


def ensure_auth_review_schema(db_config: dict[str, Any]) -> None:
    """Create review/auth tables without changing existing corpus tables."""
    connection = cursor = None
    try:
        connection = mysql.connector.connect(**db_config)
        cursor = connection.cursor()

        def ensure_column(table: str, column: str, definition: str) -> None:
            cursor.execute(
                "SELECT COUNT(*) FROM information_schema.columns "
                "WHERE table_schema = DATABASE() AND table_name = %s AND column_name = %s",
                (table, column),
            )
            if not cursor.fetchone()[0]:
                cursor.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")

        def ensure_index(table: str, index: str, definition: str) -> None:
            cursor.execute(
                "SELECT COUNT(*) FROM information_schema.statistics "
                "WHERE table_schema = DATABASE() AND table_name = %s AND index_name = %s",
                (table, index),
            )
            if not cursor.fetchone()[0]:
                cursor.execute(f"ALTER TABLE {table} ADD {definition}")

        def ensure_foreign_key(table: str, constraint: str, definition: str) -> None:
            cursor.execute(
                "SELECT COUNT(*) FROM information_schema.table_constraints "
                "WHERE constraint_schema = DATABASE() AND table_name = %s "
                "AND constraint_name = %s AND constraint_type = 'FOREIGN KEY'",
                (table, constraint),
            )
            if not cursor.fetchone()[0]:
                cursor.execute(f"ALTER TABLE {table} ADD CONSTRAINT {constraint} {definition}")
        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS users (
                id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
                full_name VARCHAR(200) NOT NULL,
                email VARCHAR(254) NOT NULL,
                password_hash VARCHAR(255) NOT NULL,
                role VARCHAR(16) NOT NULL DEFAULT 'EXPERT',
                is_active TINYINT(1) NOT NULL DEFAULT 1,
                created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
                PRIMARY KEY (id),
                UNIQUE KEY uq_users_email (email),
                KEY idx_users_role (role),
                CONSTRAINT chk_users_role CHECK (role IN ('ADMIN', 'EXPERT', 'REVIEWER'))
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
            """
        )
        # Migrate databases created before the Reviewer role was introduced.
        try:
            cursor.execute("ALTER TABLE users DROP CHECK chk_users_role")
        except mysql.connector.Error:
            pass
        try:
            cursor.execute(
                "ALTER TABLE users ADD CONSTRAINT chk_users_role "
                "CHECK (role IN ('ADMIN', 'EXPERT', 'REVIEWER'))"
            )
        except mysql.connector.Error:
            pass
        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS user_sessions (
                id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
                user_id BIGINT UNSIGNED NOT NULL,
                token_hash CHAR(64) NOT NULL,
                expires_at DATETIME NOT NULL,
                last_seen_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
                revoked_at DATETIME NULL DEFAULT NULL,
                created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
                PRIMARY KEY (id),
                UNIQUE KEY uq_user_sessions_token_hash (token_hash),
                KEY idx_user_sessions_user (user_id),
                KEY idx_user_sessions_expiry (expires_at),
                CONSTRAINT fk_user_sessions_user FOREIGN KEY (user_id)
                    REFERENCES users(id) ON UPDATE CASCADE ON DELETE CASCADE
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
            """
        )
        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS ai_document_labels (
                id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
                article_id INT UNSIGNED NOT NULL,
                model_name VARCHAR(120) NOT NULL,
                label_payload LONGTEXT NOT NULL,
                primary_icd10_code VARCHAR(100) NULL,
                primary_icd10_label VARCHAR(500) NULL,
                confidence DECIMAL(5,4) NULL,
                generated_by BIGINT UNSIGNED NULL,
                created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
                PRIMARY KEY (id),
                KEY idx_ai_labels_article (article_id, id),
                KEY idx_ai_labels_primary_code (primary_icd10_code),
                CONSTRAINT fk_ai_labels_article FOREIGN KEY (article_id)
                    REFERENCES articles(id) ON UPDATE CASCADE ON DELETE CASCADE,
                CONSTRAINT fk_ai_labels_user FOREIGN KEY (generated_by)
                    REFERENCES users(id) ON UPDATE CASCADE ON DELETE SET NULL
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
            """
        )
        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS expert_reviews (
                id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
                document_id INT UNSIGNED NOT NULL,
                expert_id BIGINT UNSIGNED NOT NULL,
                review_status VARCHAR(32) NOT NULL,
                label_source VARCHAR(16) NOT NULL DEFAULT 'icd10',
                original_labels_json LONGTEXT NOT NULL,
                annotations_json LONGTEXT NOT NULL,
                suggested_icd10_code VARCHAR(100) NULL,
                suggested_icd10_label VARCHAR(500) NULL,
                comment TEXT NOT NULL,
                created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
                PRIMARY KEY (id),
                KEY idx_reviews_document (document_id, id),
                KEY idx_reviews_expert (expert_id, id),
                KEY idx_reviews_status (review_status),
                CONSTRAINT fk_reviews_article FOREIGN KEY (document_id)
                    REFERENCES articles(id) ON UPDATE CASCADE ON DELETE CASCADE,
                CONSTRAINT fk_reviews_expert FOREIGN KEY (expert_id)
                    REFERENCES users(id) ON UPDATE CASCADE ON DELETE RESTRICT,
                CONSTRAINT chk_reviews_status CHECK (
                    review_status IN ('CORRECT', 'INCORRECT', 'NEEDS_REVISION')
                )
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
            """
        )
        # Add fields to installations created before per-entity review data.
        for column, definition in (
            ("label_source", "VARCHAR(16) NOT NULL DEFAULT 'icd10'"),
            ("annotations_json", "LONGTEXT NULL"),
        ):
            cursor.execute(
                "SELECT COUNT(*) FROM information_schema.columns "
                "WHERE table_schema = DATABASE() AND table_name = 'expert_reviews' AND column_name = %s",
                (column,),
            )
            if not cursor.fetchone()[0]:
                cursor.execute(f"ALTER TABLE expert_reviews ADD COLUMN {column} {definition}")
        cursor.execute(
            "UPDATE expert_reviews SET annotations_json = original_labels_json "
            "WHERE annotations_json IS NULL"
        )
        for column, definition in (
            ("concept_start", "INT NULL"),
            ("concept_end", "INT NULL"),
            ("context_json", "LONGTEXT NULL"),
        ):
            cursor.execute(
                "SELECT COUNT(*) FROM information_schema.columns "
                "WHERE table_schema = DATABASE() AND table_name = 'extracted_concepts' AND column_name = %s",
                (column,),
            )
            if not cursor.fetchone()[0]:
                cursor.execute(f"ALTER TABLE extracted_concepts ADD COLUMN {column} {definition}")
        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS reviewer_adjudications (
                id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
                document_id INT UNSIGNED NOT NULL,
                reviewer_id BIGINT UNSIGNED NOT NULL,
                decision_payload LONGTEXT NOT NULL,
                final_labels_json LONGTEXT NULL,
                resolution_status VARCHAR(24) NOT NULL DEFAULT 'CONFLICT',
                note TEXT NOT NULL,
                created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
                PRIMARY KEY (id),
                KEY idx_adjudications_document (document_id, id),
                KEY idx_adjudications_reviewer (reviewer_id, id),
                CONSTRAINT fk_adjudications_article FOREIGN KEY (document_id)
                    REFERENCES articles(id) ON UPDATE CASCADE ON DELETE CASCADE,
                CONSTRAINT fk_adjudications_reviewer FOREIGN KEY (reviewer_id)
                    REFERENCES users(id) ON UPDATE CASCADE ON DELETE RESTRICT
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
            """
        )
        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS labeling_sessions (
                id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
                name VARCHAR(255) NOT NULL,
                description TEXT NULL,
                reviewer_id BIGINT UNSIGNED NOT NULL,
                status VARCHAR(24) NOT NULL DEFAULT 'OPEN',
                created_by BIGINT UNSIGNED NOT NULL,
                created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
                PRIMARY KEY (id),
                KEY idx_labeling_sessions_status (status),
                KEY idx_labeling_sessions_reviewer (reviewer_id),
                CONSTRAINT chk_labeling_sessions_status CHECK (status IN ('OPEN', 'CLOSED', 'CANCELLED')),
                CONSTRAINT fk_labeling_sessions_reviewer FOREIGN KEY (reviewer_id) REFERENCES users(id) ON DELETE RESTRICT,
                CONSTRAINT fk_labeling_sessions_creator FOREIGN KEY (created_by) REFERENCES users(id) ON DELETE RESTRICT
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
            """
        )
        ensure_column(
            "labeling_sessions",
            "updated_at",
            "TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP",
        )
        ensure_index("labeling_sessions", "idx_labeling_sessions_status", "KEY idx_labeling_sessions_status (status)")
        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS labeling_session_assignments (
                id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
                session_id BIGINT UNSIGNED NOT NULL,
                article_id INT UNSIGNED NOT NULL,
                expert_id BIGINT UNSIGNED NOT NULL,
                created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
                PRIMARY KEY (id),
                UNIQUE KEY uq_session_article_expert (session_id, article_id, expert_id),
                KEY idx_assignment_expert (expert_id),
                CONSTRAINT fk_assignment_session FOREIGN KEY (session_id) REFERENCES labeling_sessions(id) ON DELETE CASCADE,
                CONSTRAINT fk_assignment_article FOREIGN KEY (article_id) REFERENCES articles(id) ON DELETE CASCADE,
                CONSTRAINT fk_assignment_expert FOREIGN KEY (expert_id) REFERENCES users(id) ON DELETE RESTRICT
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
            """
        )
        ensure_index(
            "labeling_session_assignments",
            "idx_assignment_article",
            "KEY idx_assignment_article (article_id, session_id)",
        )

        # Reviews and adjudications are linked to the exact labeling session.
        # Keeping these nullable preserves legacy rows while every new write is
        # required by the API to provide a session.
        ensure_column("expert_reviews", "session_id", "BIGINT UNSIGNED NULL AFTER document_id")
        ensure_index("expert_reviews", "idx_reviews_session", "KEY idx_reviews_session (session_id, document_id, expert_id)")
        ensure_foreign_key(
            "expert_reviews",
            "fk_reviews_session",
            "FOREIGN KEY (session_id) REFERENCES labeling_sessions(id) ON UPDATE CASCADE ON DELETE RESTRICT",
        )

        ensure_column("reviewer_adjudications", "session_id", "BIGINT UNSIGNED NULL AFTER document_id")
        ensure_column("reviewer_adjudications", "expert_review_a_id", "BIGINT UNSIGNED NULL AFTER reviewer_id")
        ensure_column("reviewer_adjudications", "expert_review_b_id", "BIGINT UNSIGNED NULL AFTER expert_review_a_id")
        ensure_index(
            "reviewer_adjudications",
            "idx_adjudications_session",
            "KEY idx_adjudications_session (session_id, document_id, id)",
        )
        ensure_foreign_key(
            "reviewer_adjudications",
            "fk_adjudications_session",
            "FOREIGN KEY (session_id) REFERENCES labeling_sessions(id) ON UPDATE CASCADE ON DELETE RESTRICT",
        )
        ensure_foreign_key(
            "reviewer_adjudications",
            "fk_adjudications_review_a",
            "FOREIGN KEY (expert_review_a_id) REFERENCES expert_reviews(id) ON UPDATE CASCADE ON DELETE RESTRICT",
        )
        ensure_foreign_key(
            "reviewer_adjudications",
            "fk_adjudications_review_b",
            "FOREIGN KEY (expert_review_b_id) REFERENCES expert_reviews(id) ON UPDATE CASCADE ON DELETE RESTRICT",
        )
        for column, definition in (
            ("final_labels_json", "LONGTEXT NULL"),
            ("resolution_status", "VARCHAR(24) NOT NULL DEFAULT 'CONFLICT'"),
        ):
            cursor.execute(
                "SELECT COUNT(*) FROM information_schema.columns "
                "WHERE table_schema = DATABASE() AND table_name = 'reviewer_adjudications' AND column_name = %s",
                (column,),
            )
            if not cursor.fetchone()[0]:
                cursor.execute(f"ALTER TABLE reviewer_adjudications ADD COLUMN {column} {definition}")
        connection.commit()
    finally:
        if cursor:
            cursor.close()
        if connection:
            connection.close()


def normalize_email(email: str) -> str:
    normalized = str(email or "").strip().casefold()
    if len(normalized) > 254 or not _EMAIL_RE.fullmatch(normalized):
        raise ValueError("Email không hợp lệ.")
    return normalized


def validate_password(password: str) -> str:
    value = str(password or "")
    if len(value) < PASSWORD_MIN_LENGTH:
        raise ValueError(f"Mật khẩu cần tối thiểu {PASSWORD_MIN_LENGTH} ký tự.")
    if len(value) > 256:
        raise ValueError("Mật khẩu quá dài.")
    return value


def hash_password(password: str) -> str:
    password_bytes = validate_password(password).encode("utf-8")
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password_bytes, salt, PBKDF2_ITERATIONS)
    return "pbkdf2_sha256${}${}${}".format(
        PBKDF2_ITERATIONS,
        base64.urlsafe_b64encode(salt).decode("ascii"),
        base64.urlsafe_b64encode(digest).decode("ascii"),
    )


def verify_password(password: str, stored_hash: str) -> bool:
    try:
        algorithm, iteration_text, salt_text, digest_text = str(stored_hash).split("$", 3)
        if algorithm != "pbkdf2_sha256":
            return False
        iterations = int(iteration_text)
        salt = base64.urlsafe_b64decode(salt_text.encode("ascii"))
        expected = base64.urlsafe_b64decode(digest_text.encode("ascii"))
        actual = hashlib.pbkdf2_hmac("sha256", str(password or "").encode("utf-8"), salt, iterations)
        return hmac.compare_digest(actual, expected)
    except (ValueError, TypeError, UnicodeError):
        return False


def public_user(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": int(row["id"]),
        "name": row["full_name"],
        "email": row["email"],
        "role": str(row["role"]).lower(),
    }


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def register_user(
    db_config: dict[str, Any],
    full_name: str,
    email: str,
    password: str,
    role: str,
) -> dict[str, Any]:
    name = str(full_name or "").strip()
    if not 2 <= len(name) <= 200:
        raise ValueError("Họ và tên phải có từ 2 đến 200 ký tự.")
    normalized_role = str(role or "").strip().upper()
    if normalized_role not in {ROLE_EXPERT, ROLE_REVIEWER}:
        raise ValueError("Vai trò tài khoản không hợp lệ.")
    normalized_email = normalize_email(email)
    password_hash = hash_password(password)
    connection = cursor = None
    try:
        connection = mysql.connector.connect(**db_config)
        cursor = connection.cursor(dictionary=True)
        cursor.execute(
            "INSERT INTO users (full_name, email, password_hash, role) VALUES (%s, %s, %s, %s)",
            (name, normalized_email, password_hash, normalized_role),
        )
        user_id = cursor.lastrowid
        connection.commit()
        return {"id": int(user_id), "name": name, "email": normalized_email, "role": normalized_role.lower()}
    except mysql.connector.IntegrityError as exc:
        if getattr(exc, "errno", None) == 1062:
            raise ValueError("Email đã được sử dụng.") from exc
        raise
    finally:
        if cursor:
            cursor.close()
        if connection:
            connection.close()


def register_expert(db_config: dict[str, Any], full_name: str, email: str, password: str) -> dict[str, Any]:
    return register_user(db_config, full_name, email, password, ROLE_EXPERT)


def register_reviewer(db_config: dict[str, Any], full_name: str, email: str, password: str) -> dict[str, Any]:
    return register_user(db_config, full_name, email, password, ROLE_REVIEWER)


def authenticate(db_config: dict[str, Any], email: str, password: str) -> tuple[dict[str, Any], str, datetime]:
    normalized_email = normalize_email(email)
    connection = cursor = None
    try:
        connection = mysql.connector.connect(**db_config)
        cursor = connection.cursor(dictionary=True)
        cursor.execute(
            "SELECT id, full_name, email, password_hash, role, is_active FROM users WHERE email = %s",
            (normalized_email,),
        )
        row = cursor.fetchone()
        if not row or not row["is_active"] or not verify_password(password, row["password_hash"]):
            raise HTTPException(status_code=401, detail="Email hoặc mật khẩu không đúng.")

        token = secrets.token_urlsafe(48)
        expires_at = datetime.now() + timedelta(hours=SESSION_HOURS)
        cursor.execute(
            "INSERT INTO user_sessions (user_id, token_hash, expires_at) VALUES (%s, %s, %s)",
            (row["id"], _token_hash(token), expires_at),
        )
        connection.commit()
        return public_user(row), token, expires_at
    finally:
        if cursor:
            cursor.close()
        if connection:
            connection.close()


def get_session_user(db_config: dict[str, Any], authorization: str | None) -> dict[str, Any]:
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Cần đăng nhập để truy cập tài nguyên này.")
    token = authorization.removeprefix("Bearer ").strip()
    if not token:
        raise HTTPException(status_code=401, detail="Phiên đăng nhập không hợp lệ.")

    connection = cursor = None
    try:
        connection = mysql.connector.connect(**db_config)
        cursor = connection.cursor(dictionary=True)
        cursor.execute(
            """
            SELECT u.id, u.full_name, u.email, u.role
            FROM user_sessions s
            JOIN users u ON u.id = s.user_id
            WHERE s.token_hash = %s AND s.revoked_at IS NULL
              AND s.expires_at > NOW() AND u.is_active = 1
            """,
            (_token_hash(token),),
        )
        row = cursor.fetchone()
        if not row:
            raise HTTPException(status_code=401, detail="Phiên đăng nhập đã hết hạn hoặc không hợp lệ.")
        cursor.execute("UPDATE user_sessions SET last_seen_at = NOW() WHERE token_hash = %s", (_token_hash(token),))
        connection.commit()
        return public_user(row)
    finally:
        if cursor:
            cursor.close()
        if connection:
            connection.close()


def revoke_session(db_config: dict[str, Any], authorization: str | None) -> None:
    if not authorization or not authorization.startswith("Bearer "):
        return
    token = authorization.removeprefix("Bearer ").strip()
    if not token:
        return
    connection = cursor = None
    try:
        connection = mysql.connector.connect(**db_config)
        cursor = connection.cursor()
        cursor.execute("UPDATE user_sessions SET revoked_at = NOW() WHERE token_hash = %s", (_token_hash(token),))
        connection.commit()
    finally:
        if cursor:
            cursor.close()
        if connection:
            connection.close()


def create_or_update_admin(db_config: dict[str, Any], full_name: str, email: str, password: str) -> dict[str, Any]:
    """Explicit seed helper; registration itself never creates an admin."""
    name = str(full_name or "").strip()
    if not 2 <= len(name) <= 200:
        raise ValueError("Họ và tên phải có từ 2 đến 200 ký tự.")
    normalized_email = normalize_email(email)
    password_hash = hash_password(password)
    connection = cursor = None
    try:
        connection = mysql.connector.connect(**db_config)
        cursor = connection.cursor(dictionary=True)
        cursor.execute("SELECT id FROM users WHERE email = %s", (normalized_email,))
        existing = cursor.fetchone()
        if existing:
            cursor.execute(
                "UPDATE users SET full_name=%s, password_hash=%s, role=%s, is_active=1 WHERE id=%s",
                (name, password_hash, ROLE_ADMIN, existing["id"]),
            )
            user_id = existing["id"]
        else:
            cursor.execute(
                "INSERT INTO users (full_name, email, password_hash, role) VALUES (%s, %s, %s, %s)",
                (name, normalized_email, password_hash, ROLE_ADMIN),
            )
            user_id = cursor.lastrowid
        connection.commit()
        return {"id": int(user_id), "name": name, "email": normalized_email, "role": "admin"}
    finally:
        if cursor:
            cursor.close()
        if connection:
            connection.close()

"""Additive business workspace for BobSave.

This module deliberately keeps company data separate from individual devices,
subscriptions, and their existing ownership rules.
"""
import hashlib
import json
import os
import math
import re
import secrets
import threading
from datetime import datetime, timedelta, timezone
from functools import wraps
from urllib.parse import quote, urlsplit

import psycopg2
from psycopg2.extras import RealDictCursor
from flask import Blueprint, abort, current_app, jsonify, redirect, render_template, request, session, url_for

from business_automation import emit_business_event

business_bp = Blueprint("business", __name__)
ROLES = {"administrator", "fleet_manager", "employee", "viewer"}
_schema_ready = False
_schema_lock = threading.Lock()
MANAGEMENT_ROLES = {"owner", "administrator"}
FLEET_ROLES = {"owner", "administrator", "fleet_manager"}
_EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$")


def _connect():
    return psycopg2.connect(
        host=os.getenv("PGHOST"),
        database=os.getenv("PGDATABASE"),
        user=os.getenv("PGUSER"),
        password=os.getenv("PGPASSWORD"),
        port=os.getenv("PGPORT", 5432),
    )


def ensure_business_schema():
    """Create only additive business tables; never alter individual tables."""
    conn = _connect()
    try:
        with conn:
            with conn.cursor() as cur:
                cur.execute("SELECT pg_advisory_xact_lock(731905241)")
                cur.execute("""
                    CREATE TABLE IF NOT EXISTS business_accounts (
                        id BIGSERIAL PRIMARY KEY,
                        name VARCHAR(160) NOT NULL,
                        registration_number VARCHAR(100),
                        owner_user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
                        status VARCHAR(20) NOT NULL DEFAULT 'active'
                            CHECK (status IN ('active', 'suspended', 'closed')),
                        created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
                        updated_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
                    )
                """)
                cur.execute("""
                    CREATE TABLE IF NOT EXISTS business_members (
                        id BIGSERIAL PRIMARY KEY,
                        business_id BIGINT NOT NULL REFERENCES business_accounts(id) ON DELETE CASCADE,
                        user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                        role VARCHAR(30) NOT NULL
                            CHECK (role IN ('owner', 'administrator', 'fleet_manager', 'employee', 'viewer')),
                        status VARCHAR(20) NOT NULL DEFAULT 'active'
                            CHECK (status IN ('active', 'revoked')),
                        invited_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
                        created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
                        UNIQUE (business_id, user_id)
                    )
                """)
                cur.execute("""
                    CREATE TABLE IF NOT EXISTS business_invitations (
                        id BIGSERIAL PRIMARY KEY,
                        business_id BIGINT NOT NULL REFERENCES business_accounts(id) ON DELETE CASCADE,
                        email VARCHAR(255) NOT NULL,
                        role VARCHAR(30) NOT NULL
                            CHECK (role IN ('administrator', 'fleet_manager', 'employee', 'viewer')),
                        token_hash CHAR(64) NOT NULL UNIQUE,
                        invited_by INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                        expires_at TIMESTAMPTZ NOT NULL,
                        accepted_at TIMESTAMPTZ,
                        revoked_at TIMESTAMPTZ,
                        created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
                    )
                """)
                cur.execute("""
                    CREATE UNIQUE INDEX IF NOT EXISTS uq_business_pending_invitation
                    ON business_invitations (business_id, LOWER(email))
                    WHERE accepted_at IS NULL AND revoked_at IS NULL
                """)
                cur.execute("""
                    CREATE INDEX IF NOT EXISTS ix_business_invitation_expiry
                    ON business_invitations (expires_at)
                """)
                cur.execute("""
                    CREATE TABLE IF NOT EXISTS business_vehicles (
                        id BIGSERIAL PRIMARY KEY,
                        business_id BIGINT NOT NULL REFERENCES business_accounts(id) ON DELETE CASCADE,
                        registration_number VARCHAR(40) NOT NULL,
                        make VARCHAR(80),
                        model VARCHAR(80),
                        status VARCHAR(20) NOT NULL DEFAULT 'active'
                            CHECK (status IN ('active', 'maintenance', 'inactive')),
                        created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
                        updated_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
                    )
                """)
                cur.execute("""
                    CREATE UNIQUE INDEX IF NOT EXISTS uq_business_vehicle_registration
                    ON business_vehicles (business_id, UPPER(registration_number))
                """)
                cur.execute("""
                    CREATE TABLE IF NOT EXISTS business_devices (
                        id BIGSERIAL PRIMARY KEY,
                        business_id BIGINT NOT NULL REFERENCES business_accounts(id) ON DELETE CASCADE,
                        vehicle_id BIGINT REFERENCES business_vehicles(id) ON DELETE SET NULL,
                        assigned_member_id BIGINT REFERENCES business_members(id) ON DELETE SET NULL,
                        device_name VARCHAR(120) NOT NULL,
                        imei VARCHAR(32),
                        status VARCHAR(20) NOT NULL DEFAULT 'active'
                            CHECK (status IN ('active', 'inactive', 'lost', 'maintenance')),
                        created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
                        updated_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
                    )
                """)
                cur.execute("""
                    CREATE UNIQUE INDEX IF NOT EXISTS uq_business_device_imei
                    ON business_devices (business_id, imei) WHERE imei IS NOT NULL
                """)
                cur.execute("""
                    ALTER TABLE business_devices
                    ADD COLUMN IF NOT EXISTS api_token_hash CHAR(64),
                    ADD COLUMN IF NOT EXISTS token_issued_at TIMESTAMPTZ
                """)
                cur.execute("""
                    CREATE TABLE IF NOT EXISTS business_device_locations (
                        id BIGSERIAL PRIMARY KEY,
                        business_device_id BIGINT NOT NULL REFERENCES business_devices(id) ON DELETE CASCADE,
                        latitude DOUBLE PRECISION NOT NULL CHECK (latitude BETWEEN -90 AND 90),
                        longitude DOUBLE PRECISION NOT NULL CHECK (longitude BETWEEN -180 AND 180),
                        source VARCHAR(40),
                        recorded_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
                    )
                """)
                cur.execute("""
                    ALTER TABLE business_device_locations
                    ADD COLUMN IF NOT EXISTS accuracy_m DOUBLE PRECISION,
                    ADD COLUMN IF NOT EXISTS speed_kph DOUBLE PRECISION,
                    ADD COLUMN IF NOT EXISTS heading_deg DOUBLE PRECISION,
                    ADD COLUMN IF NOT EXISTS received_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
                """)
                cur.execute("""
                    CREATE INDEX IF NOT EXISTS ix_business_device_locations_latest
                    ON business_device_locations (business_device_id, recorded_at DESC)
                """)
                cur.execute("""
                    CREATE TABLE IF NOT EXISTS business_audit_logs (
                        id BIGSERIAL PRIMARY KEY,
                        business_id BIGINT NOT NULL REFERENCES business_accounts(id) ON DELETE CASCADE,
                        actor_user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
                        action VARCHAR(80) NOT NULL,
                        target_type VARCHAR(40),
                        target_id VARCHAR(80),
                        details JSONB NOT NULL DEFAULT '{}'::jsonb,
                        created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
                    )
                """)
                cur.execute("""
                    CREATE INDEX IF NOT EXISTS ix_business_audit_recent
                    ON business_audit_logs (business_id, created_at DESC)
                """)
    finally:
        conn.close()


def _current_user(cur):
    user_id = session.get("user_id")
    if not user_id:
        return None
    cur.execute("SELECT id, email FROM users WHERE id = %s", (user_id,))
    return cur.fetchone()


def _json_error(message, status):
    return jsonify({"success": False, "error": message}), status


def _require_member(cur, business_id, user_id, roles=None):
    cur.execute("""
        SELECT m.id, m.business_id, m.user_id, m.role, m.status,
               b.name AS business_name, b.status AS business_status
        FROM business_members m
        JOIN business_accounts b ON b.id = m.business_id
        WHERE m.business_id = %s AND m.user_id = %s
          AND m.status = 'active' AND b.status = 'active'
    """, (business_id, user_id))
    member = cur.fetchone()
    if not member or (roles and member["role"] not in roles):
        return None
    return member


def _audit(cur, business_id, actor_id, action, target_type=None, target_id=None, details=None):
    cur.execute("""
        INSERT INTO business_audit_logs
            (business_id, actor_user_id, action, target_type, target_id, details)
        VALUES (%s, %s, %s, %s, %s, %s::jsonb)
    """, (business_id, actor_id, action, target_type, str(target_id) if target_id is not None else None,
          __import__("json").dumps(details or {})))


def _business_endpoint(fn):
    @wraps(fn)
    def wrapped(*args, **kwargs):
        global _schema_ready
        try:
            if not session.get("user_id"):
                return _json_error("Authentication required.", 401)
            if request.method in {"POST", "PUT", "PATCH", "DELETE"}:
                origin = request.headers.get("Origin")
                expected = urlsplit(request.host_url)
                supplied = urlsplit(origin or "")
                if not origin or supplied.netloc.lower() != expected.netloc.lower():
                    return _json_error("Cross-origin request rejected.", 403)
            if not _schema_ready:
                with _schema_lock:
                    if not _schema_ready:
                        ensure_business_schema()
                        _schema_ready = True
            return fn(*args, **kwargs)
        except psycopg2.Error:
            current_app.logger.exception("Business database operation failed")
            return _json_error("Business service is temporarily unavailable.", 503)
        except Exception:
            current_app.logger.exception("Business request failed")
            return _json_error("Unable to complete the business request.", 500)
    return wrapped


@business_bp.get("/for-business")
def business_home():
    if not session.get("user_id"):
        destination = "/for-business"
        token = request.args.get("invite", "")
        if token and len(token) <= 200:
            destination += "?invite=" + quote(token)
        return redirect("/signin?next=" + quote(destination, safe=""))
    return render_template("business.html")


@business_bp.get("/api/businesses")
@_business_endpoint
def list_businesses():
    conn = _connect()
    try:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            user = _current_user(cur)
            if not user:
                return _json_error("Authentication required.", 401)
            cur.execute("""
                SELECT b.id, b.name, b.registration_number, b.status, m.role,
                       m.created_at AS joined_at
                FROM business_members m
                JOIN business_accounts b ON b.id = m.business_id
                WHERE m.user_id = %s AND m.status = 'active' AND b.status = 'active'
                ORDER BY b.name
            """, (user["id"],))
            return jsonify({"businesses": cur.fetchall()})
    finally:
        conn.close()


@business_bp.post("/api/businesses")
@_business_endpoint
def create_business():
    data = request.get_json(silent=True) or {}
    name = str(data.get("name", "")).strip()
    registration = str(data.get("registration_number", "")).strip() or None
    if not name or len(name) > 160:
        return _json_error("Company name is required (maximum 160 characters).", 400)
    if registration and len(registration) > 100:
        return _json_error("Registration number is too long.", 400)
    conn = _connect()
    try:
        with conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                user = _current_user(cur)
                if not user:
                    return _json_error("Authentication required.", 401)
                cur.execute("""
                    INSERT INTO business_accounts (name, registration_number, owner_user_id)
                    VALUES (%s, %s, %s) RETURNING id, name, registration_number, status, created_at
                """, (name, registration, user["id"]))
                business = cur.fetchone()
                cur.execute("""
                    INSERT INTO business_members (business_id, user_id, role, invited_by)
                    VALUES (%s, %s, 'owner', %s)
                """, (business["id"], user["id"], user["id"]))
                _audit(cur, business["id"], user["id"], "business.created", "business", business["id"])
                business["role"] = "owner"
                return jsonify({"business": business}), 201
    finally:
        conn.close()


@business_bp.get("/api/businesses/<int:business_id>")
@_business_endpoint
def business_overview(business_id):
    conn = _connect()
    try:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            user = _current_user(cur)
            if not user:
                return _json_error("Authentication required.", 401)
            member = _require_member(cur, business_id, user["id"])
            if not member:
                return _json_error("Business not found or access denied.", 404)
            cur.execute("SELECT COUNT(*) AS total FROM business_members WHERE business_id = %s AND status = 'active'", (business_id,))
            employees = cur.fetchone()["total"]
            cur.execute("SELECT COUNT(*) AS total FROM business_vehicles WHERE business_id = %s", (business_id,))
            vehicles = cur.fetchone()["total"]
            cur.execute("SELECT COUNT(*) AS total FROM business_devices WHERE business_id = %s", (business_id,))
            devices = cur.fetchone()["total"]
            return jsonify({"business": {
                "id": business_id, "name": member["business_name"], "role": member["role"],
                "employees": employees, "vehicles": vehicles, "devices": devices
            }})
    finally:
        conn.close()


@business_bp.post("/api/businesses/<int:business_id>/invitations")
@_business_endpoint
def create_invitation(business_id):
    data = request.get_json(silent=True) or {}
    email = str(data.get("email", "")).strip().lower()
    role = str(data.get("role", "employee")).strip().lower()
    if not _EMAIL_RE.fullmatch(email) or len(email) > 255:
        return _json_error("Enter a valid employee email address.", 400)
    if role not in ROLES:
        return _json_error("Select a valid employee role.", 400)
    raw_token = secrets.token_urlsafe(32)
    token_hash = hashlib.sha256(raw_token.encode("utf-8")).hexdigest()
    conn = _connect()
    try:
        with conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                user = _current_user(cur)
                if not user:
                    return _json_error("Authentication required.", 401)
                member = _require_member(cur, business_id, user["id"], MANAGEMENT_ROLES)
                if not member:
                    return _json_error("You do not have permission to invite employees.", 403)
                cur.execute("""
                    UPDATE business_invitations SET revoked_at = CURRENT_TIMESTAMP
                    WHERE business_id = %s AND LOWER(email) = %s
                      AND accepted_at IS NULL AND revoked_at IS NULL AND expires_at <= CURRENT_TIMESTAMP
                """, (business_id, email))
                cur.execute("""
                    SELECT id FROM business_members m JOIN users u ON u.id = m.user_id
                    WHERE m.business_id = %s AND LOWER(u.email) = %s AND m.status = 'active'
                """, (business_id, email))
                if cur.fetchone():
                    return _json_error("This person is already a member of the company.", 409)
                cur.execute("""
                    INSERT INTO business_invitations
                        (business_id, email, role, token_hash, invited_by, expires_at)
                    VALUES (%s, %s, %s, %s, %s, CURRENT_TIMESTAMP + INTERVAL '7 days')
                    RETURNING id, email, role, expires_at
                """, (business_id, email, role, token_hash, user["id"]))
                invitation = cur.fetchone()
                _audit(cur, business_id, user["id"], "invitation.created", "invitation", invitation["id"],
                       {"email": email, "role": role})
                public_base = os.getenv("BOBSAVE_PUBLIC_URL", "").strip().rstrip("/")
                if not public_base:
                    host = request.host
                    scheme = "http" if host.startswith(("localhost", "127.0.0.1")) else "https"
                    public_base = scheme + "://" + host
                invitation_url = public_base + "/for-business?invite=" + quote(raw_token)
                return jsonify({
                    "invitation": invitation,
                    "invitation_url": invitation_url,
                    "delivery": "copy_link",
                    "notice": "Share this link with the invited employee. It is shown only once; email delivery is not configured."
                }), 201
    except psycopg2.errors.UniqueViolation:
        return _json_error("A pending invitation already exists for this email.", 409)
    finally:
        conn.close()


@business_bp.get("/api/businesses/<int:business_id>/invitations")
@_business_endpoint
def list_invitations(business_id):
    conn = _connect()
    try:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            user = _current_user(cur)
            if not user:
                return _json_error("Authentication required.", 401)
            if not _require_member(cur, business_id, user["id"], MANAGEMENT_ROLES):
                return _json_error("You do not have permission to view invitations.", 403)
            cur.execute("""
                SELECT id, email, role, expires_at, accepted_at, revoked_at, created_at,
                       CASE WHEN expires_at <= CURRENT_TIMESTAMP AND accepted_at IS NULL
                            THEN TRUE ELSE FALSE END AS expired
                FROM business_invitations
                WHERE business_id = %s ORDER BY created_at DESC LIMIT 100
            """, (business_id,))
            return jsonify({"invitations": cur.fetchall()})
    finally:
        conn.close()


@business_bp.post("/api/business-invitations/accept")
@_business_endpoint
def accept_invitation():
    data = request.get_json(silent=True) or {}
    token = str(data.get("token", "")).strip()
    if len(token) < 32 or len(token) > 200:
        return _json_error("Invalid invitation link.", 400)
    token_hash = hashlib.sha256(token.encode("utf-8")).hexdigest()
    conn = _connect()
    try:
        with conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                user = _current_user(cur)
                if not user:
                    return _json_error("Sign in or create your BobSave account using the invited email first.", 401)
                cur.execute("""
                    SELECT i.*, b.name AS business_name
                    FROM business_invitations i
                    JOIN business_accounts b ON b.id = i.business_id
                    WHERE i.token_hash = %s
                    FOR UPDATE OF i
                """, (token_hash,))
                invitation = cur.fetchone()
                if not invitation or invitation["revoked_at"] or invitation["accepted_at"]:
                    return _json_error("This invitation is invalid, revoked, or already used.", 410)
                if invitation["expires_at"] <= datetime.now(timezone.utc):
                    return _json_error("This invitation has expired. Ask the company administrator to send a new one.", 410)
                if user["email"].strip().lower() != invitation["email"].strip().lower():
                    return _json_error("Sign in with the email address this invitation was sent to.", 403)
                if invitation["role"] not in ROLES:
                    return _json_error("This invitation contains an invalid role.", 400)
                cur.execute("""
                    INSERT INTO business_members (business_id, user_id, role, invited_by)
                    VALUES (%s, %s, %s, %s)
                    ON CONFLICT (business_id, user_id)
                    DO UPDATE SET role = EXCLUDED.role, status = 'active', invited_by = EXCLUDED.invited_by
                    RETURNING id
                """, (invitation["business_id"], user["id"], invitation["role"], invitation["invited_by"]))
                member_id = cur.fetchone()["id"]
                cur.execute("UPDATE business_invitations SET accepted_at = CURRENT_TIMESTAMP WHERE id = %s",
                            (invitation["id"],))
                _audit(cur, invitation["business_id"], user["id"], "invitation.accepted", "membership", member_id,
                       {"email": user["email"], "role": invitation["role"]})
                return jsonify({"success": True, "business_id": invitation["business_id"],
                                "business_name": invitation["business_name"], "role": invitation["role"]})
    finally:
        conn.close()


@business_bp.delete("/api/businesses/<int:business_id>/invitations/<int:invitation_id>")
@_business_endpoint
def revoke_invitation(business_id, invitation_id):
    conn = _connect()
    try:
        with conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                user = _current_user(cur)
                if not user:
                    return _json_error("Authentication required.", 401)
                if not _require_member(cur, business_id, user["id"], MANAGEMENT_ROLES):
                    return _json_error("You do not have permission to revoke invitations.", 403)
                cur.execute("""
                    UPDATE business_invitations SET revoked_at = CURRENT_TIMESTAMP
                    WHERE id = %s AND business_id = %s AND accepted_at IS NULL AND revoked_at IS NULL
                    RETURNING id
                """, (invitation_id, business_id))
                row = cur.fetchone()
                if not row:
                    return _json_error("Pending invitation not found.", 404)
                _audit(cur, business_id, user["id"], "invitation.revoked", "invitation", invitation_id)
                return jsonify({"success": True})
    finally:
        conn.close()


@business_bp.get("/api/businesses/<int:business_id>/members")
@_business_endpoint
def list_members(business_id):
    conn = _connect()
    try:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            user = _current_user(cur)
            if not user:
                return _json_error("Authentication required.", 401)
            if not _require_member(cur, business_id, user["id"]):
                return _json_error("Business not found or access denied.", 404)
            cur.execute("""
                SELECT m.id, m.user_id, u.email, m.role, m.status, m.created_at
                FROM business_members m JOIN users u ON u.id = m.user_id
                WHERE m.business_id = %s AND m.status = 'active'
                ORDER BY CASE m.role WHEN 'owner' THEN 0 WHEN 'administrator' THEN 1 ELSE 2 END, u.email
            """, (business_id,))
            return jsonify({"members": cur.fetchall()})
    finally:
        conn.close()


@business_bp.delete("/api/businesses/<int:business_id>/members/<int:user_id>")
@_business_endpoint
def remove_member(business_id, user_id):
    conn = _connect()
    try:
        with conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                actor = _current_user(cur)
                if not actor:
                    return _json_error("Authentication required.", 401)
                if not _require_member(cur, business_id, actor["id"], MANAGEMENT_ROLES):
                    return _json_error("You do not have permission to manage employees.", 403)
                cur.execute("""
                    UPDATE business_members SET status = 'revoked'
                    WHERE business_id = %s AND user_id = %s AND status = 'active' AND role <> 'owner'
                    RETURNING id, role
                """, (business_id, user_id))
                removed = cur.fetchone()
                if not removed:
                    return _json_error("Employee not found or cannot remove the company owner.", 404)
                _audit(cur, business_id, actor["id"], "member.removed", "membership", removed["id"],
                       {"user_id": user_id, "role": removed["role"]})
                return jsonify({"success": True, "message": "Company access removed. The person's BobSave account is unchanged."})
    finally:
        conn.close()


@business_bp.get("/api/businesses/<int:business_id>/devices")
@_business_endpoint
def list_business_devices(business_id):
    conn = _connect()
    try:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            user = _current_user(cur)
            if not user:
                return _json_error("Authentication required.", 401)
            if not _require_member(cur, business_id, user["id"]):
                return _json_error("Business not found or access denied.", 404)
            cur.execute("""
                SELECT d.id, d.device_name, d.imei, d.status, d.created_at,
                       d.token_issued_at, v.registration_number,
                       u.email AS assigned_email,
                       (SELECT MAX(l.recorded_at) FROM business_device_locations l
                        WHERE l.business_device_id = d.id) AS last_report
                FROM business_devices d
                LEFT JOIN business_vehicles v ON v.id = d.vehicle_id
                LEFT JOIN business_members m ON m.id = d.assigned_member_id
                LEFT JOIN users u ON u.id = m.user_id
                WHERE d.business_id = %s ORDER BY d.created_at DESC
            """, (business_id,))
            return jsonify({"devices": cur.fetchall()})
    finally:
        conn.close()


@business_bp.post("/api/businesses/<int:business_id>/devices")
@_business_endpoint
def add_business_device(business_id):
    data = request.get_json(silent=True) or {}
    device_name = str(data.get("device_name", "")).strip()
    imei = re.sub(r"\s+", "", str(data.get("imei", "")).strip()) or None
    vehicle_id = data.get("vehicle_id")
    assigned_member_id = data.get("assigned_member_id")
    if not device_name or len(device_name) > 120:
        return _json_error("Device name is required (maximum 120 characters).", 400)
    if imei and not re.fullmatch(r"\d{14,16}", imei):
        return _json_error("Enter a valid 14–16 digit IMEI.", 400)
    try:
        vehicle_id = int(vehicle_id) if vehicle_id not in (None, "") else None
        assigned_member_id = int(assigned_member_id) if assigned_member_id not in (None, "") else None
    except (TypeError, ValueError):
        return _json_error("Vehicle or employee selection is invalid.", 400)
    conn = _connect()
    try:
        with conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                user = _current_user(cur)
                if not user:
                    return _json_error("Authentication required.", 401)
                if not _require_member(cur, business_id, user["id"], FLEET_ROLES):
                    return _json_error("You do not have permission to manage business devices.", 403)
                if vehicle_id is not None:
                    cur.execute("SELECT id FROM business_vehicles WHERE id = %s AND business_id = %s",
                                (vehicle_id, business_id))
                    if not cur.fetchone():
                        return _json_error("Selected vehicle does not belong to this company.", 400)
                if assigned_member_id is not None:
                    cur.execute("""
                        SELECT id FROM business_members
                        WHERE id = %s AND business_id = %s AND status = 'active'
                    """, (assigned_member_id, business_id))
                    if not cur.fetchone():
                        return _json_error("Selected employee is not an active member of this company.", 400)
                raw_token = secrets.token_urlsafe(40)
                token_hash = hashlib.sha256(raw_token.encode("utf-8")).hexdigest()
                cur.execute("""
                    INSERT INTO business_devices
                        (business_id, vehicle_id, assigned_member_id, device_name, imei,
                         api_token_hash, token_issued_at)
                    VALUES (%s, %s, %s, %s, %s, %s, CURRENT_TIMESTAMP)
                    RETURNING id, device_name, imei, status, created_at, token_issued_at
                """, (business_id, vehicle_id, assigned_member_id, device_name, imei, token_hash))
                device = cur.fetchone()
                _audit(cur, business_id, user["id"], "device.created", "business_device", device["id"],
                       {"device_name": device_name, "imei": imei, "tracking_token_issued": True})
                return jsonify({
                    "device": device,
                    "tracking_token": raw_token,
                    "token_notice": "Copy this token now. It is shown only once. Store it securely on the GPS device or gateway."
                }), 201
    except psycopg2.errors.UniqueViolation:
        return _json_error("That IMEI is already registered to this company's business devices.", 409)
    finally:
        conn.close()



def _evaluate_business_geofences(cur, business_id, device_id, vehicle_id,
                                 location_id, latitude, longitude, recorded_at):
    """Persist geofence state transitions in the same transaction as the GPS point."""
    cur.execute("""
        SELECT id, name, center_latitude, center_longitude, radius_m
        FROM business_geofences
        WHERE business_id = %s AND status = 'active'
        ORDER BY id
    """, (business_id,))
    fences = cur.fetchall()
    earth_radius_m = 6371000.0
    lat1 = math.radians(latitude)
    for fence in fences:
        lat2 = math.radians(float(fence["center_latitude"]))
        delta_lat = lat2 - lat1
        delta_lon = math.radians(float(fence["center_longitude"]) - longitude)
        haversine = (math.sin(delta_lat / 2) ** 2
                     + math.cos(lat1) * math.cos(lat2) * math.sin(delta_lon / 2) ** 2)
        distance_m = earth_radius_m * 2 * math.asin(min(1.0, math.sqrt(haversine)))
        is_inside = distance_m <= int(fence["radius_m"])

        cur.execute("""
            SELECT is_inside, last_recorded_at
            FROM business_geofence_device_state
            WHERE business_id = %s AND geofence_id = %s AND business_device_id = %s
            FOR UPDATE
        """, (business_id, fence["id"], device_id))
        state = cur.fetchone()
        if state and recorded_at <= state["last_recorded_at"]:
            # Out-of-order/replayed GPS points must not rewind the current state.
            continue

        previous_inside = bool(state["is_inside"]) if state else False
        if state:
            cur.execute("""
                UPDATE business_geofence_device_state
                SET is_inside = %s, last_recorded_at = %s, last_location_id = %s,
                    updated_at = CURRENT_TIMESTAMP
                WHERE business_id = %s AND geofence_id = %s AND business_device_id = %s
            """, (is_inside, recorded_at, location_id, business_id, fence["id"], device_id))
        else:
            cur.execute("""
                INSERT INTO business_geofence_device_state
                    (business_id, geofence_id, business_device_id, is_inside,
                     last_recorded_at, last_location_id)
                VALUES (%s, %s, %s, %s, %s, %s)
            """, (business_id, fence["id"], device_id, is_inside, recorded_at, location_id))

        if previous_inside != is_inside:
            event_type = "geofence.entered" if is_inside else "geofence.exited"
            cur.execute("""
                INSERT INTO business_tracking_events
                    (business_id, geofence_id, business_device_id, vehicle_id,
                     event_type, occurred_at, location_id, details)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s::jsonb)
                RETURNING id
            """, (business_id, fence["id"], device_id, vehicle_id, event_type,
                  recorded_at, location_id, json.dumps({
                      "geofence_name": fence["name"],
                      "radius_m": int(fence["radius_m"]),
                      "distance_from_center_m": round(distance_m, 2),
                      "latitude": latitude,
                      "longitude": longitude
                  })))
            event_id = cur.fetchone()["id"]
            emit_business_event(cur, business_id, event_type,
                                "Geofence entered" if is_inside else "Geofence exited",
                                f"A business device {'entered' if is_inside else 'exited'} {fence['name']}.",
                                "geofence", fence["id"], f"tracking-event:{event_id}")


def _evaluate_business_speed_alert(cur, business_id, device_id, vehicle_id,
                                   location_id, speed_kph, recorded_at):
    """Create rate-limited overspeed events when the business enables a threshold."""
    if speed_kph is None:
        return
    cur.execute("""
        SELECT speed_limit_kph, overspeed_cooldown_seconds
        FROM business_tracking_settings
        WHERE business_id = %s
    """, (business_id,))
    settings = cur.fetchone()
    if not settings or settings["speed_limit_kph"] is None:
        return
    speed_limit = float(settings["speed_limit_kph"])
    if speed_kph <= speed_limit:
        return
    cur.execute("""
        SELECT occurred_at FROM business_tracking_events
        WHERE business_id = %s AND business_device_id = %s
          AND event_type = 'tracking.overspeed'
        ORDER BY occurred_at DESC, id DESC LIMIT 1
    """, (business_id, device_id))
    previous = cur.fetchone()
    cooldown = int(settings["overspeed_cooldown_seconds"])
    if previous:
        elapsed = (recorded_at - previous["occurred_at"]).total_seconds()
        if elapsed <= 0 or elapsed < cooldown:
            return
    cur.execute("""
        INSERT INTO business_tracking_events
            (business_id, geofence_id, business_device_id, vehicle_id,
             event_type, occurred_at, location_id, details)
        VALUES (%s, NULL, %s, %s, 'tracking.overspeed', %s, %s, %s::jsonb)
        RETURNING id
    """, (business_id, device_id, vehicle_id, recorded_at, location_id,
          json.dumps({"speed_kph": round(float(speed_kph), 2),
                      "speed_limit_kph": speed_limit,
                      "cooldown_seconds": cooldown})))
    event_id = cur.fetchone()["id"]
    emit_business_event(cur, business_id, "tracking.overspeed",
                        "Overspeed event", "A business device exceeded the configured speed limit.",
                        "device", device_id, f"tracking-event:{event_id}")


def _ensure_schema_for_telemetry():
    global _schema_ready
    if not _schema_ready:
        with _schema_lock:
            if not _schema_ready:
                ensure_business_schema()
                _schema_ready = True


@business_bp.post("/api/business-device-telemetry/<int:device_id>/location")
def ingest_business_location(device_id):
    """Accept GPS telemetry from a business device using its per-device bearer token."""
    try:
        _ensure_schema_for_telemetry()
        auth = request.headers.get("Authorization", "")
        if not auth.startswith("Bearer "):
            return _json_error("Device authorization required.", 401)
        raw_token = auth[7:].strip()
        if len(raw_token) < 40 or len(raw_token) > 160:
            return _json_error("Invalid device authorization.", 401)
        token_hash = hashlib.sha256(raw_token.encode("utf-8")).hexdigest()
        data = request.get_json(silent=True) or {}
        try:
            latitude = float(data.get("latitude"))
            longitude = float(data.get("longitude"))
        except (TypeError, ValueError):
            return _json_error("Latitude and longitude must be numeric.", 400)
        if not (-90 <= latitude <= 90 and -180 <= longitude <= 180):
            return _json_error("GPS coordinates are outside valid ranges.", 400)
        source = str(data.get("source", "gps")).strip().lower()[:40] or "gps"
        try:
            recorded_at = datetime.fromisoformat(
                str(data.get("recorded_at", "")).replace("Z", "+00:00")
            ) if data.get("recorded_at") else datetime.now(timezone.utc)
        except ValueError:
            return _json_error("recorded_at must be an ISO-8601 timestamp.", 400)
        if recorded_at.tzinfo is None:
            return _json_error("recorded_at must include a timezone.", 400)
        recorded_at = recorded_at.astimezone(timezone.utc)
        now = datetime.now(timezone.utc)
        if recorded_at > now + timedelta(minutes=5):
            return _json_error("Location timestamp is too far in the future.", 400)
        if recorded_at < now - timedelta(days=30):
            return _json_error("Location timestamp is older than the accepted 30-day window.", 400)
        def optional_number(key, low, high):
            value = data.get(key)
            if value in (None, ""):
                return None
            try:
                number = float(value)
            except (TypeError, ValueError):
                raise ValueError(key)
            if not (low <= number <= high):
                raise ValueError(key)
            return number
        try:
            accuracy = optional_number("accuracy_m", 0, 10000)
            speed = optional_number("speed_kph", 0, 350)
            heading = optional_number("heading_deg", 0, 360)
        except ValueError as exc:
            return _json_error("Invalid optional telemetry field: " + str(exc), 400)
        conn = _connect()
        try:
            with conn:
                with conn.cursor(cursor_factory=RealDictCursor) as cur:
                    cur.execute("""
                        SELECT d.id, d.business_id, d.vehicle_id
                        FROM business_devices d
                        JOIN business_accounts b ON b.id = d.business_id
                        WHERE d.id = %s AND d.api_token_hash = %s
                          AND d.status = 'active' AND b.status = 'active'
                        FOR UPDATE OF d
                    """, (device_id, token_hash))
                    device = cur.fetchone()
                    if not device:
                        return _json_error("Invalid, revoked, or inactive device credential.", 401)
                    cur.execute("""
                        SELECT received_at FROM business_device_locations
                        WHERE business_device_id = %s
                        ORDER BY received_at DESC, id DESC LIMIT 1
                    """, (device_id,))
                    previous_report = cur.fetchone()
                    if previous_report and (now - previous_report["received_at"]).total_seconds() < 1:
                        return _json_error("Location updates are limited to one per second per device.", 429)
                    cur.execute("""
                        INSERT INTO business_device_locations
                            (business_device_id, latitude, longitude, source, recorded_at,
                             accuracy_m, speed_kph, heading_deg)
                        VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                        RETURNING id, recorded_at
                    """, (device_id, latitude, longitude, source, recorded_at,
                          accuracy, speed, heading))
                    saved = cur.fetchone()
                    _evaluate_business_geofences(
                        cur, device["business_id"], device_id, device.get("vehicle_id"),
                        saved["id"], latitude, longitude, recorded_at
                    )
                    _evaluate_business_speed_alert(
                        cur, device["business_id"], device_id, device.get("vehicle_id"),
                        saved["id"], speed, recorded_at
                    )
                    cur.execute("""
                        UPDATE business_devices SET updated_at = CURRENT_TIMESTAMP
                        WHERE id = %s
                    """, (device_id,))
                    return jsonify({"success": True, "location_id": saved["id"],
                                    "recorded_at": saved["recorded_at"].isoformat()}), 201
        finally:
            conn.close()
    except psycopg2.Error:
        current_app.logger.exception("Business telemetry database operation failed")
        return _json_error("Telemetry service is temporarily unavailable.", 503)
    except Exception:
        current_app.logger.exception("Business telemetry request failed")
        return _json_error("Unable to process location update.", 500)


@business_bp.post("/api/businesses/<int:business_id>/devices/<int:device_id>/tracking-token")
@_business_endpoint
def rotate_business_device_token(business_id, device_id):
    conn = _connect()
    try:
        with conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                user = _current_user(cur)
                if not user:
                    return _json_error("Authentication required.", 401)
                if not _require_member(cur, business_id, user["id"], FLEET_ROLES):
                    return _json_error("You do not have permission to manage tracking credentials.", 403)
                raw_token = secrets.token_urlsafe(40)
                token_hash = hashlib.sha256(raw_token.encode("utf-8")).hexdigest()
                cur.execute("""
                    UPDATE business_devices
                    SET api_token_hash = %s, token_issued_at = CURRENT_TIMESTAMP
                    WHERE id = %s AND business_id = %s
                    RETURNING id, device_name
                """, (token_hash, device_id, business_id))
                device = cur.fetchone()
                if not device:
                    return _json_error("Business device not found.", 404)
                _audit(cur, business_id, user["id"], "device.tracking_token_rotated",
                       "business_device", device_id, {"device_name": device["device_name"]})
                return jsonify({"tracking_token": raw_token,
                                "token_notice": "The previous token has been revoked. Copy this new token now; it is shown only once."})
    finally:
        conn.close()


@business_bp.get("/api/businesses/<int:business_id>/locations")
@_business_endpoint
def business_location_history(business_id):
    try:
        limit = min(max(int(request.args.get("limit", "200")), 1), 1000)
    except ValueError:
        return _json_error("limit must be a number between 1 and 1000.", 400)
    device_id = request.args.get("device_id")
    try:
        device_id = int(device_id) if device_id else None
    except ValueError:
        return _json_error("Invalid device ID.", 400)
    conn = _connect()
    try:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            user = _current_user(cur)
            if not user:
                return _json_error("Authentication required.", 401)
            if not _require_member(cur, business_id, user["id"]):
                return _json_error("Business not found or access denied.", 404)
            params = [business_id]
            device_filter = ""
            if device_id is not None:
                device_filter = " AND d.id = %s"
                params.append(device_id)
            cur.execute("""
                SELECT d.id AS device_id, d.device_name, d.imei,
                       v.registration_number,
                       latest.latitude, latest.longitude, latest.recorded_at,
                       latest.accuracy_m, latest.speed_kph, latest.heading_deg,
                       latest.source
                FROM business_devices d
                LEFT JOIN business_vehicles v ON v.id = d.vehicle_id
                LEFT JOIN LATERAL (
                    SELECT latitude, longitude, recorded_at, accuracy_m,
                           speed_kph, heading_deg, source
                    FROM business_device_locations
                    WHERE business_device_id = d.id
                    ORDER BY recorded_at DESC, id DESC LIMIT 1
                ) latest ON TRUE
                WHERE d.business_id = %s AND d.status = 'active' """ + device_filter + """
                ORDER BY latest.recorded_at DESC NULLS LAST, d.device_name
            """, tuple(params))
            latest = cur.fetchall()
            params = [business_id]
            if device_id is not None:
                params.append(device_id)
            cur.execute("""
                SELECT l.id, l.business_device_id AS device_id, d.device_name,
                       v.registration_number, l.latitude, l.longitude, l.source,
                       l.recorded_at, l.received_at, l.accuracy_m, l.speed_kph, l.heading_deg
                FROM business_device_locations l
                JOIN business_devices d ON d.id = l.business_device_id
                LEFT JOIN business_vehicles v ON v.id = d.vehicle_id
                WHERE d.business_id = %s """ + (" AND d.id = %s" if device_id is not None else "") + """
                ORDER BY l.recorded_at DESC, l.id DESC LIMIT %s
            """, tuple(params + [limit]))
            history = cur.fetchall()
            return jsonify({"latest": latest, "history": history})
    finally:
        conn.close()


@business_bp.get("/api/businesses/<int:business_id>/vehicles")
@_business_endpoint
def list_vehicles(business_id):
    conn = _connect()
    try:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            user = _current_user(cur)
            if not user:
                return _json_error("Authentication required.", 401)
            if not _require_member(cur, business_id, user["id"]):
                return _json_error("Business not found or access denied.", 404)
            cur.execute("""
                SELECT id, registration_number, make, model, status, created_at
                FROM business_vehicles WHERE business_id = %s ORDER BY registration_number
            """, (business_id,))
            return jsonify({"vehicles": cur.fetchall()})
    finally:
        conn.close()


@business_bp.post("/api/businesses/<int:business_id>/vehicles")
@_business_endpoint
def add_vehicle(business_id):
    data = request.get_json(silent=True) or {}
    registration = str(data.get("registration_number", "")).strip().upper()
    make = str(data.get("make", "")).strip() or None
    model = str(data.get("model", "")).strip() or None
    if not registration or len(registration) > 40:
        return _json_error("Enter a valid vehicle registration number.", 400)
    if (make and len(make) > 80) or (model and len(model) > 80):
        return _json_error("Vehicle make and model must be 80 characters or fewer.", 400)
    conn = _connect()
    try:
        with conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                user = _current_user(cur)
                if not user:
                    return _json_error("Authentication required.", 401)
                if not _require_member(cur, business_id, user["id"], FLEET_ROLES):
                    return _json_error("You do not have permission to manage fleet vehicles.", 403)
                cur.execute("""
                    INSERT INTO business_vehicles (business_id, registration_number, make, model)
                    VALUES (%s, %s, %s, %s)
                    RETURNING id, registration_number, make, model, status, created_at
                """, (business_id, registration, make, model))
                vehicle = cur.fetchone()
                _audit(cur, business_id, user["id"], "vehicle.created", "vehicle", vehicle["id"],
                       {"registration_number": registration})
                return jsonify({"vehicle": vehicle}), 201
    except psycopg2.errors.UniqueViolation:
        return _json_error("That registration number is already registered to this company.", 409)
    finally:
        conn.close()

"""Business fleet operations endpoints added without changing legacy business routes."""
import os
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
import re
from functools import wraps
from urllib.parse import urlsplit

import psycopg2
from flask import Blueprint, current_app, jsonify, request, session
from business_automation import emit_business_event
from psycopg2.extras import RealDictCursor

business_ops_bp = Blueprint("business_ops", __name__)
FLEET_ROLES = {"owner", "administrator", "fleet_manager"}
MANAGEMENT_ROLES = {"owner", "administrator"}
DRIVER_STATUSES = {"active", "inactive", "suspended"}
VEHICLE_STATUSES = {"active", "maintenance", "inactive"}
DEVICE_STATUSES = {"active", "inactive", "lost", "maintenance"}


def _connect():
    return psycopg2.connect(
        host=os.getenv("PGHOST"),
        database=os.getenv("PGDATABASE"),
        user=os.getenv("PGUSER"),
        password=os.getenv("PGPASSWORD"),
        port=os.getenv("PGPORT", "5432"),
    )


def _error(message, status):
    return jsonify({"success": False, "error": message}), status


def _endpoint(fn):
    @wraps(fn)
    def wrapped(*args, **kwargs):
        if not session.get("user_id"):
            return _error("Authentication required.", 401)
        if request.method in {"POST", "PUT", "PATCH", "DELETE"}:
            origin = request.headers.get("Origin")
            expected = urlsplit(request.host_url)
            supplied = urlsplit(origin or "")
            if not origin or supplied.netloc.lower() != expected.netloc.lower():
                return _error("Cross-origin request rejected.", 403)
        try:
            return fn(*args, **kwargs)
        except psycopg2.errors.UniqueViolation:
            return _error("A record with those details already exists.", 409)
        except psycopg2.errors.ForeignKeyViolation:
            return _error("A selected record is not available in this business.", 400)
        except psycopg2.Error:
            current_app.logger.exception("Business fleet database operation failed")
            return _error("Business service is temporarily unavailable.", 503)
        except Exception:
            current_app.logger.exception("Business fleet request failed")
            return _error("Unable to complete the request.", 500)
    return wrapped


def _actor(cur, business_id, roles=None):
    user_id = session.get("user_id")
    if not user_id:
        return None
    cur.execute("""
        SELECT u.id, m.id AS member_id, m.role
        FROM users u
        JOIN business_members m ON m.user_id = u.id
        JOIN business_accounts b ON b.id = m.business_id
        WHERE u.id = %s AND m.business_id = %s
          AND m.status = 'active' AND b.status = 'active'
    """, (user_id, business_id))
    actor = cur.fetchone()
    if not actor or (roles and actor["role"] not in roles):
        return None
    return actor


def _audit(cur, business_id, actor_id, action, target_type, target_id, details=None):
    import json
    cur.execute("""
        INSERT INTO business_audit_logs
            (business_id, actor_user_id, action, target_type, target_id, details)
        VALUES (%s, %s, %s, %s, %s, %s::jsonb)
    """, (business_id, actor_id, action, target_type, str(target_id), json.dumps(details or {})))


def _json_body():
    return request.get_json(silent=True) or {}


@business_ops_bp.get("/api/businesses/<int:business_id>/activity")
@_endpoint
def list_business_activity(business_id):
    try:
        limit = min(max(int(request.args.get("limit", "50")), 1), 100)
    except (TypeError, ValueError):
        return _error("Activity limit must be a number between 1 and 100.", 400)
    conn = _connect()
    try:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            if not _actor(cur, business_id):
                return _error("Business not found or access denied.", 404)
            cur.execute("""
                SELECT a.id, a.action, a.target_type, a.target_id, a.details,
                       a.created_at, u.email AS actor_email
                FROM business_audit_logs a
                LEFT JOIN users u ON u.id = a.actor_user_id
                WHERE a.business_id = %s
                ORDER BY a.created_at DESC, a.id DESC
                LIMIT %s
            """, (business_id, limit))
            return jsonify({"activity": cur.fetchall()})
    finally:
        conn.close()


@business_ops_bp.get("/api/businesses/<int:business_id>/drivers")
@_endpoint
def list_drivers(business_id):
    conn = _connect()
    try:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            actor = _actor(cur, business_id)
            if not actor:
                return _error("Business not found or access denied.", 404)
            cur.execute("""
                SELECT d.id, d.full_name, d.phone,
                       CASE WHEN %s IN ('owner', 'administrator', 'fleet_manager') THEN d.license_number ELSE NULL END AS license_number,
                       CASE WHEN %s IN ('owner', 'administrator', 'fleet_manager') THEN d.license_expiry ELSE NULL END AS license_expiry,
                       d.status, d.member_id, u.email AS member_email,
                       d.created_at, d.updated_at
                FROM business_drivers d
                LEFT JOIN business_members m ON m.id = d.member_id
                LEFT JOIN users u ON u.id = m.user_id
                WHERE d.business_id = %s ORDER BY d.full_name
            """, (actor["role"], actor["role"], business_id))
            return jsonify({"drivers": cur.fetchall()})
    finally:
        conn.close()


@business_ops_bp.post("/api/businesses/<int:business_id>/drivers")
@_endpoint
def create_driver(business_id):
    data = _json_body()
    name = str(data.get("full_name", "")).strip()
    phone = str(data.get("phone", "")).strip() or None
    license_number = str(data.get("license_number", "")).strip().upper() or None
    expiry_value = data.get("license_expiry") or None
    member_id = data.get("member_id")
    if not name or len(name) > 160:
        return _error("Driver name is required (maximum 160 characters).", 400)
    if phone and len(phone) > 40:
        return _error("Phone number is too long.", 400)
    if license_number and len(license_number) > 80:
        return _error("Licence number is too long.", 400)
    if expiry_value:
        try:
            expiry_value = date.fromisoformat(str(expiry_value))
        except ValueError:
            return _error("Licence expiry must use YYYY-MM-DD.", 400)
    try:
        member_id = int(member_id) if member_id not in (None, "") else None
    except (TypeError, ValueError):
        return _error("Member selection is invalid.", 400)
    conn = _connect()
    try:
        with conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                actor = _actor(cur, business_id, FLEET_ROLES)
                if not actor:
                    return _error("You do not have permission to manage drivers.", 403)
                if member_id is not None:
                    cur.execute("""
                        SELECT id FROM business_members
                        WHERE id = %s AND business_id = %s AND status = 'active'
                    """, (member_id, business_id))
                    if not cur.fetchone():
                        return _error("Selected employee is not an active member of this company.", 400)
                cur.execute("""
                    INSERT INTO business_drivers
                        (business_id, member_id, full_name, phone, license_number, license_expiry)
                    VALUES (%s, %s, %s, %s, %s, %s)
                    RETURNING id, full_name, phone, license_number, license_expiry, status,
                              member_id, created_at, updated_at
                """, (business_id, member_id, name, phone, license_number, expiry_value))
                driver = cur.fetchone()
                _audit(cur, business_id, actor["id"], "driver.created", "driver", driver["id"])
                return jsonify({"driver": driver}), 201
    finally:
        conn.close()


@business_ops_bp.get("/api/businesses/<int:business_id>/drivers/<int:driver_id>")
@_endpoint
def get_driver(business_id, driver_id):
    conn = _connect()
    try:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            if not _actor(cur, business_id):
                return _error("Business not found or access denied.", 404)
            cur.execute("""
                SELECT d.id, d.full_name, d.phone,
                       CASE WHEN m.role IN ('owner', 'administrator', 'fleet_manager') THEN d.license_number ELSE NULL END AS license_number,
                       CASE WHEN m.role IN ('owner', 'administrator', 'fleet_manager') THEN d.license_expiry ELSE NULL END AS license_expiry,
                       d.status, d.member_id, d.created_at, d.updated_at
                FROM business_drivers d
                JOIN business_members m ON m.business_id=d.business_id AND m.user_id=%s AND m.status='active'
                WHERE d.business_id = %s AND d.id = %s
            """, (session.get("user_id"), business_id, driver_id))
            driver = cur.fetchone()
            return jsonify({"driver": driver}) if driver else _error("Driver not found.", 404)
    finally:
        conn.close()


@business_ops_bp.patch("/api/businesses/<int:business_id>/drivers/<int:driver_id>")
@_endpoint
def update_driver(business_id, driver_id):
    data = _json_body()
    allowed = {"full_name", "phone", "license_number", "license_expiry", "member_id"}
    if not data or set(data) - allowed:
        return _error("Provide one or more supported driver fields.", 400)
    updates, params = [], []
    normalized_member_id = None
    for key in ("full_name", "phone", "license_number", "license_expiry", "member_id"):
        if key not in data:
            continue
        value = data[key]
        if key == "full_name":
            value = str(value).strip()
            if not value or len(value) > 160:
                return _error("Driver name is invalid.", 400)
        elif key == "phone":
            value = str(value).strip() or None
            if value and len(value) > 40:
                return _error("Phone number is too long.", 400)
        elif key == "license_number":
            value = str(value).strip().upper() or None
            if value and len(value) > 80:
                return _error("Licence number is too long.", 400)
        elif key == "license_expiry":
            try:
                value = date.fromisoformat(str(value)) if value else None
            except ValueError:
                return _error("Licence expiry must use YYYY-MM-DD.", 400)
        elif key == "member_id":
            try:
                value = int(value) if value not in (None, "") else None
            except (TypeError, ValueError):
                return _error("Member selection is invalid.", 400)
            normalized_member_id = value
        updates.append(f"{key} = %s")
        params.append(value)
    conn = _connect()
    try:
        with conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                actor = _actor(cur, business_id, FLEET_ROLES)
                if not actor:
                    return _error("You do not have permission to manage drivers.", 403)
                if "member_id" in data and normalized_member_id is not None:
                    cur.execute("SELECT id FROM business_members WHERE id=%s AND business_id=%s AND status='active'",
                                (normalized_member_id, business_id))
                    if not cur.fetchone():
                        return _error("Selected employee is not an active member of this company.", 400)
                params.extend([business_id, driver_id])
                cur.execute(f"""
                    UPDATE business_drivers SET {", ".join(updates)}, updated_at=CURRENT_TIMESTAMP
                    WHERE business_id=%s AND id=%s
                    RETURNING id, full_name, phone, license_number, license_expiry,
                              status, member_id, created_at, updated_at
                """, params)
                driver = cur.fetchone()
                if not driver:
                    return _error("Driver not found.", 404)
                _audit(cur, business_id, actor["id"], "driver.updated", "driver", driver_id,
                       {"fields": sorted(data)})
                return jsonify({"driver": driver})
    finally:
        conn.close()


@business_ops_bp.patch("/api/businesses/<int:business_id>/drivers/<int:driver_id>/status")
@_endpoint
def set_driver_status(business_id, driver_id):
    status = _json_body().get("status")
    if status not in DRIVER_STATUSES:
        return _error("Status must be active, inactive, or suspended.", 400)
    conn = _connect()
    try:
        with conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                actor = _actor(cur, business_id, FLEET_ROLES)
                if not actor:
                    return _error("You do not have permission to manage drivers.", 403)
                cur.execute("""
                    SELECT id FROM business_drivers
                    WHERE business_id=%s AND id=%s FOR UPDATE
                """, (business_id, driver_id))
                if not cur.fetchone():
                    return _error("Driver not found.", 404)
                if status != "active":
                    cur.execute("""
                        SELECT id FROM business_vehicle_assignments
                        WHERE business_id=%s AND driver_id=%s AND ended_at IS NULL
                    """, (business_id, driver_id))
                    if cur.fetchone():
                        return _error("End the driver's active vehicle assignment before deactivation.", 409)
                cur.execute("""
                    UPDATE business_drivers SET status=%s, updated_at=CURRENT_TIMESTAMP
                    WHERE business_id=%s AND id=%s RETURNING id, status
                """, (status, business_id, driver_id))
                row = cur.fetchone()
                if not row:
                    return _error("Driver not found.", 404)
                _audit(cur, business_id, actor["id"], "driver.status_changed", "driver", driver_id,
                       {"status": status})
                return jsonify({"driver": row})
    finally:
        conn.close()


@business_ops_bp.get("/api/businesses/<int:business_id>/assignments")
@_endpoint
def list_assignments(business_id):
    conn = _connect()
    try:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            if not _actor(cur, business_id):
                return _error("Business not found or access denied.", 404)
            cur.execute("""
                SELECT a.id, a.vehicle_id, v.registration_number, a.driver_id,
                       d.full_name AS driver_name, a.assigned_at, a.ended_at, a.assigned_by
                FROM business_vehicle_assignments a
                JOIN business_vehicles v ON v.id=a.vehicle_id AND v.business_id=a.business_id
                JOIN business_drivers d ON d.id=a.driver_id AND d.business_id=a.business_id
                WHERE a.business_id=%s ORDER BY a.assigned_at DESC
            """, (business_id,))
            return jsonify({"assignments": cur.fetchall()})
    finally:
        conn.close()


@business_ops_bp.post("/api/businesses/<int:business_id>/assignments")
@_endpoint
def create_assignment(business_id):
    data = _json_body()
    try:
        vehicle_id, driver_id = int(data.get("vehicle_id")), int(data.get("driver_id"))
    except (TypeError, ValueError):
        return _error("Valid vehicle_id and driver_id are required.", 400)
    conn = _connect()
    try:
        with conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                actor = _actor(cur, business_id, FLEET_ROLES)
                if not actor:
                    return _error("You do not have permission to assign fleet vehicles.", 403)
                cur.execute("""
                    SELECT v.id FROM business_vehicles v
                    JOIN business_drivers d ON d.business_id=v.business_id
                    WHERE v.business_id=%s AND v.id=%s AND d.id=%s
                      AND v.status='active' AND d.status='active'
                    FOR UPDATE OF v, d
                """, (business_id, vehicle_id, driver_id))
                if not cur.fetchone():
                    return _error("Active vehicle and driver must both belong to this company.", 400)
                cur.execute("""
                    SELECT id, vehicle_id, driver_id FROM business_vehicle_assignments
                    WHERE business_id=%s AND ended_at IS NULL
                      AND (vehicle_id=%s OR driver_id=%s)
                    FOR UPDATE
                """, (business_id, vehicle_id, driver_id))
                conflicts = cur.fetchall()
                for conflict in conflicts:
                    cur.execute("""
                        UPDATE business_vehicle_assignments SET ended_at=CURRENT_TIMESTAMP
                        WHERE id=%s
                    """, (conflict["id"],))
                    _audit(cur, business_id, actor["id"], "assignment.ended", "assignment",
                           conflict["id"], {"reason": "reassigned"})
                cur.execute("""
                    INSERT INTO business_vehicle_assignments
                        (business_id, vehicle_id, driver_id, assigned_by)
                    VALUES (%s, %s, %s, %s)
                    RETURNING id, vehicle_id, driver_id, assigned_at, ended_at
                """, (business_id, vehicle_id, driver_id, actor["id"]))
                assignment = cur.fetchone()
                _audit(cur, business_id, actor["id"], "assignment.created", "assignment", assignment["id"])
                return jsonify({"assignment": assignment}), 201
    finally:
        conn.close()


@business_ops_bp.post("/api/businesses/<int:business_id>/assignments/<int:assignment_id>/end")
@_endpoint
def end_assignment(business_id, assignment_id):
    conn = _connect()
    try:
        with conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                actor = _actor(cur, business_id, FLEET_ROLES)
                if not actor:
                    return _error("You do not have permission to manage assignments.", 403)
                cur.execute("""
                    UPDATE business_vehicle_assignments SET ended_at=CURRENT_TIMESTAMP
                    WHERE business_id=%s AND id=%s AND ended_at IS NULL
                    RETURNING id, vehicle_id, driver_id, assigned_at, ended_at
                """, (business_id, assignment_id))
                assignment = cur.fetchone()
                if not assignment:
                    return _error("Active assignment not found.", 404)
                _audit(cur, business_id, actor["id"], "assignment.ended", "assignment", assignment_id)
                return jsonify({"assignment": assignment})
    finally:
        conn.close()



@business_ops_bp.get("/api/businesses/<int:business_id>/vehicles/<int:vehicle_id>")
@_endpoint
def get_vehicle(business_id, vehicle_id):
    conn = _connect()
    try:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            if not _actor(cur, business_id):
                return _error("Business not found or access denied.", 404)
            cur.execute("""
                SELECT id, registration_number, make, model, status, created_at, updated_at
                FROM business_vehicles WHERE business_id=%s AND id=%s
            """, (business_id, vehicle_id))
            vehicle = cur.fetchone()
            return jsonify({"vehicle": vehicle}) if vehicle else _error("Vehicle not found.", 404)
    finally:
        conn.close()


@business_ops_bp.get("/api/businesses/<int:business_id>/devices/<int:device_id>")
@_endpoint
def get_device(business_id, device_id):
    conn = _connect()
    try:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            if not _actor(cur, business_id):
                return _error("Business not found or access denied.", 404)
            cur.execute("""
                SELECT d.id, d.device_name, d.imei, d.vehicle_id, d.assigned_member_id,
                       d.status, d.created_at, d.updated_at, d.token_issued_at,
                       v.registration_number, u.email AS assigned_email
                FROM business_devices d
                LEFT JOIN business_vehicles v ON v.id=d.vehicle_id
                LEFT JOIN business_members m ON m.id=d.assigned_member_id
                LEFT JOIN users u ON u.id=m.user_id
                WHERE d.business_id=%s AND d.id=%s
            """, (business_id, device_id))
            device = cur.fetchone()
            return jsonify({"device": device}) if device else _error("Device not found.", 404)
    finally:
        conn.close()

@business_ops_bp.patch("/api/businesses/<int:business_id>/vehicles/<int:vehicle_id>")
@_endpoint
def update_vehicle(business_id, vehicle_id):
    data = _json_body()
    allowed = {"registration_number", "make", "model"}
    if not data or set(data) - allowed:
        return _error("Provide supported vehicle fields.", 400)
    values, params = [], []
    for key in ("registration_number", "make", "model"):
        if key not in data:
            continue
        value = str(data[key]).strip() if data[key] is not None else None
        if key == "registration_number":
            value = (value or "").upper()
            if not value or len(value) > 40:
                return _error("Vehicle registration is invalid.", 400)
        elif value and len(value) > 80:
            return _error("Vehicle make and model must be 80 characters or fewer.", 400)
        values.append(f"{key}=%s")
        params.append(value)
    conn = _connect()
    try:
        with conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                actor = _actor(cur, business_id, FLEET_ROLES)
                if not actor:
                    return _error("You do not have permission to manage fleet vehicles.", 403)
                params.extend([business_id, vehicle_id])
                cur.execute(f"""
                    UPDATE business_vehicles SET {", ".join(values)}, updated_at=CURRENT_TIMESTAMP
                    WHERE business_id=%s AND id=%s
                    RETURNING id, registration_number, make, model, status, updated_at
                """, params)
                vehicle = cur.fetchone()
                if not vehicle:
                    return _error("Vehicle not found.", 404)
                _audit(cur, business_id, actor["id"], "vehicle.updated", "vehicle", vehicle_id,
                       {"fields": sorted(data)})
                return jsonify({"vehicle": vehicle})
    finally:
        conn.close()


@business_ops_bp.patch("/api/businesses/<int:business_id>/vehicles/<int:vehicle_id>/status")
@_endpoint
def set_vehicle_status(business_id, vehicle_id):
    status = _json_body().get("status")
    if status not in VEHICLE_STATUSES:
        return _error("Status must be active, maintenance, or inactive.", 400)
    conn = _connect()
    try:
        with conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                actor = _actor(cur, business_id, FLEET_ROLES)
                if not actor:
                    return _error("You do not have permission to manage fleet vehicles.", 403)
                cur.execute("""
                    SELECT id FROM business_vehicles
                    WHERE business_id=%s AND id=%s FOR UPDATE
                """, (business_id, vehicle_id))
                if not cur.fetchone():
                    return _error("Vehicle not found.", 404)
                if status != "active":
                    cur.execute("""
                        SELECT id FROM business_vehicle_assignments
                        WHERE business_id=%s AND vehicle_id=%s AND ended_at IS NULL
                    """, (business_id, vehicle_id))
                    if cur.fetchone():
                        return _error("End the vehicle's active driver assignment before changing its status.", 409)
                cur.execute("""
                    UPDATE business_vehicles SET status=%s, updated_at=CURRENT_TIMESTAMP
                    WHERE business_id=%s AND id=%s RETURNING id, status
                """, (status, business_id, vehicle_id))
                vehicle = cur.fetchone()
                if not vehicle:
                    return _error("Vehicle not found.", 404)
                _audit(cur, business_id, actor["id"], "vehicle.status_changed", "vehicle", vehicle_id,
                       {"status": status})
                return jsonify({"vehicle": vehicle})
    finally:
        conn.close()


@business_ops_bp.patch("/api/businesses/<int:business_id>/devices/<int:device_id>")
@_endpoint
def update_device(business_id, device_id):
    data = _json_body()
    allowed = {"device_name", "imei", "vehicle_id", "assigned_member_id"}
    if not data or set(data) - allowed:
        return _error("Provide supported device fields.", 400)
    for id_key in ("vehicle_id", "assigned_member_id"):
        if id_key in data:
            try:
                data[id_key] = int(data[id_key]) if data[id_key] not in (None, "") else None
            except (TypeError, ValueError):
                return _error("Device assignment is invalid.", 400)
    values, params = [], []
    for key in ("device_name", "imei", "vehicle_id", "assigned_member_id"):
        if key not in data:
            continue
        value = data[key]
        if key == "device_name":
            value = str(value).strip()
            if not value or len(value) > 120:
                return _error("Device name is invalid.", 400)
        elif key == "imei":
            value = "".join(str(value).split()) or None
            if value and (not value.isdigit() or not 14 <= len(value) <= 16):
                return _error("Enter a valid 14–16 digit IMEI.", 400)
        else:
            try:
                value = int(value) if value not in (None, "") else None
            except (TypeError, ValueError):
                return _error("Device assignment is invalid.", 400)
        values.append(f"{key}=%s")
        params.append(value)
    conn = _connect()
    try:
        with conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                actor = _actor(cur, business_id, FLEET_ROLES)
                if not actor:
                    return _error("You do not have permission to manage business devices.", 403)
                if data.get("vehicle_id") is not None:
                    cur.execute("SELECT id FROM business_vehicles WHERE id=%s AND business_id=%s",
                                (data["vehicle_id"], business_id))
                    if not cur.fetchone():
                        return _error("Selected vehicle does not belong to this company.", 400)
                if data.get("assigned_member_id") is not None:
                    cur.execute("""SELECT id FROM business_members WHERE id=%s
                                   AND business_id=%s AND status='active'""",
                                (data["assigned_member_id"], business_id))
                    if not cur.fetchone():
                        return _error("Selected employee is not an active member of this company.", 400)
                params.extend([business_id, device_id])
                cur.execute(f"""
                    UPDATE business_devices SET {", ".join(values)}, updated_at=CURRENT_TIMESTAMP
                    WHERE business_id=%s AND id=%s
                    RETURNING id, device_name, imei, vehicle_id, assigned_member_id, status, updated_at
                """, params)
                device = cur.fetchone()
                if not device:
                    return _error("Device not found.", 404)
                _audit(cur, business_id, actor["id"], "device.updated", "business_device", device_id,
                       {"fields": sorted(data)})
                return jsonify({"device": device})
    finally:
        conn.close()


@business_ops_bp.patch("/api/businesses/<int:business_id>/devices/<int:device_id>/status")
@_endpoint
def set_device_status(business_id, device_id):
    status = _json_body().get("status")
    if status not in DEVICE_STATUSES:
        return _error("Status must be active, inactive, lost, or maintenance.", 400)
    conn = _connect()
    try:
        with conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                actor = _actor(cur, business_id, FLEET_ROLES)
                if not actor:
                    return _error("You do not have permission to manage business devices.", 403)
                cur.execute("""
                    UPDATE business_devices SET status=%s, updated_at=CURRENT_TIMESTAMP
                    WHERE business_id=%s AND id=%s RETURNING id, status
                """, (status, business_id, device_id))
                device = cur.fetchone()
                if not device:
                    return _error("Device not found.", 404)
                _audit(cur, business_id, actor["id"], "device.status_changed", "business_device", device_id,
                       {"status": status})
                return jsonify({"device": device})
    finally:
        conn.close()

# Geofence management and tracking-event history.
GEOFENCE_MIN_RADIUS_M = 25
GEOFENCE_MAX_RADIUS_M = 100000


def _geofence_payload(data, partial=False):
    allowed = {"name", "description", "center_latitude", "center_longitude", "radius_m"}
    if not data or set(data) - allowed:
        return None, "Provide supported geofence fields only."
    required = {"name", "center_latitude", "center_longitude", "radius_m"}
    if not partial and not required.issubset(data):
        return None, "Name, centre coordinates, and radius are required."
    result = {}
    if "name" in data:
        name = str(data["name"]).strip()
        if not name or len(name) > 120:
            return None, "Geofence name is required and must be 120 characters or fewer."
        result["name"] = name
    if "description" in data:
        description = str(data["description"]).strip() or None
        if description and len(description) > 500:
            return None, "Description must be 500 characters or fewer."
        result["description"] = description
    for key, low, high in (
        ("center_latitude", -90, 90), ("center_longitude", -180, 180),
        ("radius_m", GEOFENCE_MIN_RADIUS_M, GEOFENCE_MAX_RADIUS_M)
    ):
        if key in data:
            try:
                value = float(data[key])
                if not value == value or value in (float("inf"), float("-inf")):
                    raise ValueError()
                if not low <= value <= high:
                    raise ValueError()
                if key == "radius_m" and not value.is_integer():
                    raise ValueError()
                result[key] = int(value) if key == "radius_m" else value
            except (TypeError, ValueError, OverflowError):
                return None, f"{key} is outside its supported range."
    return result, None


@business_ops_bp.get("/api/businesses/<int:business_id>/geofences")
@_endpoint
def list_geofences(business_id):
    conn = _connect()
    try:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            if not _actor(cur, business_id):
                return _error("Business not found or access denied.", 404)
            cur.execute("""
                SELECT id, name, description, center_latitude, center_longitude,
                       radius_m, status, created_at, updated_at
                FROM business_geofences
                WHERE business_id = %s
                ORDER BY status, name, id
            """, (business_id,))
            return jsonify({"geofences": cur.fetchall()})
    finally:
        conn.close()


@business_ops_bp.post("/api/businesses/<int:business_id>/geofences")
@_endpoint
def create_geofence(business_id):
    payload, error = _geofence_payload(_json_body())
    if error:
        return _error(error, 400)
    conn = _connect()
    try:
        with conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                actor = _actor(cur, business_id, FLEET_ROLES)
                if not actor:
                    return _error("You do not have permission to manage geofences.", 403)
                cur.execute("""
                    INSERT INTO business_geofences
                        (business_id, name, description, center_latitude,
                         center_longitude, radius_m, created_by)
                    VALUES (%s, %s, %s, %s, %s, %s, %s)
                    RETURNING id, name, description, center_latitude,
                              center_longitude, radius_m, status, created_at, updated_at
                """, (business_id, payload["name"], payload.get("description"),
                      payload["center_latitude"], payload["center_longitude"],
                      payload["radius_m"], actor["id"]))
                fence = cur.fetchone()
                _audit(cur, business_id, actor["id"], "geofence.created",
                       "geofence", fence["id"], {"name": fence["name"]})
                return jsonify({"geofence": fence}), 201
    finally:
        conn.close()


@business_ops_bp.patch("/api/businesses/<int:business_id>/geofences/<int:geofence_id>")
@_endpoint
def update_geofence(business_id, geofence_id):
    payload, error = _geofence_payload(_json_body(), partial=True)
    if error:
        return _error(error, 400)
    if not payload:
        return _error("Provide at least one geofence field to update.", 400)
    updates = [f"{key} = %s" for key in payload]
    params = list(payload.values())
    conn = _connect()
    try:
        with conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                actor = _actor(cur, business_id, FLEET_ROLES)
                if not actor:
                    return _error("You do not have permission to manage geofences.", 403)
                params.extend([business_id, geofence_id])
                cur.execute(f"""
                    UPDATE business_geofences
                    SET {", ".join(updates)}, updated_at = CURRENT_TIMESTAMP
                    WHERE business_id = %s AND id = %s
                    RETURNING id, name, description, center_latitude,
                              center_longitude, radius_m, status, created_at, updated_at
                """, params)
                fence = cur.fetchone()
                if not fence:
                    return _error("Geofence not found.", 404)
                _audit(cur, business_id, actor["id"], "geofence.updated",
                       "geofence", geofence_id, {"fields": sorted(payload)})
                return jsonify({"geofence": fence})
    finally:
        conn.close()


@business_ops_bp.patch("/api/businesses/<int:business_id>/geofences/<int:geofence_id>/status")
@_endpoint
def set_geofence_status(business_id, geofence_id):
    status = _json_body().get("status")
    if status not in {"active", "inactive"}:
        return _error("Status must be active or inactive.", 400)
    conn = _connect()
    try:
        with conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                actor = _actor(cur, business_id, FLEET_ROLES)
                if not actor:
                    return _error("You do not have permission to manage geofences.", 403)
                cur.execute("""
                    UPDATE business_geofences SET status = %s, updated_at = CURRENT_TIMESTAMP
                    WHERE business_id = %s AND id = %s RETURNING id, status
                """, (status, business_id, geofence_id))
                fence = cur.fetchone()
                if not fence:
                    return _error("Geofence not found.", 404)
                if status == "inactive":
                    cur.execute("DELETE FROM business_geofence_device_state WHERE business_id = %s AND geofence_id = %s",
                                (business_id, geofence_id))
                _audit(cur, business_id, actor["id"], "geofence.status_changed",
                       "geofence", geofence_id, {"status": status})
                return jsonify({"geofence": fence})
    finally:
        conn.close()


@business_ops_bp.get("/api/businesses/<int:business_id>/tracking-events")
@_endpoint
def list_tracking_events(business_id):
    try:
        limit = min(max(int(request.args.get("limit", "50")), 1), 100)
        before_id = int(request.args["before_id"]) if request.args.get("before_id") else None
        if before_id is not None and before_id < 1:
            raise ValueError()
    except (TypeError, ValueError):
        return _error("Invalid event pagination parameters.", 400)
    conn = _connect()
    try:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            if not _actor(cur, business_id):
                return _error("Business not found or access denied.", 404)
            cur.execute("""
                SELECT e.id, e.event_type, e.occurred_at, e.details,
                       e.geofence_id, g.name AS geofence_name,
                       e.business_device_id AS device_id, d.device_name,
                       e.vehicle_id, v.registration_number
                FROM business_tracking_events e
                LEFT JOIN business_geofences g ON g.id = e.geofence_id
                JOIN business_devices d ON d.id = e.business_device_id
                LEFT JOIN business_vehicles v ON v.id = e.vehicle_id
                WHERE e.business_id = %s
                  AND (%s::bigint IS NULL OR e.id < %s)
                ORDER BY e.id DESC
                LIMIT %s
            """, (business_id, before_id, before_id, limit))
            events = cur.fetchall()
            next_before_id = events[-1]["id"] if len(events) == limit else None
            return jsonify({"events": events, "next_before_id": next_before_id})
    finally:
        conn.close()


@business_ops_bp.get("/api/businesses/<int:business_id>/tracking-settings")
@_endpoint
def get_tracking_settings(business_id):
    conn = _connect()
    try:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            if not _actor(cur, business_id):
                return _error("Business not found or access denied.", 404)
            cur.execute("""
                SELECT speed_limit_kph, overspeed_cooldown_seconds, updated_at
                FROM business_tracking_settings WHERE business_id = %s
            """, (business_id,))
            settings = cur.fetchone()
            if not settings:
                settings = {"speed_limit_kph": None, "overspeed_cooldown_seconds": 300,
                            "updated_at": None}
            return jsonify({"settings": settings})
    finally:
        conn.close()


@business_ops_bp.patch("/api/businesses/<int:business_id>/tracking-settings")
@_endpoint
def update_tracking_settings(business_id):
    data = _json_body()
    if not data or set(data) - {"speed_limit_kph", "overspeed_cooldown_seconds"}:
        return _error("Provide supported tracking settings.", 400)
    parsed_speed = None
    if "speed_limit_kph" in data and data["speed_limit_kph"] not in (None, ""):
        try:
            parsed_speed = float(data["speed_limit_kph"])
            if not 10 <= parsed_speed <= 250:
                raise ValueError()
        except (TypeError, ValueError):
            return _error("Speed limit must be between 10 and 250 km/h, or blank to disable.", 400)
    parsed_cooldown = None
    if "overspeed_cooldown_seconds" in data:
        try:
            parsed_cooldown = int(data["overspeed_cooldown_seconds"])
            if not 60 <= parsed_cooldown <= 3600:
                raise ValueError()
        except (TypeError, ValueError):
            return _error("Overspeed cooldown must be between 60 and 3600 seconds.", 400)
    conn = _connect()
    try:
        with conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                actor = _actor(cur, business_id, FLEET_ROLES)
                if not actor:
                    return _error("You do not have permission to manage tracking settings.", 403)
                cur.execute("""
                    SELECT speed_limit_kph, overspeed_cooldown_seconds
                    FROM business_tracking_settings WHERE business_id = %s FOR UPDATE
                """, (business_id,))
                current = cur.fetchone()
                speed_limit = (parsed_speed if "speed_limit_kph" in data
                               else (float(current["speed_limit_kph"])
                                     if current and current["speed_limit_kph"] is not None else None))
                cooldown = (parsed_cooldown if parsed_cooldown is not None
                            else (int(current["overspeed_cooldown_seconds"]) if current else 300))
                cur.execute("""
                    INSERT INTO business_tracking_settings
                        (business_id, speed_limit_kph, overspeed_cooldown_seconds, updated_by)
                    VALUES (%s, %s, %s, %s)
                    ON CONFLICT (business_id) DO UPDATE SET
                        speed_limit_kph = EXCLUDED.speed_limit_kph,
                        overspeed_cooldown_seconds = EXCLUDED.overspeed_cooldown_seconds,
                        updated_by = EXCLUDED.updated_by,
                        updated_at = CURRENT_TIMESTAMP
                    RETURNING speed_limit_kph, overspeed_cooldown_seconds, updated_at
                """, (business_id, speed_limit, cooldown, actor["id"]))
                settings = cur.fetchone()
                _audit(cur, business_id, actor["id"], "tracking.settings_updated",
                       "tracking_settings", business_id,
                       {"speed_limit_kph": float(speed_limit) if speed_limit is not None else None,
                        "overspeed_cooldown_seconds": cooldown})
                return jsonify({"settings": settings})
    finally:
        conn.close()


# Dispatch jobs and auditable assignment/status history.
JOB_PRIORITIES = {"low", "normal", "high", "urgent"}
JOB_STATUSES = {"draft", "scheduled", "assigned", "accepted", "in_progress", "completed", "cancelled"}


def _parse_job_datetime(value, field):
    if value in (None, ""):
        return None
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        raise ValueError(field)
    if parsed.tzinfo is None:
        raise ValueError(field)
    return parsed


def _job_can_view(cur, business_id, job_id, actor):
    if actor["role"] != "employee":
        return True
    cur.execute("""
        SELECT 1
        FROM business_job_assignments a
        JOIN business_drivers d ON d.id = a.driver_id
        WHERE a.business_id = %s AND a.job_id = %s
          AND d.member_id = %s
    """, (business_id, job_id, actor["member_id"]))
    return cur.fetchone() is not None


@business_ops_bp.get("/api/businesses/<int:business_id>/jobs")
@_endpoint
def list_business_jobs(business_id):
    status = request.args.get("status")
    if status and status not in JOB_STATUSES:
        return _error("Invalid job status filter.", 400)
    try:
        limit = min(max(int(request.args.get("limit", "50")), 1), 100)
    except (TypeError, ValueError):
        return _error("Job limit must be between 1 and 100.", 400)
    conn = _connect()
    try:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            actor = _actor(cur, business_id)
            if not actor:
                return _error("Business not found or access denied.", 404)
            params = [business_id]
            status_sql = ""
            if status:
                status_sql = " AND j.status = %s"
                params.append(status)
            employee_sql = ""
            if actor["role"] == "employee":
                employee_sql = """
                    AND EXISTS (
                        SELECT 1 FROM business_job_assignments mine
                        JOIN business_drivers md ON md.id = mine.driver_id
                        WHERE mine.business_id = j.business_id AND mine.job_id = j.id
                          AND md.member_id = %s
                    )
                """
                params.append(actor["member_id"])
            params.append(limit)
            cur.execute("""
                SELECT j.id, j.job_number, j.title, j.priority, j.status,
                       j.pickup_address, j.destination_address,
                       j.scheduled_start_at, j.scheduled_end_at,
                       j.created_at, a.driver_id, d.full_name AS driver_name,
                       a.vehicle_id, v.registration_number
                FROM business_jobs j
                LEFT JOIN LATERAL (
                    SELECT * FROM business_job_assignments
                    WHERE business_id = j.business_id AND job_id = j.id
                    ORDER BY assigned_at DESC, id DESC LIMIT 1
                ) a ON TRUE
                LEFT JOIN business_drivers d ON d.business_id = a.business_id AND d.id = a.driver_id
                LEFT JOIN business_vehicles v ON v.business_id = a.business_id AND v.id = a.vehicle_id
                WHERE j.business_id = %s
            """ + status_sql + employee_sql + """
                ORDER BY j.scheduled_start_at NULLS LAST, j.created_at DESC, j.id DESC
                LIMIT %s
            """, tuple(params))
            jobs = cur.fetchall()
            if actor["role"] == "viewer":
                for item in jobs:
                    item["pickup_address"] = None
                    item["destination_address"] = None
            return jsonify({"jobs": jobs})
    finally:
        conn.close()


@business_ops_bp.post("/api/businesses/<int:business_id>/jobs")
@_endpoint
def create_business_job(business_id):
    data = _json_body()
    allowed = {"title", "description", "customer_name", "customer_phone",
               "pickup_address", "pickup_latitude", "pickup_longitude",
               "destination_address", "destination_latitude", "destination_longitude",
               "scheduled_start_at", "scheduled_end_at", "priority"}
    if not data or set(data) - allowed:
        return _error("Provide supported job fields only.", 400)
    title = str(data.get("title", "")).strip()
    if not title or len(title) > 160:
        return _error("Job title is required and must be 160 characters or fewer.", 400)
    priority = data.get("priority", "normal")
    if priority not in JOB_PRIORITIES:
        return _error("Invalid job priority.", 400)
    values = {}
    for key, maximum in (("description", 5000), ("customer_name", 160),
                         ("customer_phone", 40), ("pickup_address", 500),
                         ("destination_address", 500)):
        value = str(data.get(key, "")).strip() or None
        if value and len(value) > maximum:
            return _error(f"{key} is too long.", 400)
        values[key] = value
    for key, low, high in (
        ("pickup_latitude", -90, 90), ("destination_latitude", -90, 90),
        ("pickup_longitude", -180, 180), ("destination_longitude", -180, 180)
    ):
        value = data.get(key)
        if value in (None, ""):
            values[key] = None
        else:
            try:
                values[key] = float(value)
                if not low <= values[key] <= high:
                    raise ValueError()
            except (TypeError, ValueError):
                return _error(f"{key} is invalid.", 400)
    if (values["pickup_latitude"] is None) != (values["pickup_longitude"] is None):
        return _error("Pickup latitude and longitude must be provided together.", 400)
    if (values["destination_latitude"] is None) != (values["destination_longitude"] is None):
        return _error("Destination latitude and longitude must be provided together.", 400)
    try:
        start_at = _parse_job_datetime(data.get("scheduled_start_at"), "scheduled_start_at")
        end_at = _parse_job_datetime(data.get("scheduled_end_at"), "scheduled_end_at")
        if start_at and end_at and end_at < start_at:
            raise ValueError("scheduled_end_at")
    except ValueError as exc:
        return _error(f"{exc.args[0]} must be a valid timezone-aware ISO-8601 timestamp.", 400)
    conn = _connect()
    try:
        with conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                actor = _actor(cur, business_id, FLEET_ROLES)
                if not actor:
                    return _error("You do not have permission to create dispatch jobs.", 403)
                cur.execute("SELECT nextval(pg_get_serial_sequence('business_jobs','id')) AS id")
                job_id = cur.fetchone()["id"]
                job_number = f"JOB-{job_id:07d}"
                cur.execute("""
                    INSERT INTO business_jobs
                        (id, business_id, job_number, title, description, customer_name,
                         customer_phone, pickup_address, pickup_latitude, pickup_longitude,
                         destination_address, destination_latitude, destination_longitude,
                         scheduled_start_at, scheduled_end_at, priority, created_by)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                    RETURNING id, job_number, title, status, priority, created_at
                """, (job_id, business_id, job_number, title, values["description"],
                      values["customer_name"], values["customer_phone"], values["pickup_address"],
                      values["pickup_latitude"], values["pickup_longitude"], values["destination_address"],
                      values["destination_latitude"], values["destination_longitude"],
                      start_at, end_at, priority, actor["id"]))
                job = cur.fetchone()
                cur.execute("""
                    INSERT INTO business_job_events
                        (business_id, job_id, actor_user_id, event_type, to_status, details)
                    VALUES (%s, %s, %s, 'job.created', 'draft', %s::jsonb)
                """, (business_id, job_id, actor["id"],
                      __import__("json").dumps({"job_number": job_number, "title": title})))
                _audit(cur, business_id, actor["id"], "job.created", "job", job_id,
                       {"job_number": job_number})
                return jsonify({"job": job}), 201
    finally:
        conn.close()


@business_ops_bp.get("/api/businesses/<int:business_id>/jobs/<int:job_id>")
@_endpoint
def get_business_job(business_id, job_id):
    conn = _connect()
    try:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            actor = _actor(cur, business_id)
            if not actor:
                return _error("Business not found or access denied.", 404)
            if not _job_can_view(cur, business_id, job_id, actor):
                return _error("Job not found or access denied.", 404)
            cur.execute("""
                SELECT j.*, a.id AS assignment_id, a.driver_id, d.full_name AS driver_name,
                       a.vehicle_id, v.registration_number, a.assigned_at, a.ended_at
                FROM business_jobs j
                LEFT JOIN LATERAL (
                    SELECT * FROM business_job_assignments
                    WHERE business_id = j.business_id AND job_id = j.id
                    ORDER BY assigned_at DESC, id DESC LIMIT 1
                ) a ON TRUE
                LEFT JOIN business_drivers d ON d.business_id = a.business_id AND d.id = a.driver_id
                LEFT JOIN business_vehicles v ON v.business_id = a.business_id AND v.id = a.vehicle_id
                WHERE j.business_id = %s AND j.id = %s
            """, (business_id, job_id))
            job = cur.fetchone()
            if not job:
                return _error("Job not found.", 404)
            if actor["role"] == "viewer":
                job["customer_phone"] = None
                job["pickup_address"] = None
                job["destination_address"] = None
            cur.execute("""
                SELECT id, event_type, from_status, to_status, details, created_at, actor_user_id
                FROM business_job_events
                WHERE business_id = %s AND job_id = %s
                ORDER BY created_at DESC, id DESC LIMIT 100
            """, (business_id, job_id))
            events = cur.fetchall()
            cur.execute("""
                SELECT a.id, a.driver_id, d.full_name AS driver_name,
                       a.vehicle_id, v.registration_number,
                       a.assigned_at, a.ended_at, a.assigned_by, a.ended_by
                FROM business_job_assignments a
                JOIN business_drivers d ON d.business_id = a.business_id AND d.id = a.driver_id
                JOIN business_vehicles v ON v.business_id = a.business_id AND v.id = a.vehicle_id
                WHERE a.business_id = %s AND a.job_id = %s
                ORDER BY a.assigned_at DESC, a.id DESC
            """, (business_id, job_id))
            assignments = cur.fetchall()
            return jsonify({"job": job, "events": events, "assignment_history": assignments})
    finally:
        conn.close()


@business_ops_bp.patch("/api/businesses/<int:business_id>/jobs/<int:job_id>")
@_endpoint
def update_business_job(business_id, job_id):
    data = _json_body()
    allowed = {"title", "description", "customer_name", "customer_phone",
               "pickup_address", "destination_address", "priority",
               "scheduled_start_at", "scheduled_end_at"}
    if not data or set(data) - allowed:
        return _error("Provide supported job fields only.", 400)
    updates, params, audit_fields = [], [], []
    for key, maximum in (("title", 160), ("description", 5000), ("customer_name", 160),
                         ("customer_phone", 40), ("pickup_address", 500),
                         ("destination_address", 500)):
        if key not in data:
            continue
        value = str(data[key]).strip()
        if key == "title" and not value:
            return _error("Job title cannot be blank.", 400)
        if value and len(value) > maximum:
            return _error(f"{key} is too long.", 400)
        updates.append(f"{key} = %s")
        params.append(value or None)
        audit_fields.append(key)
    if "priority" in data:
        if data["priority"] not in JOB_PRIORITIES:
            return _error("Invalid job priority.", 400)
        updates.append("priority = %s")
        params.append(data["priority"])
        audit_fields.append("priority")
    for key in ("scheduled_start_at", "scheduled_end_at"):
        if key in data:
            try:
                value = _parse_job_datetime(data[key], key)
            except ValueError:
                return _error(f"{key} must be a valid timezone-aware ISO-8601 timestamp.", 400)
            updates.append(f"{key} = %s")
            params.append(value)
            audit_fields.append(key)
    conn = _connect()
    try:
        with conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                actor = _actor(cur, business_id, FLEET_ROLES)
                if not actor:
                    return _error("You do not have permission to edit dispatch jobs.", 403)
                cur.execute("SELECT status, scheduled_start_at, scheduled_end_at FROM business_jobs WHERE business_id=%s AND id=%s FOR UPDATE",
                            (business_id, job_id))
                current = cur.fetchone()
                if not current:
                    return _error("Job not found.", 404)
                if current["status"] not in {"draft", "scheduled"}:
                    return _error("Only draft or scheduled jobs can be edited.", 409)
                candidate_start = (_parse_job_datetime(data["scheduled_start_at"], "scheduled_start_at")
                                   if "scheduled_start_at" in data else current["scheduled_start_at"])
                candidate_end = (_parse_job_datetime(data["scheduled_end_at"], "scheduled_end_at")
                                 if "scheduled_end_at" in data else current["scheduled_end_at"])
                if candidate_start and candidate_end and candidate_end < candidate_start:
                    return _error("Scheduled end cannot be earlier than scheduled start.", 400)
                params.extend([business_id, job_id])
                cur.execute(f"""
                    UPDATE business_jobs SET {", ".join(updates)}, updated_at=CURRENT_TIMESTAMP
                    WHERE business_id=%s AND id=%s
                    RETURNING id, job_number, title, status, priority, updated_at
                """, params)
                job = cur.fetchone()
                cur.execute("""
                    INSERT INTO business_job_events
                        (business_id, job_id, actor_user_id, event_type, from_status, to_status, details)
                    VALUES (%s, %s, %s, 'job.updated', %s, %s, %s::jsonb)
                """, (business_id, job_id, actor["id"], current["status"], current["status"],
                      __import__("json").dumps({"fields": audit_fields})))
                _audit(cur, business_id, actor["id"], "job.updated", "job", job_id,
                       {"fields": audit_fields})
                return jsonify({"job": job})
    finally:
        conn.close()


@business_ops_bp.post("/api/businesses/<int:business_id>/jobs/<int:job_id>/schedule")
@_endpoint
def schedule_business_job(business_id, job_id):
    conn = _connect()
    try:
        with conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                actor = _actor(cur, business_id, FLEET_ROLES)
                if not actor:
                    return _error("You do not have permission to schedule jobs.", 403)
                cur.execute("SELECT status FROM business_jobs WHERE business_id=%s AND id=%s FOR UPDATE",
                            (business_id, job_id))
                job = cur.fetchone()
                if not job:
                    return _error("Job not found.", 404)
                if job["status"] != "draft":
                    return _error("Only draft jobs can be scheduled.", 409)
                cur.execute("""
                    UPDATE business_jobs SET status='scheduled', updated_at=CURRENT_TIMESTAMP
                    WHERE business_id=%s AND id=%s
                """, (business_id, job_id))
                cur.execute("""
                    INSERT INTO business_job_events
                        (business_id, job_id, actor_user_id, event_type, from_status, to_status)
                    VALUES (%s, %s, %s, 'job.scheduled', 'draft', 'scheduled')
                """, (business_id, job_id, actor["id"]))
                _audit(cur, business_id, actor["id"], "job.scheduled", "job", job_id)
                return jsonify({"success": True, "status": "scheduled"})
    finally:
        conn.close()


@business_ops_bp.post("/api/businesses/<int:business_id>/jobs/<int:job_id>/assign")
@_endpoint
def assign_business_job(business_id, job_id):
    data = _json_body()
    try:
        driver_id, vehicle_id = int(data.get("driver_id")), int(data.get("vehicle_id"))
    except (TypeError, ValueError):
        return _error("Valid driver_id and vehicle_id are required.", 400)
    conn = _connect()
    try:
        with conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                actor = _actor(cur, business_id, FLEET_ROLES)
                if not actor:
                    return _error("You do not have permission to assign dispatch jobs.", 403)
                cur.execute("SELECT status FROM business_jobs WHERE business_id=%s AND id=%s FOR UPDATE",
                            (business_id, job_id))
                job = cur.fetchone()
                if not job:
                    return _error("Job not found.", 404)
                if job["status"] not in {"scheduled", "assigned"}:
                    return _error("Only scheduled or assigned jobs can be assigned.", 409)
                cur.execute("""
                    SELECT d.id FROM business_drivers d
                    JOIN business_vehicles v ON v.business_id=d.business_id
                    WHERE d.business_id=%s AND d.id=%s AND d.status='active'
                      AND v.id=%s AND v.status='active'
                """, (business_id, driver_id, vehicle_id))
                if not cur.fetchone():
                    return _error("Select an active driver and vehicle from this company.", 400)
                cur.execute("""
                    SELECT id, driver_id, vehicle_id FROM business_job_assignments
                    WHERE business_id=%s AND job_id=%s AND ended_at IS NULL FOR UPDATE
                """, (business_id, job_id))
                previous = cur.fetchone()
                if previous and previous["driver_id"] == driver_id and previous["vehicle_id"] == vehicle_id:
                    return jsonify({"success": True, "assignment_id": previous["id"], "status": "assigned"})
                cur.execute("""
                    SELECT id FROM business_job_assignments
                    WHERE business_id=%s AND ended_at IS NULL
                      AND (driver_id=%s OR vehicle_id=%s) AND job_id<>%s
                    LIMIT 1
                """, (business_id, driver_id, vehicle_id, job_id))
                if cur.fetchone():
                    return _error("That driver or vehicle already has an active dispatch assignment.", 409)
                if previous:
                    cur.execute("""
                        UPDATE business_job_assignments
                        SET ended_at=CURRENT_TIMESTAMP, ended_by=%s
                        WHERE id=%s
                    """, (actor["id"], previous["id"]))
                cur.execute("""
                    INSERT INTO business_job_assignments
                        (business_id, job_id, driver_id, vehicle_id, assigned_by)
                    VALUES (%s, %s, %s, %s, %s)
                    RETURNING id
                """, (business_id, job_id, driver_id, vehicle_id, actor["id"]))
                assignment_id = cur.fetchone()["id"]
                cur.execute("""
                    UPDATE business_jobs SET status='assigned', updated_at=CURRENT_TIMESTAMP
                    WHERE business_id=%s AND id=%s
                """, (business_id, job_id))
                cur.execute("""
                    INSERT INTO business_job_events
                        (business_id, job_id, actor_user_id, event_type, from_status, to_status, details)
                    VALUES (%s, %s, %s, 'job.assigned', %s, 'assigned', %s::jsonb)
                """, (business_id, job_id, actor["id"], job["status"],
                      __import__("json").dumps({"driver_id": driver_id, "vehicle_id": vehicle_id,
                                                "assignment_id": assignment_id})))
                cur.execute("SELECT member_id FROM business_drivers WHERE business_id=%s AND id=%s",
                            (business_id, driver_id))
                assigned_driver = cur.fetchone()
                driver_recipients = [assigned_driver["member_id"]] if assigned_driver and assigned_driver["member_id"] else []
                emit_business_event(cur, business_id, "job.assigned", "Job assigned",
                                    f"Job {job_id} has been assigned to a driver and vehicle.",
                                    "job", job_id, f"job-assignment:{assignment_id}",
                                    recipient_member_ids=driver_recipients)
                _audit(cur, business_id, actor["id"], "job.assigned", "job", job_id,
                       {"driver_id": driver_id, "vehicle_id": vehicle_id})
                return jsonify({"success": True, "assignment_id": assignment_id, "status": "assigned"}), 201
    finally:
        conn.close()


@business_ops_bp.post("/api/businesses/<int:business_id>/jobs/<int:job_id>/status")
@_endpoint
def transition_business_job(business_id, job_id):
    data = _json_body()
    new_status = data.get("status")
    if new_status not in JOB_STATUSES:
        return _error("Invalid job status.", 400)
    conn = _connect()
    try:
        with conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                actor = _actor(cur, business_id)
                if not actor:
                    return _error("Business not found or access denied.", 404)
                cur.execute("SELECT status FROM business_jobs WHERE business_id=%s AND id=%s FOR UPDATE",
                            (business_id, job_id))
                job = cur.fetchone()
                if not job:
                    return _error("Job not found.", 404)
                current_status = job["status"]
                allowed = {
                    "draft": {"cancelled"},
                    "scheduled": {"cancelled"},
                    "assigned": {"accepted", "in_progress", "cancelled"},
                    "accepted": {"in_progress", "cancelled"},
                    "in_progress": {"completed", "cancelled"},
                    "completed": set(),
                    "cancelled": set()
                }
                if new_status not in allowed[current_status]:
                    return _error("That job status transition is not allowed.", 409)
                if actor["role"] == "employee":
                    cur.execute("""
                        SELECT d.id FROM business_job_assignments a
                        JOIN business_drivers d ON d.id=a.driver_id
                        WHERE a.business_id=%s AND a.job_id=%s AND a.ended_at IS NULL
                          AND d.member_id=%s
                    """, (business_id, job_id, actor["member_id"]))
                    if not cur.fetchone() or new_status not in {"accepted", "in_progress", "completed"}:
                        return _error("You can only update jobs assigned to your driver profile.", 403)
                elif actor["role"] not in FLEET_ROLES:
                    return _error("You do not have permission to change job status.", 403)
                reason = str(data.get("reason", "")).strip() or None
                if new_status == "cancelled" and not reason:
                    return _error("A cancellation reason is required.", 400)
                cur.execute("""
                    UPDATE business_jobs
                    SET status=%s, updated_at=CURRENT_TIMESTAMP,
                        completed_at=CASE WHEN %s='completed' THEN CURRENT_TIMESTAMP ELSE completed_at END,
                        cancelled_at=CASE WHEN %s='cancelled' THEN CURRENT_TIMESTAMP ELSE cancelled_at END,
                        cancellation_reason=CASE WHEN %s='cancelled' THEN %s ELSE cancellation_reason END
                    WHERE business_id=%s AND id=%s
                """, (new_status, new_status, new_status, new_status, reason, business_id, job_id))
                if new_status in {"completed", "cancelled"}:
                    cur.execute("""
                        UPDATE business_job_assignments
                        SET ended_at=CURRENT_TIMESTAMP, ended_by=%s
                        WHERE business_id=%s AND job_id=%s AND ended_at IS NULL
                    """, (actor["id"], business_id, job_id))
                cur.execute("""
                    INSERT INTO business_job_events
                        (business_id, job_id, actor_user_id, event_type, from_status, to_status, details)
                    VALUES (%s, %s, %s, 'job.status_changed', %s, %s, %s::jsonb)
                    RETURNING id
                """, (business_id, job_id, actor["id"], current_status, new_status,
                      __import__("json").dumps({"reason": reason}) if reason else "{}"))
                job_event_id = cur.fetchone()["id"]
                emit_business_event(cur, business_id, "job.status_changed", "Job status changed",
                                    f"Job {job_id} moved from {current_status} to {new_status}.",
                                    "job", job_id, f"job-status:{job_event_id}")
                _audit(cur, business_id, actor["id"], "job.status_changed", "job", job_id,
                       {"from": current_status, "to": new_status})
                return jsonify({"success": True, "status": new_status})
    finally:
        conn.close()


# Vehicle lifecycle: maintenance, inspections, and expense ledger.
MAINTENANCE_CATEGORIES = {"scheduled_service", "repair", "tyres", "battery", "inspection_followup", "other"}
EXPENSE_CATEGORIES = {"fuel", "tolls_parking", "repairs_maintenance", "insurance_licensing", "cleaning", "other"}


def _vehicle_access(cur, business_id, vehicle_id, actor):
    cur.execute("SELECT id FROM business_vehicles WHERE business_id=%s AND id=%s",
                (business_id, vehicle_id))
    if not cur.fetchone():
        return False
    if actor["role"] in FLEET_ROLES or actor["role"] == "viewer":
        return True
    if actor["role"] != "employee":
        return False
    cur.execute("""
        SELECT 1 FROM business_drivers d
        WHERE d.business_id = %s AND d.member_id = %s AND d.status = 'active'
          AND (
            EXISTS (SELECT 1 FROM business_vehicle_assignments a
                    WHERE a.business_id = d.business_id AND a.driver_id = d.id
                      AND a.vehicle_id = %s AND a.ended_at IS NULL)
            OR EXISTS (SELECT 1 FROM business_job_assignments ja
                       WHERE ja.business_id = d.business_id AND ja.driver_id = d.id
                         AND ja.vehicle_id = %s AND ja.ended_at IS NULL)
          )
        LIMIT 1
    """, (business_id, actor["member_id"], vehicle_id, vehicle_id))
    return cur.fetchone() is not None


def _lifecycle_decimal(value, field, allow_zero=False, max_value=999999999):
    if value in (None, ""):
        return None
    try:
        parsed = Decimal(str(value))
        if not parsed.is_finite() or parsed > Decimal(str(max_value)):
            raise InvalidOperation()
        if parsed < 0 or (not allow_zero and parsed == 0):
            raise InvalidOperation()
        return parsed
    except (InvalidOperation, ValueError, TypeError):
        raise ValueError(field)


def _iso_date(value, field, required=False):
    if value in (None, ""):
        if required:
            raise ValueError(field)
        return None
    try:
        return date.fromisoformat(str(value))
    except ValueError:
        raise ValueError(field)


def _currency_code(value):
    code = str(value or "").strip().upper()
    if not re.fullmatch(r"[A-Z]{3}", code):
        raise ValueError("currency_code")
    return code


@business_ops_bp.get("/api/businesses/<int:business_id>/vehicles/<int:vehicle_id>/maintenance")
@_endpoint
def list_vehicle_maintenance(business_id, vehicle_id):
    conn = _connect()
    try:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            actor = _actor(cur, business_id)
            if not actor:
                return _error("Business not found or access denied.", 404)
            if not _vehicle_access(cur, business_id, vehicle_id, actor):
                return _error("Vehicle not found or access denied.", 404)
            cur.execute("""
                SELECT id, service_category, description, service_provider, service_date,
                       odometer_km, next_due_date, next_due_odometer_km, cost,
                       currency_code, reference, created_at
                FROM business_vehicle_maintenance
                WHERE business_id=%s AND vehicle_id=%s
                ORDER BY service_date DESC, id DESC LIMIT 100
            """, (business_id, vehicle_id))
            return jsonify({"maintenance": cur.fetchall()})
    finally:
        conn.close()


@business_ops_bp.post("/api/businesses/<int:business_id>/vehicles/<int:vehicle_id>/maintenance")
@_endpoint
def create_vehicle_maintenance(business_id, vehicle_id):
    data = _json_body()
    category = data.get("service_category", "other")
    if category not in MAINTENANCE_CATEGORIES:
        return _error("Invalid maintenance category.", 400)
    description = str(data.get("description", "")).strip()
    if not description or len(description) > 2000:
        return _error("Maintenance description is required and limited to 2000 characters.", 400)
    provider = str(data.get("service_provider", "")).strip() or None
    reference = str(data.get("reference", "")).strip() or None
    if (provider and len(provider) > 160) or (reference and len(reference) > 100):
        return _error("Maintenance provider or reference is too long.", 400)
    try:
        service_date = _iso_date(data.get("service_date"), "service_date", required=True)
        next_due_date = _iso_date(data.get("next_due_date"), "next_due_date")
        odometer = _lifecycle_decimal(data.get("odometer_km"), "odometer_km", allow_zero=True)
        next_odometer = _lifecycle_decimal(data.get("next_due_odometer_km"), "next_due_odometer_km", allow_zero=True)
        cost = _lifecycle_decimal(data.get("cost"), "cost")
        currency = _currency_code(data.get("currency_code")) if cost is not None else None
        if cost is None and data.get("currency_code") not in (None, ""):
            raise ValueError("currency_code")
        if next_due_date and next_due_date < service_date:
            raise ValueError("next_due_date")
        if next_odometer is not None and odometer is not None and next_odometer < odometer:
            raise ValueError("next_due_odometer_km")
    except ValueError as exc:
        return _error(f"Invalid maintenance field: {exc.args[0]}.", 400)
    conn = _connect()
    try:
        with conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                actor = _actor(cur, business_id, FLEET_ROLES)
                if not actor:
                    return _error("You do not have permission to add maintenance records.", 403)
                cur.execute("""
                    INSERT INTO business_vehicle_maintenance
                        (business_id, vehicle_id, service_category, description, service_provider,
                         service_date, odometer_km, next_due_date, next_due_odometer_km,
                         cost, currency_code, reference, created_by)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                    RETURNING id, service_category, description, service_date, next_due_date,
                              next_due_odometer_km, cost, currency_code
                """, (business_id, vehicle_id, category, description, provider, service_date,
                      odometer, next_due_date, next_odometer, cost, currency, reference, actor["id"]))
                record = cur.fetchone()
                _audit(cur, business_id, actor["id"], "vehicle.maintenance_created",
                       "maintenance", record["id"], {"vehicle_id": vehicle_id, "category": category})
                return jsonify({"maintenance": record}), 201
    finally:
        conn.close()


@business_ops_bp.get("/api/businesses/<int:business_id>/vehicles/<int:vehicle_id>/inspections")
@_endpoint
def list_vehicle_inspections(business_id, vehicle_id):
    conn = _connect()
    try:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            actor = _actor(cur, business_id)
            if not actor:
                return _error("Business not found or access denied.", 404)
            if not _vehicle_access(cur, business_id, vehicle_id, actor):
                return _error("Vehicle not found or access denied.", 404)
            cur.execute("""
                SELECT i.id, i.driver_id, d.full_name AS driver_name, i.inspected_at,
                       i.odometer_km, i.result, i.checklist, i.notes,
                       i.follow_up_required, i.created_at
                FROM business_vehicle_inspections i
                LEFT JOIN business_drivers d ON d.business_id=i.business_id AND d.id=i.driver_id
                WHERE i.business_id=%s AND i.vehicle_id=%s
                ORDER BY i.inspected_at DESC, i.id DESC LIMIT 100
            """, (business_id, vehicle_id))
            inspections = cur.fetchall()
            if actor["role"] == "viewer":
                for item in inspections:
                    item["notes"] = None
            return jsonify({"inspections": inspections})
    finally:
        conn.close()


@business_ops_bp.post("/api/businesses/<int:business_id>/vehicles/<int:vehicle_id>/inspections")
@_endpoint
def create_vehicle_inspection(business_id, vehicle_id):
    data = _json_body()
    result = data.get("result")
    if result not in {"pass", "fail"}:
        return _error("Inspection result must be pass or fail.", 400)
    notes = str(data.get("notes", "")).strip() or None
    if notes and len(notes) > 2000:
        return _error("Inspection notes are too long.", 400)
    checklist = data.get("checklist", [])
    if not isinstance(checklist, list) or len(checklist) > 30 or any(
        not isinstance(item, str) or not item.strip() or len(item) > 120 for item in checklist
    ):
        return _error("Checklist must contain up to 30 short text items.", 400)
    try:
        odometer = _lifecycle_decimal(data.get("odometer_km"), "odometer_km", allow_zero=True)
        inspected_at = _parse_job_datetime(data.get("inspected_at"), "inspected_at") if data.get("inspected_at") else None
    except ValueError as exc:
        return _error(f"Invalid inspection field: {exc.args[0]}.", 400)
    conn = _connect()
    try:
        with conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                actor = _actor(cur, business_id)
                if not actor:
                    return _error("Business not found or access denied.", 404)
                if not _vehicle_access(cur, business_id, vehicle_id, actor):
                    return _error("Vehicle not found or access denied.", 404)
                driver_id = None
                if actor["role"] == "employee":
                    cur.execute("""
                        SELECT id FROM business_drivers
                        WHERE business_id=%s AND member_id=%s AND status='active'
                        ORDER BY id LIMIT 1
                    """, (business_id, actor["member_id"]))
                    driver = cur.fetchone()
                    if not driver:
                        return _error("Your account is not linked to an active driver profile.", 403)
                    driver_id = driver["id"]
                elif data.get("driver_id") not in (None, ""):
                    try:
                        driver_id = int(data["driver_id"])
                    except (TypeError, ValueError):
                        return _error("Invalid driver selection.", 400)
                    cur.execute("SELECT id FROM business_drivers WHERE business_id=%s AND id=%s",
                                (business_id, driver_id))
                    if not cur.fetchone():
                        return _error("Selected driver does not belong to this business.", 400)
                cur.execute("""
                    INSERT INTO business_vehicle_inspections
                        (business_id, vehicle_id, driver_id, inspected_at, odometer_km,
                         result, checklist, notes, follow_up_required, created_by)
                    VALUES (%s, %s, %s, COALESCE(%s, CURRENT_TIMESTAMP), %s, %s, %s::jsonb,
                            %s, %s, %s)
                    RETURNING id, vehicle_id, driver_id, inspected_at, result, follow_up_required
                """, (business_id, vehicle_id, driver_id, inspected_at, odometer, result,
                      __import__("json").dumps(checklist), notes, result == "fail", actor["id"]))
                record = cur.fetchone()
                if result == "fail":
                    emit_business_event(cur, business_id, "vehicle.inspection_failed",
                                        "Vehicle inspection failed",
                                        "A vehicle inspection failed and requires manager follow-up.",
                                        "inspection", record["id"], f"inspection:{record['id']}")
                _audit(cur, business_id, actor["id"], "vehicle.inspection_created",
                       "inspection", record["id"], {"vehicle_id": vehicle_id, "result": result})
                return jsonify({"inspection": record}), 201
    finally:
        conn.close()


@business_ops_bp.get("/api/businesses/<int:business_id>/expenses")
@_endpoint
def list_business_expenses(business_id):
    try:
        limit = min(max(int(request.args.get("limit", "50")), 1), 100)
    except (TypeError, ValueError):
        return _error("Expense limit must be between 1 and 100.", 400)
    conn = _connect()
    try:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            actor = _actor(cur, business_id)
            if not actor:
                return _error("Business not found or access denied.", 404)
            params = [business_id]
            employee_filter = ""
            if actor["role"] == "employee":
                employee_filter = """
                    AND EXISTS (
                        SELECT 1 FROM business_drivers d
                        WHERE d.business_id=e.business_id AND d.id=e.driver_id
                          AND d.member_id=%s
                    )
                """
                params.append(actor["member_id"])
            params.append(limit)
            cur.execute("""
                SELECT e.id, e.vehicle_id, v.registration_number, e.driver_id,
                       e.category, e.expense_date, e.vendor, e.amount, e.currency_code,
                       e.reference, e.notes, e.fuel_litres, e.fuel_unit_price,
                       e.odometer_km, e.created_at
                FROM business_vehicle_expenses e
                LEFT JOIN business_vehicles v ON v.business_id=e.business_id AND v.id=e.vehicle_id
                WHERE e.business_id=%s
            """ + employee_filter + """
                ORDER BY e.expense_date DESC, e.id DESC LIMIT %s
            """, tuple(params))
            expenses = cur.fetchall()
            if actor["role"] == "viewer":
                for item in expenses:
                    item["notes"] = None
                    item["reference"] = None
            return jsonify({"expenses": expenses})
    finally:
        conn.close()


@business_ops_bp.post("/api/businesses/<int:business_id>/expenses")
@_endpoint
def create_business_expense(business_id):
    data = _json_body()
    category = data.get("category")
    if category not in EXPENSE_CATEGORIES:
        return _error("Invalid expense category.", 400)
    vendor = str(data.get("vendor", "")).strip() or None
    reference = str(data.get("reference", "")).strip() or None
    notes = str(data.get("notes", "")).strip() or None
    if (vendor and len(vendor) > 160) or (reference and len(reference) > 100) or (notes and len(notes) > 2000):
        return _error("Expense vendor, reference, or notes are too long.", 400)
    try:
        expense_date = _iso_date(data.get("expense_date"), "expense_date", required=True)
        amount = _lifecycle_decimal(data.get("amount"), "amount")
        currency = _currency_code(data.get("currency_code"))
        fuel_litres = _lifecycle_decimal(data.get("fuel_litres"), "fuel_litres") if category == "fuel" else None
        fuel_unit_price = _lifecycle_decimal(data.get("fuel_unit_price"), "fuel_unit_price") if category == "fuel" else None
        odometer = _lifecycle_decimal(data.get("odometer_km"), "odometer_km", allow_zero=True)
        if category == "fuel" and (fuel_litres is None or fuel_unit_price is None):
            raise ValueError("fuel_litres/fuel_unit_price")
        if category != "fuel" and (data.get("fuel_litres") not in (None, "") or data.get("fuel_unit_price") not in (None, "")):
            raise ValueError("fuel_fields")
    except ValueError as exc:
        return _error(f"Invalid expense field: {exc.args[0]}.", 400)
    vehicle_id = data.get("vehicle_id")
    driver_id = data.get("driver_id")
    try:
        vehicle_id = int(vehicle_id) if vehicle_id not in (None, "") else None
        driver_id = int(driver_id) if driver_id not in (None, "") else None
    except (TypeError, ValueError):
        return _error("Invalid vehicle or driver selection.", 400)
    conn = _connect()
    try:
        with conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                actor = _actor(cur, business_id)
                if not actor:
                    return _error("Business not found or access denied.", 404)
                if actor["role"] == "employee":
                    if vehicle_id is None or not _vehicle_access(cur, business_id, vehicle_id, actor):
                        return _error("You can only record expenses for vehicles assigned to your driver profile.", 403)
                    cur.execute("""
                        SELECT id FROM business_drivers
                        WHERE business_id=%s AND member_id=%s AND status='active'
                        ORDER BY id LIMIT 1
                    """, (business_id, actor["member_id"]))
                    driver = cur.fetchone()
                    if not driver:
                        return _error("Your account is not linked to an active driver profile.", 403)
                    driver_id = driver["id"]
                elif actor["role"] not in FLEET_ROLES:
                    return _error("You do not have permission to create expenses.", 403)
                if vehicle_id is not None:
                    cur.execute("SELECT id FROM business_vehicles WHERE business_id=%s AND id=%s",
                                (business_id, vehicle_id))
                    if not cur.fetchone():
                        return _error("Selected vehicle does not belong to this business.", 400)
                if driver_id is not None:
                    cur.execute("SELECT id FROM business_drivers WHERE business_id=%s AND id=%s",
                                (business_id, driver_id))
                    if not cur.fetchone():
                        return _error("Selected driver does not belong to this business.", 400)
                cur.execute("""
                    INSERT INTO business_vehicle_expenses
                        (business_id, vehicle_id, driver_id, category, expense_date, vendor,
                         amount, currency_code, reference, notes, fuel_litres,
                         fuel_unit_price, odometer_km, created_by)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                    RETURNING id, vehicle_id, driver_id, category, expense_date,
                              amount, currency_code, fuel_litres, fuel_unit_price
                """, (business_id, vehicle_id, driver_id, category, expense_date, vendor,
                      amount, currency, reference, notes, fuel_litres, fuel_unit_price,
                      odometer, actor["id"]))
                record = cur.fetchone()
                _audit(cur, business_id, actor["id"], "vehicle.expense_created",
                       "expense", record["id"], {"vehicle_id": vehicle_id, "category": category})
                return jsonify({"expense": record}), 201
    finally:
        conn.close()


@business_ops_bp.get("/api/businesses/<int:business_id>/vehicle-lifecycle-summary")
@_endpoint
def get_vehicle_lifecycle_summary(business_id):
    try:
        limit = min(max(int(request.args.get("limit", "50")), 1), 100)
    except (TypeError, ValueError):
        return _error("Summary limit must be between 1 and 100.", 400)
    conn = _connect()
    try:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            actor = _actor(cur, business_id)
            if not actor:
                return _error("Business not found or access denied.", 404)
            employee_filter = ""
            employee_params = []
            if actor["role"] == "employee":
                employee_filter = """
                    AND EXISTS (
                        SELECT 1 FROM business_drivers d
                        WHERE d.business_id=m.business_id AND d.member_id=%s AND d.status='active'
                          AND (
                            EXISTS (SELECT 1 FROM business_vehicle_assignments a
                                    WHERE a.business_id=d.business_id AND a.driver_id=d.id
                                      AND a.vehicle_id=m.vehicle_id AND a.ended_at IS NULL)
                            OR EXISTS (SELECT 1 FROM business_job_assignments ja
                                       WHERE ja.business_id=d.business_id AND ja.driver_id=d.id
                                         AND ja.vehicle_id=m.vehicle_id AND ja.ended_at IS NULL)
                          )
                    )
                """
                employee_params.append(actor["member_id"])
            cur.execute("""
                SELECT m.id, m.vehicle_id, v.registration_number, m.service_category,
                       m.description, m.service_date, m.next_due_date,
                       m.next_due_odometer_km, odo.latest_odometer_km,
                       CASE
                         WHEN m.next_due_date <= CURRENT_DATE
                           OR (m.next_due_odometer_km IS NOT NULL
                               AND m.next_due_odometer_km <= odo.latest_odometer_km)
                         THEN 'overdue'
                         ELSE 'due_soon'
                       END AS due_status
                FROM business_vehicle_maintenance m
                JOIN business_vehicles v ON v.business_id=m.business_id AND v.id=m.vehicle_id
                LEFT JOIN LATERAL (
                    SELECT GREATEST(
                        COALESCE((SELECT MAX(odometer_km) FROM business_vehicle_maintenance
                                  WHERE business_id=m.business_id AND vehicle_id=m.vehicle_id), 0),
                        COALESCE((SELECT MAX(odometer_km) FROM business_vehicle_inspections
                                  WHERE business_id=m.business_id AND vehicle_id=m.vehicle_id), 0),
                        COALESCE((SELECT MAX(odometer_km) FROM business_vehicle_expenses
                                  WHERE business_id=m.business_id AND vehicle_id=m.vehicle_id), 0)
                    ) AS latest_odometer_km
                ) odo ON TRUE
                WHERE m.business_id=%s
                  AND (m.next_due_date <= CURRENT_DATE + INTERVAL '30 days'
                       OR (m.next_due_odometer_km IS NOT NULL
                           AND m.next_due_odometer_km <= odo.latest_odometer_km + 500))
            """ + employee_filter + """
                ORDER BY m.next_due_date NULLS LAST, m.next_due_odometer_km NULLS LAST
                LIMIT %s
            """, tuple([business_id] + employee_params + [limit]))
            due = cur.fetchall()
            followup_filter = employee_filter.replace("m.business_id", "i.business_id").replace(
                "m.vehicle_id", "i.vehicle_id")
            cur.execute("""
                SELECT i.id, i.vehicle_id, v.registration_number, i.inspected_at,
                       i.result, i.notes, i.follow_up_required
                FROM business_vehicle_inspections i
                JOIN business_vehicles v ON v.business_id=i.business_id AND v.id=i.vehicle_id
                WHERE i.business_id=%s AND i.follow_up_required=TRUE
            """ + followup_filter + """
                ORDER BY i.inspected_at DESC, i.id DESC LIMIT %s
            """, tuple([business_id] + employee_params + [limit]))
            followups = cur.fetchall()
            if actor["role"] == "viewer":
                for item in followups:
                    item["notes"] = None
            return jsonify({"maintenance_due": due, "inspection_followups": followups})
    finally:
        conn.close()


@business_ops_bp.get("/api/businesses/<int:business_id>/accessible-vehicles")
@_endpoint
def list_accessible_business_vehicles(business_id):
    conn = _connect()
    try:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            actor = _actor(cur, business_id)
            if not actor:
                return _error("Business not found or access denied.", 404)
            if actor["role"] == "employee":
                cur.execute("""
                    SELECT DISTINCT v.id, v.registration_number, v.make, v.model, v.status
                    FROM business_vehicles v
                    JOIN business_drivers d ON d.business_id=v.business_id
                    WHERE v.business_id=%s AND d.member_id=%s AND d.status='active'
                      AND (
                        EXISTS (SELECT 1 FROM business_vehicle_assignments a
                                WHERE a.business_id=v.business_id AND a.vehicle_id=v.id
                                  AND a.driver_id=d.id AND a.ended_at IS NULL)
                        OR EXISTS (SELECT 1 FROM business_job_assignments ja
                                   WHERE ja.business_id=v.business_id AND ja.vehicle_id=v.id
                                     AND ja.driver_id=d.id AND ja.ended_at IS NULL)
                      )
                    ORDER BY v.registration_number
                """, (business_id, actor["member_id"]))
            else:
                cur.execute("""
                    SELECT id, registration_number, make, model, status
                    FROM business_vehicles WHERE business_id=%s
                    ORDER BY registration_number
                """, (business_id,))
            return jsonify({"vehicles": cur.fetchall()})
    finally:
        conn.close()


# In-app notification inbox and configurable trigger rules.
SUPPORTED_NOTIFICATION_EVENTS = {
    "geofence.entered", "geofence.exited", "tracking.overspeed",
    "job.assigned", "job.status_changed", "vehicle.inspection_failed"
}
NOTIFICATION_ROLES = {"owner", "administrator", "fleet_manager", "employee", "viewer"}
DEFAULT_NOTIFICATION_ROLES = ["owner", "administrator", "fleet_manager"]


@business_ops_bp.get("/api/businesses/<int:business_id>/notifications")
@_endpoint
def list_business_notifications(business_id):
    try:
        limit = min(max(int(request.args.get("limit", "50")), 1), 100)
    except (TypeError, ValueError):
        return _error("Notification limit must be between 1 and 100.", 400)
    unread_only = request.args.get("unread_only", "false").lower() in {"1", "true", "yes"}
    conn = _connect()
    try:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            actor = _actor(cur, business_id)
            if not actor:
                return _error("Business not found or access denied.", 404)
            cur.execute("""
                SELECT id, trigger_event_type, title, body, entity_type, entity_id,
                       created_at, read_at
                FROM business_notifications
                WHERE business_id=%s AND recipient_member_id=%s
                  AND (%s=FALSE OR read_at IS NULL)
                ORDER BY created_at DESC, id DESC LIMIT %s
            """, (business_id, actor["member_id"], unread_only, limit))
            notifications = cur.fetchall()
            cur.execute("""
                SELECT COUNT(*) AS unread_count FROM business_notifications
                WHERE business_id=%s AND recipient_member_id=%s AND read_at IS NULL
            """, (business_id, actor["member_id"]))
            unread_count = cur.fetchone()["unread_count"]
            return jsonify({"notifications": notifications, "unread_count": unread_count})
    finally:
        conn.close()


@business_ops_bp.post("/api/businesses/<int:business_id>/notifications/<int:notification_id>/read")
@_endpoint
def mark_business_notification_read(business_id, notification_id):
    conn = _connect()
    try:
        with conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                actor = _actor(cur, business_id)
                if not actor:
                    return _error("Business not found or access denied.", 404)
                cur.execute("""
                    UPDATE business_notifications
                    SET read_at = COALESCE(read_at, CURRENT_TIMESTAMP)
                    WHERE business_id=%s AND recipient_member_id=%s AND id=%s
                    RETURNING id, read_at
                """, (business_id, actor["member_id"], notification_id))
                notification = cur.fetchone()
                if not notification:
                    return _error("Notification not found.", 404)
                return jsonify({"notification": notification})
    finally:
        conn.close()


@business_ops_bp.post("/api/businesses/<int:business_id>/notifications/read-all")
@_endpoint
def mark_all_business_notifications_read(business_id):
    conn = _connect()
    try:
        with conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                actor = _actor(cur, business_id)
                if not actor:
                    return _error("Business not found or access denied.", 404)
                cur.execute("""
                    UPDATE business_notifications
                    SET read_at = CURRENT_TIMESTAMP
                    WHERE business_id=%s AND recipient_member_id=%s AND read_at IS NULL
                """, (business_id, actor["member_id"]))
                return jsonify({"success": True, "marked_read": cur.rowcount})
    finally:
        conn.close()


@business_ops_bp.get("/api/businesses/<int:business_id>/automation-rules")
@_endpoint
def list_business_automation_rules(business_id):
    conn = _connect()
    try:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            if not _actor(cur, business_id):
                return _error("Business not found or access denied.", 404)
            cur.execute("""
                SELECT trigger_event_type, enabled, recipient_roles, updated_at
                FROM business_automation_rules
                WHERE business_id=%s ORDER BY trigger_event_type
            """, (business_id,))
            existing = {row["trigger_event_type"]: row for row in cur.fetchall()}
            rules = []
            for event_type in sorted(SUPPORTED_NOTIFICATION_EVENTS):
                rules.append(existing.get(event_type) or {
                    "trigger_event_type": event_type,
                    "enabled": True,
                    "recipient_roles": DEFAULT_NOTIFICATION_ROLES,
                    "updated_at": None
                })
            return jsonify({"rules": rules})
    finally:
        conn.close()


@business_ops_bp.patch("/api/businesses/<int:business_id>/automation-rules/<string:event_type>")
@_endpoint
def update_business_automation_rule(business_id, event_type):
    if event_type not in SUPPORTED_NOTIFICATION_EVENTS:
        return _error("Unsupported automation trigger.", 400)
    data = _json_body()
    if not data or set(data) - {"enabled", "recipient_roles"}:
        return _error("Provide supported automation rule fields only.", 400)
    if "enabled" in data and not isinstance(data["enabled"], bool):
        return _error("enabled must be a boolean.", 400)
    roles = data.get("recipient_roles", DEFAULT_NOTIFICATION_ROLES)
    if not isinstance(roles, list) or any(
        not isinstance(role, str) or role not in NOTIFICATION_ROLES for role in roles
    ) or len(set(roles)) != len(roles):
        return _error("recipient_roles must be a unique list of supported business roles.", 400)
    conn = _connect()
    try:
        with conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                actor = _actor(cur, business_id, FLEET_ROLES)
                if not actor:
                    return _error("You do not have permission to manage automation rules.", 403)
                cur.execute("""
                    SELECT enabled, recipient_roles FROM business_automation_rules
                    WHERE business_id=%s AND trigger_event_type=%s FOR UPDATE
                """, (business_id, event_type))
                current = cur.fetchone()
                enabled = data.get("enabled", current["enabled"] if current else True)
                if "recipient_roles" not in data and current:
                    roles = list(current["recipient_roles"])
                cur.execute("""
                    INSERT INTO business_automation_rules
                        (business_id, trigger_event_type, enabled, recipient_roles, created_by)
                    VALUES (%s, %s, %s, %s, %s)
                    ON CONFLICT (business_id, trigger_event_type) DO UPDATE SET
                        enabled=EXCLUDED.enabled, recipient_roles=EXCLUDED.recipient_roles,
                        updated_at=CURRENT_TIMESTAMP
                    RETURNING trigger_event_type, enabled, recipient_roles, updated_at
                """, (business_id, event_type, enabled, roles, actor["id"]))
                rule = cur.fetchone()
                _audit(cur, business_id, actor["id"], "automation.rule_updated",
                       "automation_rule", business_id,
                       {"trigger_event_type": event_type, "enabled": enabled,
                        "recipient_roles": roles})
                return jsonify({"rule": rule})
    finally:
        conn.close()

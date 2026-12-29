"""Business fleet operations endpoints added without changing legacy business routes."""
import os
from datetime import date
from functools import wraps
from urllib.parse import urlsplit

import psycopg2
from flask import Blueprint, current_app, jsonify, request, session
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

"""PostgreSQL integration tests for the additive business fleet operations API.

These tests require a disposable PostgreSQL database. The CI workflow supplies
one; never point this test suite at a production or shared staging database.
"""
import os
import unittest
import hashlib
from datetime import datetime, timedelta, timezone

import psycopg2
from flask import Flask

import business
from business_operations import business_ops_bp
from migrations import runner


class BusinessOperationsIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        required = ("PGHOST", "PGDATABASE", "PGUSER", "PGPASSWORD")
        missing = [name for name in required if not os.getenv(name)]
        if missing:
            raise unittest.SkipTest("PostgreSQL test database not configured: " + ", ".join(missing))
        if os.getenv("BOBSAVE_TEST_DATABASE") != "1" or os.getenv("PGDATABASE") != "bobsave_test":
            raise RuntimeError(
                "Refusing destructive schema reset: set BOBSAVE_TEST_DATABASE=1 "
                "and use the dedicated bobsave_test database only."
            )

        cls.conn = psycopg2.connect(
            host=os.getenv("PGHOST"), database=os.getenv("PGDATABASE"),
            user=os.getenv("PGUSER"), password=os.getenv("PGPASSWORD"),
            port=os.getenv("PGPORT", "5432"),
        )
        cls.conn.autocommit = True
        with cls.conn.cursor() as cur:
            cur.execute("DROP SCHEMA public CASCADE")
            cur.execute("CREATE SCHEMA public")
            cur.execute("""
                CREATE TABLE users (
                    id SERIAL PRIMARY KEY,
                    email VARCHAR(255) UNIQUE NOT NULL
                )
            """)
            cur.execute("""
                INSERT INTO users (email) VALUES
                    ('owner@example.test'), ('viewer@example.test'),
                    ('other@example.test')
            """)
        business.ensure_business_schema()
        if runner.preflight() != 0:
            raise RuntimeError("Fresh business schema did not pass migration preflight.")
        runner.apply()

        cls.app = Flask(__name__)
        cls.app.secret_key = "integration-test-only"
        cls.app.register_blueprint(business.business_bp)
        cls.app.register_blueprint(business_ops_bp)
        cls.app.config.update(TESTING=True, SERVER_NAME="localhost")
        cls.client = cls.app.test_client()

        with cls.conn.cursor() as cur:
            cur.execute("""
                INSERT INTO business_accounts (name, owner_user_id)
                VALUES ('Alpha Fleet', 1), ('Beta Fleet', 3)
                RETURNING id
            """)
            cls.business_a, cls.business_b = [row[0] for row in cur.fetchall()]
            cur.execute("""
                INSERT INTO business_members (business_id, user_id, role)
                VALUES (%s, 1, 'owner'), (%s, 2, 'viewer'), (%s, 3, 'owner')
                RETURNING id
            """, (cls.business_a, cls.business_a, cls.business_b))
            cls.owner_member, cls.viewer_member, cls.other_member = [row[0] for row in cur.fetchall()]
            cur.execute("""
                INSERT INTO business_vehicles (business_id, registration_number)
                VALUES (%s, 'KAA001A'), (%s, 'KBB002B')
                RETURNING id
            """, (cls.business_a, cls.business_b))
            cls.vehicle_a, cls.vehicle_b = [row[0] for row in cur.fetchall()]
            cur.execute("""
                INSERT INTO business_devices (business_id, device_name, imei)
                VALUES (%s, 'Tracker A', '12345678901234')
                RETURNING id
            """, (cls.business_a,))
            cls.device_a = cur.fetchone()[0]

    @classmethod
    def tearDownClass(cls):
        if getattr(cls, "conn", None):
            cls.conn.close()

    def setUp(self):
        with self.conn.cursor() as cur:
            cur.execute("""
                UPDATE business_vehicle_assignments
                SET ended_at = CURRENT_TIMESTAMP
                WHERE business_id = %s AND ended_at IS NULL
            """, (self.business_a,))
            cur.execute("""
                UPDATE business_vehicles SET status = 'active'
                WHERE business_id = %s
            """, (self.business_a,))
            cur.execute("""
                UPDATE business_job_assignments
                SET ended_at = CURRENT_TIMESTAMP
                WHERE business_id = %s AND ended_at IS NULL
            """, (self.business_a,))

    def request_as(self, user_id, method, path, json=None):
        with self.client.session_transaction() as sess:
            sess["user_id"] = user_id
        headers = {"Origin": "http://localhost"} if method in {"post", "patch", "put", "delete"} else {}
        return getattr(self.client, method)(path, json=json, headers=headers)

    def test_unauthenticated_request_is_rejected(self):
        with self.client.session_transaction() as sess:
            sess.clear()
        response = self.client.get(f"/api/businesses/{self.business_a}/drivers")
        self.assertEqual(response.status_code, 401)

    def test_viewer_can_read_but_cannot_create_driver(self):
        response = self.request_as(2, "get", f"/api/businesses/{self.business_a}/drivers")
        self.assertEqual(response.status_code, 200)
        response = self.request_as(2, "post", f"/api/businesses/{self.business_a}/drivers",
                                   {"full_name": "Restricted Driver"})
        self.assertEqual(response.status_code, 403)

    def test_driver_creation_and_license_visibility(self):
        created = self.request_as(1, "post", f"/api/businesses/{self.business_a}/drivers", {
            "full_name": "Test Driver", "license_number": "abc123",
            "license_expiry": "2027-12-31", "member_id": self.owner_member,
        })
        self.assertEqual(created.status_code, 201, created.get_json())
        driver_id = created.get_json()["driver"]["id"]

        owner_view = self.request_as(1, "get",
                                     f"/api/businesses/{self.business_a}/drivers/{driver_id}")
        viewer_view = self.request_as(2, "get",
                                      f"/api/businesses/{self.business_a}/drivers/{driver_id}")
        self.assertEqual(owner_view.get_json()["driver"]["license_number"], "ABC123")
        self.assertIsNone(viewer_view.get_json()["driver"]["license_number"])
        self.assertIsNone(viewer_view.get_json()["driver"]["license_expiry"])

    def test_cross_business_driver_and_vehicle_access_is_denied(self):
        response = self.request_as(1, "get",
                                   f"/api/businesses/{self.business_b}/vehicles/{self.vehicle_b}")
        self.assertEqual(response.status_code, 404)
        response = self.request_as(1, "patch",
                                   f"/api/businesses/{self.business_a}/devices/{self.device_a}",
                                   {"vehicle_id": self.vehicle_b})
        self.assertEqual(response.status_code, 400)

    def test_assignment_lifecycle_blocks_vehicle_deactivation(self):
        driver = self.request_as(1, "post", f"/api/businesses/{self.business_a}/drivers",
                                  {"full_name": "Assignment Driver"})
        self.assertEqual(driver.status_code, 201, driver.get_json())
        driver_id = driver.get_json()["driver"]["id"]

        assignment = self.request_as(1, "post", f"/api/businesses/{self.business_a}/assignments",
                                      {"vehicle_id": self.vehicle_a, "driver_id": driver_id})
        self.assertEqual(assignment.status_code, 201, assignment.get_json())

        blocked = self.request_as(1, "patch",
                                  f"/api/businesses/{self.business_a}/vehicles/{self.vehicle_a}/status",
                                  {"status": "maintenance"})
        self.assertEqual(blocked.status_code, 409)

        assignment_id = assignment.get_json()["assignment"]["id"]
        ended = self.request_as(1, "post",
                                f"/api/businesses/{self.business_a}/assignments/{assignment_id}/end")
        self.assertEqual(ended.status_code, 200)

        changed = self.request_as(1, "patch",
                                  f"/api/businesses/{self.business_a}/vehicles/{self.vehicle_a}/status",
                                  {"status": "maintenance"})
        self.assertEqual(changed.status_code, 200)

    def test_assignment_rejects_cross_business_vehicle(self):
        driver = self.request_as(1, "post", f"/api/businesses/{self.business_a}/drivers",
                                  {"full_name": "Cross Tenant Driver"})
        driver_id = driver.get_json()["driver"]["id"]
        response = self.request_as(1, "post", f"/api/businesses/{self.business_a}/assignments",
                                   {"vehicle_id": self.vehicle_b, "driver_id": driver_id})
        self.assertEqual(response.status_code, 400)

    def test_business_activity_is_scoped_to_membership(self):
        created = self.request_as(1, "post", f"/api/businesses/{self.business_a}/drivers",
                                  {"full_name": "Activity Test Driver"})
        self.assertEqual(created.status_code, 201)
        owner_activity = self.request_as(1, "get", f"/api/businesses/{self.business_a}/activity")
        self.assertEqual(owner_activity.status_code, 200)
        self.assertTrue(any(item["action"] == "driver.created"
                            for item in owner_activity.get_json()["activity"]))
        viewer_activity = self.request_as(2, "get", f"/api/businesses/{self.business_a}/activity")
        self.assertEqual(viewer_activity.status_code, 200)
        cross_business = self.request_as(1, "get", f"/api/businesses/{self.business_b}/activity")
        self.assertEqual(cross_business.status_code, 404)

    def test_driver_cannot_be_deactivated_while_assigned(self):
        driver = self.request_as(1, "post", f"/api/businesses/{self.business_a}/drivers",
                                  {"full_name": "Active Assignment Driver"})
        self.assertEqual(driver.status_code, 201)
        driver_id = driver.get_json()["driver"]["id"]
        assignment = self.request_as(1, "post", f"/api/businesses/{self.business_a}/assignments",
                                      {"vehicle_id": self.vehicle_a, "driver_id": driver_id})
        self.assertEqual(assignment.status_code, 201)
        response = self.request_as(1, "patch",
                                   f"/api/businesses/{self.business_a}/drivers/{driver_id}/status",
                                   {"status": "inactive"})
        self.assertEqual(response.status_code, 409)

    def test_migration_apply_is_idempotent(self):
        runner.apply()

    def test_database_rejects_cross_business_device_vehicle_link(self):
        with self.conn.cursor() as cur:
            with self.assertRaises(psycopg2.errors.ForeignKeyViolation):
                cur.execute("""
                    INSERT INTO business_devices (business_id, vehicle_id, device_name)
                    VALUES (%s, %s, 'Invalid Cross-Tenant Tracker')
                """, (self.business_a, self.vehicle_b))


    def test_geofence_entry_exit_and_out_of_order_points(self):
        fence_response = self.request_as(1, "post",
            f"/api/businesses/{self.business_a}/geofences", {
                "name": "Main depot", "center_latitude": 0, "center_longitude": 0,
                "radius_m": 1000
            })
        self.assertEqual(fence_response.status_code, 201, fence_response.get_json())
        fence_id = fence_response.get_json()["geofence"]["id"]

        token = "gps-test-token-" + ("x" * 50)
        token_hash = hashlib.sha256(token.encode("utf-8")).hexdigest()
        with self.conn.cursor() as cur:
            cur.execute("UPDATE business_devices SET api_token_hash=%s WHERE id=%s",
                        (token_hash, self.device_a))

        base_time = datetime.now(timezone.utc) - timedelta(minutes=2)
        headers = {"Authorization": "Bearer " + token}
        with self.conn.cursor() as cur:
            cur.execute("""
                UPDATE business_device_locations
                SET received_at = CURRENT_TIMESTAMP - INTERVAL '2 seconds'
                WHERE business_device_id = %s
            """, (self.device_a,))
        inside = self.client.post(
            f"/api/business-device-telemetry/{self.device_a}/location",
            json={"latitude": 0.001, "longitude": 0.001,
                  "recorded_at": base_time.isoformat()},
            headers=headers
        )
        self.assertEqual(inside.status_code, 201, inside.get_json())

        # Simulate elapsed receiver time without making the test sleep.
        with self.conn.cursor() as cur:
            cur.execute("""
                UPDATE business_device_locations
                SET received_at = CURRENT_TIMESTAMP - INTERVAL '2 seconds'
                WHERE business_device_id = %s
            """, (self.device_a,))
        outside_time = base_time + timedelta(seconds=10)
        outside = self.client.post(
            f"/api/business-device-telemetry/{self.device_a}/location",
            json={"latitude": 0.02, "longitude": 0.02,
                  "recorded_at": outside_time.isoformat()},
            headers=headers
        )
        self.assertEqual(outside.status_code, 201, outside.get_json())

        # A late point inside the fence must not rewind the state or emit a false entry.
        with self.conn.cursor() as cur:
            cur.execute("""
                UPDATE business_device_locations
                SET received_at = CURRENT_TIMESTAMP - INTERVAL '2 seconds'
                WHERE business_device_id = %s
            """, (self.device_a,))
        stale = self.client.post(
            f"/api/business-device-telemetry/{self.device_a}/location",
            json={"latitude": 0.001, "longitude": 0.001,
                  "recorded_at": (base_time + timedelta(seconds=5)).isoformat()},
            headers=headers
        )
        self.assertEqual(stale.status_code, 201, stale.get_json())

        events = self.request_as(1, "get",
            f"/api/businesses/{self.business_a}/tracking-events")
        self.assertEqual(events.status_code, 200, events.get_json())
        transitions = [e["event_type"] for e in events.get_json()["events"]
                       if e["geofence_id"] == fence_id]
        self.assertEqual(transitions, ["geofence.exited", "geofence.entered"])
        notifications = self.request_as(1, "get",
            f"/api/businesses/{self.business_a}/notifications")
        notified_types = [n["trigger_event_type"] for n in notifications.get_json()["notifications"]]
        self.assertIn("geofence.entered", notified_types)
        self.assertIn("geofence.exited", notified_types)

        cross_business = self.request_as(3, "get",
            f"/api/businesses/{self.business_b}/tracking-events")
        self.assertEqual(cross_business.status_code, 200)
        self.assertEqual(cross_business.get_json()["events"], [])

    def test_geofence_permissions_and_validation(self):
        invalid = self.request_as(1, "post",
            f"/api/businesses/{self.business_a}/geofences", {
                "name": "Too small", "center_latitude": 0, "center_longitude": 0,
                "radius_m": 5
            })
        self.assertEqual(invalid.status_code, 400)
        forbidden = self.request_as(2, "post",
            f"/api/businesses/{self.business_a}/geofences", {
                "name": "Viewer fence", "center_latitude": 0,
                "center_longitude": 0, "radius_m": 500
            })
        self.assertEqual(forbidden.status_code, 403)
        cross_business = self.request_as(1, "get",
            f"/api/businesses/{self.business_b}/geofences")
        self.assertEqual(cross_business.status_code, 404)


    def test_configured_overspeed_events_obey_cooldown(self):
        settings = self.request_as(1, "patch",
            f"/api/businesses/{self.business_a}/tracking-settings",
            {"speed_limit_kph": 80, "overspeed_cooldown_seconds": 300})
        self.assertEqual(settings.status_code, 200, settings.get_json())

        token = "speed-test-token-" + ("y" * 50)
        token_hash = hashlib.sha256(token.encode("utf-8")).hexdigest()
        with self.conn.cursor() as cur:
            cur.execute("UPDATE business_devices SET api_token_hash=%s WHERE id=%s",
                        (token_hash, self.device_a))
        base_time = datetime.now(timezone.utc) - timedelta(minutes=10)
        headers = {"Authorization": "Bearer " + token}

        def send_point(seconds_after):
            with self.conn.cursor() as cur:
                cur.execute("""
                    UPDATE business_device_locations
                    SET received_at = CURRENT_TIMESTAMP - INTERVAL '2 seconds'
                    WHERE business_device_id = %s
                """, (self.device_a,))
            return self.client.post(
                f"/api/business-device-telemetry/{self.device_a}/location",
                json={"latitude": 0, "longitude": 0, "speed_kph": 92,
                      "recorded_at": (base_time + timedelta(seconds=seconds_after)).isoformat()},
                headers=headers
            )

        first = send_point(0)
        self.assertEqual(first.status_code, 201, first.get_json())
        suppressed = send_point(120)
        self.assertEqual(suppressed.status_code, 201, suppressed.get_json())
        after_cooldown = send_point(301)
        self.assertEqual(after_cooldown.status_code, 201, after_cooldown.get_json())

        events = self.request_as(1, "get",
            f"/api/businesses/{self.business_a}/tracking-events")
        self.assertEqual(events.status_code, 200, events.get_json())
        overspeed = [e for e in events.get_json()["events"]
                     if e["event_type"] == "tracking.overspeed"]
        self.assertEqual(len(overspeed), 2)
        self.assertTrue(all(e["geofence_id"] is None for e in overspeed))
        notifications = self.request_as(1, "get",
            f"/api/businesses/{self.business_a}/notifications")
        self.assertEqual(notifications.status_code, 200)
        self.assertIn("tracking.overspeed",
                      [n["trigger_event_type"] for n in notifications.get_json()["notifications"]])

    def test_tracking_settings_patch_preserves_omitted_values(self):
        first = self.request_as(1, "patch",
            f"/api/businesses/{self.business_a}/tracking-settings",
            {"speed_limit_kph": 90, "overspeed_cooldown_seconds": 600})
        self.assertEqual(first.status_code, 200)
        second = self.request_as(1, "patch",
            f"/api/businesses/{self.business_a}/tracking-settings",
            {"overspeed_cooldown_seconds": 900})
        self.assertEqual(second.status_code, 200)
        self.assertEqual(float(second.get_json()["settings"]["speed_limit_kph"]), 90)
        self.assertEqual(second.get_json()["settings"]["overspeed_cooldown_seconds"], 900)


    def test_dispatch_job_lifecycle_and_assignment_history(self):
        created = self.request_as(1, "post", f"/api/businesses/{self.business_a}/jobs", {
            "title": "Deliver equipment", "customer_name": "Test Customer",
            "customer_phone": "+254700000000", "pickup_address": "Depot",
            "destination_address": "Customer site", "priority": "high",
            "scheduled_start_at": (datetime.now(timezone.utc) + timedelta(hours=2)).isoformat()
        })
        self.assertEqual(created.status_code, 201, created.get_json())
        job = created.get_json()["job"]
        self.assertEqual(job["status"], "draft")
        self.assertTrue(job["job_number"].startswith("JOB-"))
        job_id = job["id"]

        scheduled = self.request_as(1, "post",
            f"/api/businesses/{self.business_a}/jobs/{job_id}/schedule")
        self.assertEqual(scheduled.status_code, 200, scheduled.get_json())

        driver = self.request_as(1, "post", f"/api/businesses/{self.business_a}/drivers",
                                  {"full_name": "Dispatch Driver"})
        self.assertEqual(driver.status_code, 201)
        assignment = self.request_as(1, "post",
            f"/api/businesses/{self.business_a}/jobs/{job_id}/assign",
            {"driver_id": driver.get_json()["driver"]["id"], "vehicle_id": self.vehicle_a})
        self.assertEqual(assignment.status_code, 201, assignment.get_json())

        accepted = self.request_as(1, "post",
            f"/api/businesses/{self.business_a}/jobs/{job_id}/status", {"status": "accepted"})
        self.assertEqual(accepted.status_code, 200)
        started = self.request_as(1, "post",
            f"/api/businesses/{self.business_a}/jobs/{job_id}/status", {"status": "in_progress"})
        self.assertEqual(started.status_code, 200)
        completed = self.request_as(1, "post",
            f"/api/businesses/{self.business_a}/jobs/{job_id}/status", {"status": "completed"})
        self.assertEqual(completed.status_code, 200)

        detail = self.request_as(1, "get",
            f"/api/businesses/{self.business_a}/jobs/{job_id}")
        self.assertEqual(detail.status_code, 200, detail.get_json())
        self.assertEqual(detail.get_json()["job"]["status"], "completed")
        self.assertEqual(detail.get_json()["job"]["driver_name"], "Dispatch Driver")
        event_types = [e["event_type"] for e in detail.get_json()["events"]]
        self.assertIn("job.created", event_types)
        self.assertIn("job.assigned", event_types)
        self.assertIn("job.status_changed", event_types)
        with self.conn.cursor() as cur:
            cur.execute("""
                SELECT COUNT(*) FROM business_job_assignments
                WHERE business_id=%s AND job_id=%s AND ended_at IS NULL
            """, (self.business_a, job_id))
            self.assertEqual(cur.fetchone()[0], 0)

    def test_dispatch_job_assignment_conflict_and_cross_business_isolation(self):
        def create_scheduled_job(title):
            response = self.request_as(1, "post",
                f"/api/businesses/{self.business_a}/jobs", {"title": title})
            self.assertEqual(response.status_code, 201, response.get_json())
            job_id = response.get_json()["job"]["id"]
            scheduled = self.request_as(1, "post",
                f"/api/businesses/{self.business_a}/jobs/{job_id}/schedule")
            self.assertEqual(scheduled.status_code, 200)
            return job_id

        first_job = create_scheduled_job("First delivery")
        second_job = create_scheduled_job("Second delivery")
        driver = self.request_as(1, "post", f"/api/businesses/{self.business_a}/drivers",
                                  {"full_name": "Shared Vehicle Driver"})
        driver_id = driver.get_json()["driver"]["id"]
        first_assignment = self.request_as(1, "post",
            f"/api/businesses/{self.business_a}/jobs/{first_job}/assign",
            {"driver_id": driver_id, "vehicle_id": self.vehicle_a})
        self.assertEqual(first_assignment.status_code, 201)
        conflict = self.request_as(1, "post",
            f"/api/businesses/{self.business_a}/jobs/{second_job}/assign",
            {"driver_id": driver_id, "vehicle_id": self.vehicle_a})
        self.assertEqual(conflict.status_code, 409)

        other_job = self.request_as(3, "post", f"/api/businesses/{self.business_b}/jobs",
                                    {"title": "Beta delivery"})
        self.assertEqual(other_job.status_code, 201)
        denied = self.request_as(1, "get",
            f"/api/businesses/{self.business_b}/jobs/{other_job.get_json()['job']['id']}")
        self.assertEqual(denied.status_code, 404)

    def test_employee_can_only_access_and_accept_assigned_jobs(self):
        with self.conn.cursor() as cur:
            cur.execute("UPDATE business_members SET role='employee' WHERE id=%s",
                        (self.viewer_member,))
        try:
            driver = self.request_as(1, "post", f"/api/businesses/{self.business_a}/drivers",
                {"full_name": "Linked Driver", "member_id": self.viewer_member})
            self.assertEqual(driver.status_code, 201, driver.get_json())
            assigned_job = self.request_as(1, "post",
                f"/api/businesses/{self.business_a}/jobs", {"title": "Assigned employee job"})
            unassigned_job = self.request_as(1, "post",
                f"/api/businesses/{self.business_a}/jobs", {"title": "Unassigned job"})
            self.assertEqual(assigned_job.status_code, 201)
            self.assertEqual(unassigned_job.status_code, 201)
            job_id = assigned_job.get_json()["job"]["id"]
            self.request_as(1, "post",
                f"/api/businesses/{self.business_a}/jobs/{job_id}/schedule")
            assignment = self.request_as(1, "post",
                f"/api/businesses/{self.business_a}/jobs/{job_id}/assign",
                {"driver_id": driver.get_json()["driver"]["id"], "vehicle_id": self.vehicle_a})
            self.assertEqual(assignment.status_code, 201)
            driver_notifications = self.request_as(2, "get",
                f"/api/businesses/{self.business_a}/notifications?unread_only=true")
            self.assertIn("job.assigned",
                          [n["trigger_event_type"] for n in driver_notifications.get_json()["notifications"]])
            driver_notification_id = driver_notifications.get_json()["notifications"][0]["id"]
            denied_read = self.request_as(1, "post",
                f"/api/businesses/{self.business_a}/notifications/{driver_notification_id}/read", {})
            self.assertEqual(denied_read.status_code, 404)
            marked = self.request_as(2, "post",
                f"/api/businesses/{self.business_a}/notifications/{driver_notification_id}/read", {})
            self.assertEqual(marked.status_code, 200)

            visible = self.request_as(2, "get", f"/api/businesses/{self.business_a}/jobs")
            self.assertEqual(visible.status_code, 200)
            self.assertEqual([j["id"] for j in visible.get_json()["jobs"]], [job_id])
            denied = self.request_as(2, "get",
                f"/api/businesses/{self.business_a}/jobs/{unassigned_job.get_json()['job']['id']}")
            self.assertEqual(denied.status_code, 404)
            accepted = self.request_as(2, "post",
                f"/api/businesses/{self.business_a}/jobs/{job_id}/status", {"status": "accepted"})
            self.assertEqual(accepted.status_code, 200, accepted.get_json())
            started = self.request_as(2, "post",
                f"/api/businesses/{self.business_a}/jobs/{job_id}/status", {"status": "in_progress"})
            self.assertEqual(started.status_code, 200, started.get_json())
            completed = self.request_as(2, "post",
                f"/api/businesses/{self.business_a}/jobs/{job_id}/status", {"status": "completed"})
            self.assertEqual(completed.status_code, 200, completed.get_json())
            historical = self.request_as(2, "get",
                f"/api/businesses/{self.business_a}/jobs/{job_id}")
            self.assertEqual(historical.status_code, 200, historical.get_json())
            self.assertEqual(len(historical.get_json()["assignment_history"]), 1)
            self.assertIsNotNone(historical.get_json()["assignment_history"][0]["ended_at"])
        finally:
            with self.conn.cursor() as cur:
                cur.execute("UPDATE business_members SET role='viewer' WHERE id=%s",
                            (self.viewer_member,))


    def test_dispatch_job_rejects_invalid_schedule_and_partial_coordinates(self):
        partial_location = self.request_as(1, "post",
            f"/api/businesses/{self.business_a}/jobs", {
                "title": "Bad location", "pickup_latitude": -1.2
            })
        self.assertEqual(partial_location.status_code, 400)

        start = datetime.now(timezone.utc) + timedelta(hours=2)
        end = start + timedelta(hours=1)
        created = self.request_as(1, "post",
            f"/api/businesses/{self.business_a}/jobs", {
                "title": "Schedule validation", "scheduled_start_at": start.isoformat(),
                "scheduled_end_at": end.isoformat()
            })
        self.assertEqual(created.status_code, 201)
        job_id = created.get_json()["job"]["id"]
        invalid_update = self.request_as(1, "patch",
            f"/api/businesses/{self.business_a}/jobs/{job_id}", {
                "scheduled_end_at": (start - timedelta(minutes=1)).isoformat()
            })
        self.assertEqual(invalid_update.status_code, 400)


    def test_vehicle_maintenance_inspection_and_expense_records(self):
        today = datetime.now(timezone.utc).date()
        due_date = today + timedelta(days=20)
        maintenance = self.request_as(1, "post",
            f"/api/businesses/{self.business_a}/vehicles/{self.vehicle_a}/maintenance", {
                "service_category": "scheduled_service",
                "description": "Routine 10,000 km service",
                "service_provider": "Local workshop",
                "service_date": today.isoformat(),
                "odometer_km": 5000,
                "next_due_date": due_date.isoformat(),
                "next_due_odometer_km": 10000,
                "cost": "2500.00", "currency_code": "KES"
            })
        self.assertEqual(maintenance.status_code, 201, maintenance.get_json())

        viewer_history = self.request_as(2, "get",
            f"/api/businesses/{self.business_a}/vehicles/{self.vehicle_a}/maintenance")
        self.assertEqual(viewer_history.status_code, 200)
        self.assertEqual(len(viewer_history.get_json()["maintenance"]), 1)

        summary = self.request_as(1, "get",
            f"/api/businesses/{self.business_a}/vehicle-lifecycle-summary")
        self.assertEqual(summary.status_code, 200, summary.get_json())
        self.assertEqual(summary.get_json()["maintenance_due"][0]["due_status"], "due_soon")

        failed_inspection = self.request_as(1, "post",
            f"/api/businesses/{self.business_a}/vehicles/{self.vehicle_a}/inspections", {
                "result": "fail", "odometer_km": 5100,
                "checklist": ["Tyres", "Brakes", "Lights"],
                "notes": "Brake pads need replacement"
            })
        self.assertEqual(failed_inspection.status_code, 201, failed_inspection.get_json())
        self.assertTrue(failed_inspection.get_json()["inspection"]["follow_up_required"])
        notifications = self.request_as(1, "get",
            f"/api/businesses/{self.business_a}/notifications")
        self.assertIn("vehicle.inspection_failed",
                      [n["trigger_event_type"] for n in notifications.get_json()["notifications"]])
        viewer_inspections = self.request_as(2, "get",
            f"/api/businesses/{self.business_a}/vehicles/{self.vehicle_a}/inspections")
        self.assertEqual(viewer_inspections.status_code, 200)
        self.assertIsNone(viewer_inspections.get_json()["inspections"][0]["notes"])

        invalid_maintenance = self.request_as(1, "post",
            f"/api/businesses/{self.business_a}/vehicles/{self.vehicle_a}/maintenance", {
                "description": "Missing currency", "service_date": today.isoformat(),
                "currency_code": "KES"
            })
        self.assertEqual(invalid_maintenance.status_code, 400)

        fuel = self.request_as(1, "post", f"/api/businesses/{self.business_a}/expenses", {
            "vehicle_id": self.vehicle_a, "category": "fuel",
            "expense_date": today.isoformat(), "vendor": "Fuel station",
            "amount": "3000.00", "currency_code": "KES",
            "fuel_litres": "20", "fuel_unit_price": "150",
            "odometer_km": "5100", "reference": "FUEL-001"
        })
        self.assertEqual(fuel.status_code, 201, fuel.get_json())
        self.assertEqual(fuel.get_json()["expense"]["category"], "fuel")

        invalid_nonfuel = self.request_as(1, "post",
            f"/api/businesses/{self.business_a}/expenses", {
                "vehicle_id": self.vehicle_a, "category": "tolls_parking",
                "expense_date": today.isoformat(), "amount": "100",
                "currency_code": "KES", "fuel_litres": "1", "fuel_unit_price": "100"
            })
        self.assertEqual(invalid_nonfuel.status_code, 400)

        viewer_expenses = self.request_as(2, "get",
            f"/api/businesses/{self.business_a}/expenses")
        self.assertEqual(viewer_expenses.status_code, 200)
        self.assertGreaterEqual(len(viewer_expenses.get_json()["expenses"]), 1)
        self.assertTrue(all(item["reference"] is None
                            for item in viewer_expenses.get_json()["expenses"]))

        cross_business = self.request_as(1, "get",
            f"/api/businesses/{self.business_a}/vehicles/{self.vehicle_b}/maintenance")
        self.assertEqual(cross_business.status_code, 404)

    def test_employee_can_record_inspection_for_assigned_vehicle_only(self):
        with self.conn.cursor() as cur:
            cur.execute("UPDATE business_members SET role='employee' WHERE id=%s",
                        (self.viewer_member,))
        try:
            driver = self.request_as(1, "post", f"/api/businesses/{self.business_a}/drivers",
                {"full_name": "Inspection Driver", "member_id": self.viewer_member})
            self.assertEqual(driver.status_code, 201)
            driver_id = driver.get_json()["driver"]["id"]
            with self.conn.cursor() as cur:
                cur.execute("""
                    INSERT INTO business_vehicle_assignments
                        (business_id, vehicle_id, driver_id, assigned_by)
                    VALUES (%s, %s, %s, 1)
                """, (self.business_a, self.vehicle_a, driver_id))
            inspection = self.request_as(2, "post",
                f"/api/businesses/{self.business_a}/vehicles/{self.vehicle_a}/inspections", {
                    "result": "pass", "checklist": ["Tyres", "Brakes"]
                })
            self.assertEqual(inspection.status_code, 201, inspection.get_json())
            fuel_expense = self.request_as(2, "post",
                f"/api/businesses/{self.business_a}/expenses", {
                    "vehicle_id": self.vehicle_a, "category": "fuel",
                    "expense_date": datetime.now(timezone.utc).date().isoformat(),
                    "amount": "1200", "currency_code": "KES",
                    "fuel_litres": "8", "fuel_unit_price": "150"
                })
            self.assertEqual(fuel_expense.status_code, 201, fuel_expense.get_json())
            denied = self.request_as(2, "post",
                f"/api/businesses/{self.business_a}/vehicles/{self.vehicle_b}/inspections", {
                    "result": "pass", "checklist": []
                })
            self.assertEqual(denied.status_code, 404)
        finally:
            with self.conn.cursor() as cur:
                cur.execute("UPDATE business_members SET role='viewer' WHERE id=%s",
                            (self.viewer_member,))


    def test_notification_rules_are_role_protected_and_configurable(self):
        rules = self.request_as(1, "get",
            f"/api/businesses/{self.business_a}/automation-rules")
        self.assertEqual(rules.status_code, 200)
        speed_rule = next(r for r in rules.get_json()["rules"]
                          if r["trigger_event_type"] == "tracking.overspeed")
        self.assertTrue(speed_rule["enabled"])

        updated = self.request_as(1, "patch",
            f"/api/businesses/{self.business_a}/automation-rules/tracking.overspeed", {
                "enabled": False, "recipient_roles": ["owner", "fleet_manager"]
            })
        self.assertEqual(updated.status_code, 200, updated.get_json())
        self.assertFalse(updated.get_json()["rule"]["enabled"])

        invalid = self.request_as(1, "patch",
            f"/api/businesses/{self.business_a}/automation-rules/job.assigned", {
                "recipient_roles": ["superuser"]
            })
        self.assertEqual(invalid.status_code, 400)

        forbidden = self.request_as(2, "patch",
            f"/api/businesses/{self.business_a}/automation-rules/job.assigned", {
                "enabled": False
            })
        self.assertEqual(forbidden.status_code, 403)

if __name__ == "__main__":
    unittest.main()

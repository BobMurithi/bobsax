"""PostgreSQL integration tests for the additive business fleet operations API.

These tests require a disposable PostgreSQL database. The CI workflow supplies
one; never point this test suite at a production or shared staging database.
"""
import os
import unittest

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


if __name__ == "__main__":
    unittest.main()

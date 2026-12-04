import unittest

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import models  # noqa: F401
from database import Base, get_db
from models import User
from routers.auth_router import router


class LoginUsersTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine(
            "sqlite://",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        Base.metadata.create_all(self.engine)
        self.Session = sessionmaker(bind=self.engine)
        self.db = self.Session()
        self.db.add_all([
            User(username="active-user", role="operator", department="Kesish", is_active=True),
            User(username="disabled-user", role="operator", department="Kesish", is_active=False),
        ])
        self.db.commit()
        app = FastAPI()
        app.include_router(router)
        app.dependency_overrides[get_db] = self._db
        self.client = TestClient(app)

    def tearDown(self):
        self.db.close()

    def _db(self):
        try:
            yield self.db
        finally:
            pass

    def test_login_users_is_public_and_lists_only_active_users(self):
        response = self.client.get("/auth/login-users")
        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertEqual([row["username"] for row in payload], ["active-user"])
        self.assertEqual(payload[0]["role"], "operator")
        self.assertNotIn("password", payload[0])
        self.assertNotIn("password_hash", payload[0])
        self.assertEqual(self.db.query(User).count(), 2)


if __name__ == "__main__":
    unittest.main()

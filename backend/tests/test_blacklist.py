import os
import sys
import unittest
from pathlib import Path

from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import sessionmaker


BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))
os.environ["SQLALCHEMY_DATABASE_URL"] = "sqlite:///:memory:"

import models  # noqa: E402
from database import Base  # noqa: E402
from policy import get_policy_rules  # noqa: E402
from routers import blacklist  # noqa: E402


@compiles(JSONB, "sqlite")
def compile_jsonb_for_sqlite(_type, _compiler, **_kwargs):
    return "TEXT"


class BlacklistTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine("sqlite:///:memory:")
        Base.metadata.create_all(self.engine)
        self.session = sessionmaker(bind=self.engine)()
        self.admin = models.User(
            first_name="System",
            last_name="Admin",
            email="admin@example.com",
            password="hashed",
        )
        self.rule = models.BlacklistedApp(
            app_name="Notepad",
            description="Initial description",
            match_type="process_name",
            match_value="notepad",
            enabled=True,
        )
        self.other_rule = models.BlacklistedApp(
            app_name="Calculator",
            match_type="process_name",
            match_value="calculator",
            enabled=True,
        )
        self.session.add_all([self.admin, self.rule, self.other_rule])
        self.session.commit()

    def tearDown(self):
        self.session.close()
        self.engine.dispose()

    def test_legacy_website_rows_are_excluded_from_admin_and_agent(self):
        website = models.BlacklistedApp(
            app_name="Old website",
            match_type="website_domain",
            match_value="example.com",
            enabled=True,
        )
        self.session.add(website)
        self.session.commit()

        expected_ids = {self.rule.id, self.other_rule.id}
        self.assertEqual({row["id"] for row in get_policy_rules(self.session)}, expected_ids)
        admin_rules = blacklist.get_all(self.admin, self.session)["data"]
        self.assertEqual({row["id"] for row in admin_rules}, expected_ids)

    def test_website_creation_is_rejected(self):
        with self.assertRaises(HTTPException) as raised:
            blacklist.create(
                blacklist.BlacklistCreate(app_name="Bad website", match_type="website_domain",
                                          match_value="example.com"), self.admin, self.session,
            )
        self.assertEqual(raised.exception.status_code, 422)
        self.assertIsNone(self.session.query(models.BlacklistedApp).filter_by(app_name="Bad website").first())

    def test_legacy_window_rule_is_visible_but_inactive_and_can_be_converted(self):
        legacy = models.BlacklistedApp(
            app_name="Old title", match_type="window_title", match_value="Some window", enabled=True,
        )
        self.session.add(legacy)
        self.session.commit()
        self.assertNotIn(legacy.id, {row["id"] for row in get_policy_rules(self.session)})
        row = next(row for row in blacklist.get_all(self.admin, self.session)["data"] if row["id"] == legacy.id)
        self.assertFalse(row["enforceable"])
        with self.assertRaises(HTTPException):
            blacklist.update(legacy.id, blacklist.BlacklistUpdate(enabled=True), self.admin, self.session)
        blacklist.update(
            legacy.id, blacklist.BlacklistUpdate(match_type="process_name", match_value="Notepad.exe"),
            self.admin, self.session,
        )
        self.assertIn(legacy.id, {row["id"] for row in get_policy_rules(self.session)})

    def test_create_rejects_window_titles_and_invalid_executable_matches(self):
        for match_type, match_value in (("window_title", "Some window"),
                                        ("exe_path", "relative\\notepad.exe"),
                                        ("process_name", ".exe")):
            with self.subTest(match_type=match_type), self.assertRaises(HTTPException) as raised:
                blacklist.create(
                    blacklist.BlacklistCreate(app_name="New rule", match_type=match_type, match_value=match_value),
                    self.admin, self.session,
                )
            self.assertEqual(raised.exception.status_code, 422)

    def test_invalid_website_update_does_not_change_existing_program(self):
        with self.assertRaises(HTTPException):
            blacklist.update(self.rule.id,
                             blacklist.BlacklistUpdate(match_type="website_domain", match_value="bad input"),
                             self.admin, self.session)
        self.session.refresh(self.rule)
        self.assertEqual(self.rule.match_type, "process_name")

    def test_update_allows_renaming_without_changing_detection_value(self):
        result = blacklist.update(
            self.rule.id,
            blacklist.BlacklistUpdate(
                app_name="Notepad++",
                description="Updated description",
            ),
            self.admin,
            self.session,
        )

        self.session.refresh(self.rule)
        self.assertEqual(result["message"], "Blacklist rule updated.")
        self.assertEqual(self.rule.app_name, "Notepad++")
        self.assertEqual(self.rule.description, "Updated description")
        self.assertEqual(self.rule.match_value, "notepad")

    def test_update_rejects_a_duplicate_name(self):
        with self.assertRaises(HTTPException) as context:
            blacklist.update(
                self.rule.id,
                blacklist.BlacklistUpdate(app_name=" calculator "),
                self.admin,
                self.session,
            )

        self.assertEqual(context.exception.status_code, 400)
        self.session.refresh(self.rule)
        self.assertEqual(self.rule.app_name, "Notepad")

    def test_update_rejects_an_empty_name(self):
        with self.assertRaises(HTTPException) as context:
            blacklist.update(
                self.rule.id,
                blacklist.BlacklistUpdate(app_name="   "),
                self.admin,
                self.session,
            )

        self.assertEqual(context.exception.status_code, 422)


if __name__ == "__main__":
    unittest.main()

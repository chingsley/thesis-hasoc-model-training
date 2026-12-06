"""Removing a user from an organization (platform admins), and inviting them again."""

import os
import tempfile
import unittest
from unittest import mock

from fastapi import HTTPException

from app import db, main
from app.auth import create_session_token, hash_password, new_api_key, sha256_hex
from app.schemas import InviteCreateRequest, LoginRequest

PLATFORM = "admin@x.org"
PASSWORD = "not-the-real-one-1"


class MemberTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        env = {
            "DASHBOARD_DB_PATH": os.path.join(self.tmp.name, "test.db"),
            "PLATFORM_ADMIN_EMAILS": PLATFORM,
        }
        patcher = mock.patch.dict(os.environ, env, clear=True)
        patcher.start()
        self.addCleanup(patcher.stop)
        db.reset_conn_for_testing()

        self.org_a = db.create_organization("Org A")
        self.org_b = db.create_organization("Org B")
        password_hash = hash_password(PASSWORD)
        self.admin_id = db.create_user(PLATFORM, password_hash, "Org A", organization_id=self.org_a)
        self.member_id = db.create_user("member@x.org", password_hash, "Org A",
                                        full_name="Musa Member", organization_id=self.org_a)
        self.other_id = db.create_user("other@x.org", password_hash, "Org B",
                                       organization_id=self.org_b)
        self.admin = db.get_user_by_id(self.admin_id)
        self.member = db.get_user_by_id(self.member_id)

    def tearDown(self):
        db.reset_conn_for_testing()
        self.tmp.cleanup()

    def login(self, email, password=PASSWORD):
        return main.login(LoginRequest(email=email, password=password))

    def test_only_platform_admins_list_or_remove(self):
        for call in (
            lambda: main.list_members(user=self.member),
            lambda: main.remove_member(self.admin_id, user=self.member),
        ):
            with self.assertRaises(HTTPException) as caught:
                call()
            self.assertEqual(caught.exception.status_code, 403)

    def test_list_shows_the_active_members_of_the_active_organization(self):
        rows = main.list_members(user=self.admin)
        self.assertEqual([r.email for r in rows], [PLATFORM, "member@x.org"])
        admin_row, member_row = rows
        self.assertTrue(admin_row.is_you and admin_row.is_platform_admin and not admin_row.removable)
        self.assertTrue(member_row.removable)
        self.assertEqual(member_row.name, "Musa Member")

    def test_removal_ends_sign_in_sessions_and_api_keys(self):
        token = create_session_token(self.member_id)
        plaintext, prefix, key_hash = new_api_key()
        db.insert_api_key(self.member_id, self.org_a, "k", prefix, key_hash)
        self.assertIsNotNone(db.get_user_by_api_key_hash(key_hash))

        self.assertEqual(main.remove_member(self.member_id, user=self.admin), {"status": "ok"})

        self.assertFalse(db.get_user_by_id(self.member_id)["is_active"])
        self.assertIsNone(db.get_user_by_session(sha256_hex(token)))
        self.assertIsNone(db.get_user_by_api_key_hash(key_hash))
        with self.assertRaises(HTTPException) as caught:
            self.login("member@x.org")
        self.assertEqual(caught.exception.status_code, 401)
        self.assertEqual([r.email for r in main.list_members(user=self.admin)], [PLATFORM])

    def test_cannot_remove_self_a_platform_admin_or_another_organization(self):
        cases = [
            (self.admin_id, 409),  # yourself
            (self.other_id, 404),  # a member of another organization
            (99999, 404),  # nobody
        ]
        for member_id, status in cases:
            with self.assertRaises(HTTPException) as caught:
                main.remove_member(member_id, user=self.admin)
            self.assertEqual(caught.exception.status_code, status, member_id)

        second_admin = db.create_user("second@x.org", hash_password(PASSWORD), "Org A",
                                      organization_id=self.org_a)
        with mock.patch.dict(os.environ, {"PLATFORM_ADMIN_EMAILS": f"{PLATFORM},second@x.org"}):
            with self.assertRaises(HTTPException) as caught:
                main.remove_member(second_admin, user=self.admin)
        self.assertEqual(caught.exception.status_code, 409)
        self.assertTrue(db.get_user_by_id(second_admin)["is_active"])

    def test_removing_twice_is_a_404(self):
        main.remove_member(self.member_id, user=self.admin)
        with self.assertRaises(HTTPException) as caught:
            main.remove_member(self.member_id, user=self.admin)
        self.assertEqual(caught.exception.status_code, 404)

    def test_a_removed_member_can_be_invited_again_into_any_organization(self):
        main.remove_member(self.member_id, user=self.admin)
        created = main.create_invite(
            InviteCreateRequest(email="member@x.org", organization_id=self.org_b), user=self.admin
        )
        response = self.login("member@x.org", created.temporary_password)
        back = db.get_user_by_id(self.member_id)
        self.assertEqual(response.user.id, self.member_id)  # the same account, reactivated
        self.assertTrue(back["is_active"])
        self.assertEqual(back["organization_id"], self.org_b)
        self.assertTrue(back["must_change_password"])
        with self.assertRaises(HTTPException):
            self.login("member@x.org")  # the old password no longer works

    def test_an_active_member_still_cannot_be_invited(self):
        with self.assertRaises(HTTPException) as caught:
            main.create_invite(InviteCreateRequest(email="member@x.org"), user=self.admin)
        self.assertEqual(caught.exception.status_code, 409)

    def test_a_revoked_invite_can_be_replaced(self):
        first = main.create_invite(InviteCreateRequest(email="new@x.org"), user=self.admin)
        main.revoke_invite_endpoint(first.invite.id, user=self.admin)
        second = main.create_invite(InviteCreateRequest(email="new@x.org"), user=self.admin)
        self.assertNotEqual(first.invite.id, second.invite.id)


if __name__ == "__main__":
    unittest.main()

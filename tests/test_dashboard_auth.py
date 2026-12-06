import unittest

from dashboard_auth import DashboardAuth, public_origin, secure_login_origin
from dashboard import json_safe, snowflake
from store_db import StoreError


class DashboardAuthTests(unittest.TestCase):
    def setUp(self):
        self.time = 100
        self.auth = DashboardAuth(lambda: self.time)

    def test_code_is_single_use_and_only_hash_is_stored(self):
        code = self.auth.issue(1, 10)
        self.assertNotIn(code, self.auth.codes)
        token, session = self.auth.exchange(code, 'peer')
        self.assertEqual((session.guild_id, session.user_id), (1, 10))
        self.assertIs(self.auth.get(token), session)
        self.assertNotIn(token, self.auth.sessions)
        with self.assertRaises(StoreError):
            self.auth.exchange(code, 'peer')

    def test_expired_code_session_and_logout(self):
        code = self.auth.issue(1, 10)
        self.time += 301
        with self.assertRaises(StoreError):
            self.auth.exchange(code, 'peer')
        token, _ = self.auth.exchange(self.auth.issue(1, 10), 'peer')
        self.auth.revoke(token)
        self.assertIsNone(self.auth.get(token))
        token, _ = self.auth.exchange(self.auth.issue(1, 10), 'peer')
        self.time += 8 * 3600 + 1
        self.assertIsNone(self.auth.get(token))

    def test_new_code_invalidates_previous_code_for_same_user_only(self):
        first = self.auth.issue(1, 10)
        other = self.auth.issue(2, 10)
        current = self.auth.issue(1, 10)
        with self.assertRaises(StoreError):
            self.auth.exchange(first, 'peer')
        self.auth.exchange(other, 'peer')
        self.auth.exchange(current, 'peer')

    def test_invalid_login_is_rate_limited(self):
        for _ in range(30):
            with self.assertRaises(StoreError):
                self.auth.exchange('bad', 'peer')
        code = self.auth.issue(1, 10)
        with self.assertRaisesRegex(StoreError, 'nhanh'):
            self.auth.exchange(code, 'peer')
        self.time += 61
        self.auth.exchange(code, 'peer')

    def test_only_https_or_loopback_allows_login(self):
        for origin in ('https://shop.example', 'http://localhost:8080', 'http://127.0.0.1:8080'):
            self.assertTrue(secure_login_origin(public_origin(origin)))
        self.assertFalse(secure_login_origin('http://163.227.231.102:25051'))
        self.assertFalse(secure_login_origin('http://localhost.evil.invalid'))
        for origin in ('https://user:pass@shop.example', 'https://shop.example/path', 'https://shop.example?token=x'):
            with self.assertRaises(ValueError):
                public_origin(origin)

    def test_snowflakes_are_not_lost_in_javascript(self):
        data = json_safe({'channel_id':1513391573306445954, 'stock':5, 'entries':[{'section_id':'abc'}]})
        self.assertEqual(data['channel_id'], '1513391573306445954')
        self.assertEqual(data['stock'], 5)
        self.assertEqual(snowflake('1513391573306445954'), 1513391573306445954)
        for value in (True, -1, 'no', 2 ** 64):
            with self.assertRaises(StoreError):
                snowflake(value)

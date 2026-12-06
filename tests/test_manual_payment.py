import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from manual_payment import BankDetails, manual_qr
from store_db import StoreDB, StoreError


class ManualPaymentTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name) / "test.db"
        self.db = StoreDB(self.path)
        self.db.add_product(1, 99, "TEST", "Test", "", 10000, 20)
        self.bank = BankDetails("970436", "00123456789", "TEST STORE")

    def tearDown(self):
        self.temp.cleanup()

    def test_code_qr_snapshot_and_restart(self):
        row = self.db.reserve(1, 10, "TEST", 2, "manual", 86400, self.bank)
        self.assertRegex(row["description"], r"^[A-Z2-9]{6}$")
        self.assertIsNone(row["checkout_url"])
        self.assertEqual(row["qr_code"], self.bank.qr_payload(20000, row["description"]))
        reopened = StoreDB(self.path)
        self.assertEqual(manual_qr(reopened.order(row["code"])), row["qr_code"])
        self.assertEqual(reopened.transfer_order(row["description"].lower(), 1)["code"], row["code"])
        with self.assertRaises(StoreError):
            reopened.transfer_order(row["description"], 2)
        self.assertEqual(row["status"], "pending")
        self.db.manual_paid(row["code"], 1, 99)
        self.assertEqual(self.db.order(row["code"])["status"], "paid")
        with self.assertRaises(StoreError):
            self.db.manual_paid(row["code"], 1, 99)

    def test_random_collision_retries_and_does_not_reuse_cancelled_memo(self):
        first = self.db.reserve(1, 10, "TEST", 1, "manual", bank=self.bank)
        self.db.manual_cancel(first["code"], 1, 10)
        next_memo = "ZZZZZZ" if first["description"] != "ZZZZZZ" else "AAAAAA"
        with patch("store_db.secrets.choice", side_effect=list(first["description"] + next_memo)):
            second = self.db.reserve(1, 11, "TEST", 1, "manual", bank=self.bank)
        self.assertEqual(second["description"], next_memo)

    def test_missing_bank_configuration_is_rejected(self):
        with patch.dict(os.environ, {"BANK_BIN": "", "BANK_ACCOUNT": "", "BANK_ACCOUNT_NAME": ""}):
            with self.assertRaises(ValueError):
                BankDetails.from_env()

    def test_offline_transfer_payload(self):
        self.assertEqual(self.bank.qr_payload(10000, "ABC234"),
                         "00020101021238550010A000000727012500069704360111001234567890208QRIBFTTA"
                         "53037045405100005802VN62100806ABC2346304E907")
        with self.assertRaises(ValueError):
            self.bank.qr_payload(10000, "bad&memo")

    def test_old_order_uses_original_account_and_amount(self):
        row = {"checkout_url": "https://img.vietqr.io/image/970436-00123456789-compact2.png?amount=10000",
               "account_number": self.bank.account, "account_name": self.bank.name,
               "total": 10000, "description": "ABC234", "qr_code": None}
        with patch.dict(os.environ, {"BANK_BIN": "970422", "BANK_ACCOUNT": "123"}):
            self.assertEqual(manual_qr(row), self.bank.qr_payload(10000, "ABC234"))
        row["account_number"] = "123"
        self.assertIsNone(manual_qr(row))

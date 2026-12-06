"""Offline VietQR transfer requests; only the seller confirms receipt of money."""
from dataclasses import dataclass
import os
import re
from binascii import crc_hqx
from urllib.parse import urlsplit


def _field(tag, value):
    # All encoded values are ASCII, so character and byte counts agree.
    return f"{tag}{len(value):02d}{value}"


@dataclass(frozen=True)
class BankDetails:
    bank: str
    account: str
    name: str

    @classmethod
    def from_env(cls):
        value = cls(os.getenv("BANK_BIN", "").strip(), os.getenv("BANK_ACCOUNT", "").strip(),
                    os.getenv("BANK_ACCOUNT_NAME", "").strip())
        if not re.fullmatch(r"[0-9]{6}", value.bank):
            raise ValueError("Điền BANK_BIN gồm 6 chữ số của ngân hàng.")
        if not re.fullmatch(r"[A-Za-z0-9]{1,19}", value.account) or not 1 <= len(value.name) <= 100:
            raise ValueError("Điền BANK_ACCOUNT (1–19 chữ/số) và BANK_ACCOUNT_NAME.")
        return value

    def qr_payload(self, amount, memo):
        if type(amount) is not int or not 1 <= amount <= 1_000_000_000 or not re.fullmatch(r"[A-Z0-9]{6}", memo):
            raise ValueError("Số tiền hoặc mã chuyển khoản không hợp lệ.")
        if not re.fullmatch(r"[0-9]{6}", self.bank) or not re.fullmatch(r"[A-Za-z0-9]{1,19}", self.account):
            raise ValueError("Thông tin tài khoản nhận tiền không hợp lệ.")
        beneficiary = _field("00", self.bank) + _field("01", self.account)
        napas = _field("00", "A000000727") + _field("01", beneficiary) + _field("02", "QRIBFTTA")
        payload = (
            "000201010212" + _field("38", napas) + "5303704" + _field("54", str(amount))
            + "5802VN" + _field("62", _field("08", memo)) + "6304"
        )
        return payload + f"{crc_hqx(payload.encode('ascii'), 0xFFFF):04X}"


def manual_qr(order):
    """Use the order snapshot, including legacy links, without fetching a URL."""
    if order.get("qr_code"):
        return order["qr_code"]
    link = urlsplit(order.get("checkout_url") or "")
    match = re.fullmatch(r"/image/([0-9]{6})-([A-Za-z0-9]{1,19})-compact2[.]png", link.path)
    if link.hostname != "img.vietqr.io" or not match or match[2] != order.get("account_number"):
        return None
    bank = BankDetails(match[1], match[2], order["account_name"])
    return bank.qr_payload(order["total"], order["description"])

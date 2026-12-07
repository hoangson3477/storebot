import unittest

from transcript import render_transcript_html


class TranscriptTests(unittest.TestCase):
    def test_renders_html_with_escaped_content_and_attachments(self):
        raw = render_transcript_html(
            guild_name="KO <Store>",
            channel_name="order-nicho-3m",
            buyer_label="Khach <script>alert(1)</script>",
            closed_by_label="Seller #1",
            messages=[
                {
                    "author": "Buyer <10>",
                    "is_bot": False,
                    "timestamp": "2026-12-07 10:00:00 UTC",
                    "content": "<b>Hello</b>\nLine 2",
                    "attachments": [{"filename": "bill.png", "url": "https://cdn.example/bill.png"}],
                    "embeds": [],
                },
                {
                    "author": "Storebot",
                    "is_bot": True,
                    "timestamp": "2026-12-07 10:01:00 UTC",
                    "content": "",
                    "attachments": [{"filename": "bad", "url": "javascript:alert(1)"}],
                    "embeds": [{"title": "Đơn #ABC234", "description": "OK", "fields": [{"name": "Giá", "value": "45.000 đ"}]}],
                },
            ],
        )
        text = raw.decode("utf-8")
        self.assertIn("<!doctype html>", text)
        self.assertIn("order-nicho-3m", text)
        self.assertNotIn("<script>alert(1)</script>", text)
        self.assertNotIn("javascript:alert(1)", text)
        self.assertIn("&lt;b&gt;Hello&lt;/b&gt;<br>Line 2", text)
        self.assertIn("https://cdn.example/bill.png", text)
        self.assertIn("Đơn #ABC234", text)

"""Standalone HTML transcript generator for closed ticket channels."""
from datetime import datetime, timezone
import html
from typing import Any


def _safe_url(url: str) -> str:
    stripped = (url or "").strip()
    if stripped.startswith(("https://", "http://")):
        return html.escape(stripped, quote=True)
    return "#"


def render_transcript_html(
    guild_name: str,
    channel_name: str,
    buyer_label: str,
    closed_by_label: str,
    messages: list[dict[str, Any]],
) -> bytes:
    rows: list[str] = []
    for msg in messages:
        author = html.escape(str(msg.get("author") or "Unknown"))
        badge = '<span class="bot">BOT</span>' if msg.get("is_bot") else ""
        ts = html.escape(str(msg.get("timestamp") or ""))
        content = html.escape(str(msg.get("content") or "")).replace("\n", "<br>")
        body = f'<div class="content">{content}</div>' if content else ""

        att_items: list[str] = []
        for att in msg.get("attachments") or ():
            if isinstance(att, dict):
                name = html.escape(str(att.get("filename") or "file"))
                url = _safe_url(str(att.get("url") or ""))
            else:
                name = html.escape(str(att))
                url = "#"
            att_items.append(f'<a class="att" href="{url}" target="_blank" rel="noreferrer">{name}</a>')
        atts = f'<div class="atts">{"".join(att_items)}</div>' if att_items else ""

        embed_items: list[str] = []
        for emb in msg.get("embeds") or ():
            title = html.escape(str(emb.get("title") or ""))
            desc = html.escape(str(emb.get("description") or "")).replace("\n", "<br>")
            fields_html = "".join(
                f'<div class="field"><b>{html.escape(str(f.get("name") or ""))}</b>'
                f'<div>{html.escape(str(f.get("value") or "")).replace(chr(10), "<br>")}</div></div>'
                for f in (emb.get("fields") or ())
            )
            embed_items.append(
                f'<div class="embed">'
                f'{f"<div class=etitle>{title}</div>" if title else ""}'
                f'{f"<div class=edesc>{desc}</div>" if desc else ""}'
                f'{fields_html}</div>'
            )
        embeds = "".join(embed_items)

        rows.append(
            f'<div class="msg"><div class="meta"><b>{author}</b>{badge}<span>{ts}</span></div>'
            f'{body}{atts}{embeds}</div>'
        )

    messages_html = "\n".join(rows) if rows else '<p class="empty">Khong co tin nhan nao trong ticket.</p>'
    generated = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
    document = f"""<!doctype html>
<html lang="vi">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Transcript #{html.escape(channel_name)}</title>
<style>
  body{{margin:0;background:#1e1f22;color:#dbdee1;font:14px/1.5 -apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif}}
  header{{background:#2b2d31;border-bottom:1px solid #3f4147;padding:20px 24px}}
  header h1{{margin:0 0 8px;font-size:18px;color:#fff}}
  .summary{{display:flex;flex-wrap:wrap;gap:16px;color:#b5bac1;font-size:13px}}
  main{{max-width:960px;margin:0 auto;padding:16px 24px 40px}}
  .msg{{padding:10px 0;border-bottom:1px solid #2b2d31}}
  .meta{{display:flex;align-items:center;gap:8px;margin-bottom:4px}}
  .meta b{{color:#fff}}
  .meta span{{color:#949ba4;font-size:12px}}
  .bot{{background:#5865f2;color:#fff;font-size:10px;font-weight:700;padding:1px 5px;border-radius:3px}}
  .content{{white-space:normal;word-break:break-word}}
  .atts{{margin-top:6px;display:flex;flex-wrap:wrap;gap:8px}}
  .att{{color:#00a8fc;background:#2b2d31;padding:4px 8px;border-radius:4px;text-decoration:none;font-size:12px}}
  .embed{{margin-top:6px;background:#2b2d31;border-left:4px solid #5865f2;padding:8px 12px;border-radius:4px;max-width:520px}}
  .etitle{{font-weight:700;color:#fff;margin-bottom:4px}}
  .edesc{{color:#dbdee1;font-size:13px}}
  .field{{margin-top:6px;font-size:13px}}
  .field b{{color:#fff;display:block}}
  .empty{{color:#949ba4}}
</style>
</head>
<body>
<header>
  <h1>#{html.escape(channel_name)} — {html.escape(guild_name)}</h1>
  <div class="summary">
    <span>Khách: <b>{html.escape(buyer_label)}</b></span>
    <span>Đóng bởi: <b>{html.escape(closed_by_label)}</b></span>
    <span>Số tin nhắn: <b>{len(messages)}</b></span>
    <span>Xuất lúc: <b>{generated}</b></span>
  </div>
</header>
<main>{messages_html}</main>
</body>
</html>"""
    return document.encode("utf-8")


async def collect_channel_messages(channel, limit: int = 500) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    async for msg in channel.history(limit=limit, oldest_first=True):
        embeds: list[dict[str, Any]] = []
        for emb in msg.embeds:
            embeds.append({
                "title": emb.title or "",
                "description": emb.description or "",
                "fields": [{"name": f.name, "value": f.value} for f in emb.fields],
            })
        items.append({
            "author": f"{msg.author.display_name} ({msg.author.id})",
            "author_id": msg.author.id,
            "is_bot": bool(getattr(msg.author, "bot", False)),
            "timestamp": msg.created_at.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC"),
            "content": msg.content or "",
            "attachments": [{"filename": a.filename, "url": a.url} for a in msg.attachments],
            "embeds": embeds,
        })
    return items

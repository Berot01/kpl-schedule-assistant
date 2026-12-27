"""当天赛程微信提醒；无比赛、过期、日期未覆盖、已发送均不推送。"""
from __future__ import annotations

import json
import os
import sys
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import requests
from html import escape
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parents[1]
JSON_PATH = ROOT / "docs" / "data" / "schedule.json"
STATE_PATH = ROOT / "data" / "notification_state.json"
TZ = ZoneInfo("Asia/Shanghai")
ENDPOINT = "https://www.pushplus.plus/send"


def decide(data: dict, state: dict, now: datetime):
    today = now.date().isoformat()
    if data.get("source") != "wanplus_schedule_and_match_details":
        return [], "赛程尚未同步成功"
    try:
        updated_at = datetime.fromisoformat(data["updated_at"])
    except (KeyError, TypeError, ValueError):
        return [], "缺失更新日期"
    if updated_at.tzinfo is None or abs((now - updated_at).total_seconds()) > 26 * 3600:
        return [], "赛程数据超过 26 小时，禁止发送"
    if today not in data.get("coverage_dates", []):
        return [], "数据未覆盖今天，禁止发送"
    if today in state.get("sent_dates", []):
        return [], "今天已经推送过"
    matches = [m for m in data.get("matches", []) if m.get("date") == today]
    if not matches:
        return [], "今天无 KPL 比赛，不发送通知"
    return matches, ""


def build_html(matches: list[dict], today: str) -> str:
    """微信内置浏览器兼容的轻量赛事卡片。"""
    cards = []
    for i, item in enumerate(matches, 1):
        tm = escape(str(item.get("time", "--:--")))
        a = escape(str(item.get("team_a", "待定")))
        b = escape(str(item.get("team_b", "待定")))
        event = escape(str(item.get("event", "KPL 赛事")))
        url = str(item.get("url", ""))
        u = urlparse(url)
        link = (f'<a href="{escape(url, quote=True)}" style="display:inline-block;padding:10px 14px;border-radius:8px;background:#ff694b;color:#fff;text-decoration:none;font-size:13px;font-weight:bold;">比赛详情 →</a>' if u.scheme == "https" and u.netloc else "")
        cards.append(f"""<div style="background:#ffffff;border-radius:13px;border:1px solid #e9edf4;padding:17px 16px;margin-bottom:12px;">
<div style="font-size:11px;color:#8290a2;letter-spacing:1px;">MATCH {i:02d} · {event}</div>
<div style="font-size:29px;color:#fb694d;font-weight:bold;margin:13px 0 9px;">{tm}<span style="font-size:12px;color:#8290a2;font-weight:normal;">　北京时间</span></div>
<div style="font-size:18px;font-weight:bold;color:#19253a;line-height:1.6;margin:0 0 17px;">{a}<span style="font-size:11px;color:#ff694b;padding:0 7px;">VS</span>{b}</div>
{link}
</div>""")
    return f"""<div style="background:#f3f6fb;padding:15px 10px;font-family:Arial,'Microsoft YaHei',sans-serif;">
<div style="max-width:560px;margin:auto;">
<div style="background:#182740;border-radius:15px 15px 0 0;padding:23px 19px;">
<div style="font-size:11px;letter-spacing:2px;color:#a9bbd4;">KPL / MATCH DAY</div>
<div style="font-size:26px;font-weight:bold;color:#ffffff;line-height:1.4;margin:9px 0;">今天有 {len(matches)} 场比赛<span style="color:#ff7657;">.</span></div>
<div style="font-size:13px;color:#c4d1e4;">{escape(today)} · 北京时间 UTC+8</div>
</div>
<div style="background:#f8fafc;padding:14px 12px 5px;border:1px solid #e7ebf3;border-radius:0 0 15px 15px;">
{''.join(cards)}
<div style="font-size:12px;line-height:1.8;color:#8591a3;text-align:center;padding:8px 0 13px;">赛程可能调整，以赛事官方信息为准。<br>
<a href="https://berot01.github.io/kpl-schedule-assistant/" style="color:#476ba4;text-decoration:none;">打开 KPL 每日赛程助手 →</a></div>
</div></div></div>"""


def main() -> int:
    token = os.environ.get("PUSHPLUS_TOKEN", "").strip()
    if not token:
        print("[SKIP] 未配置 PUSHPLUS_TOKEN；网页数据更新不受影响。")
        return 0
    now = datetime.now(TZ)
    data = json.loads(JSON_PATH.read_text(encoding="utf-8"))
    state = json.loads(STATE_PATH.read_text(encoding="utf-8")) if STATE_PATH.exists() else {"sent_dates": []}
    matches, reason = decide(data, state, now)
    if not matches:
        print(f"[SKIP] {reason}")
        return 0
    today = now.date().isoformat()
    matches.sort(key=lambda m: m["time"])
    html_content = build_html(matches, today)
    payload = {
        "token": token,
        "title": f"KPL 今日 {len(matches)} 场比赛 · {today}",
        "content": html_content,
        "template": "html",
        "channel": "wechat",
    }
    try:
        response = requests.post(ENDPOINT, json=payload, timeout=20)
        response.raise_for_status()
        result = response.json()
        if result.get("code") != 200:
            print(f"[ERROR] PushPlus 未接受消息：{result.get('msg', '未知错误')}", file=sys.stderr)
            return 1
    except (requests.RequestException, ValueError) as exc:
        print(f"[ERROR] 消息发送失败：{exc}", file=sys.stderr)
        return 1
    # 响应成功仅代表服务端受理，不保证微信端已最终送达。
    state["sent_dates"] = sorted(set(state.get("sent_dates", []) + [today]))[-45:]
    STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
    STATE_PATH.write_text(json.dumps(state, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print("[OK] PushPlus 已受理当日比赛通知，记入去重状态。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

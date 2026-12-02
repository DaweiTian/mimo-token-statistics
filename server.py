#!/usr/bin/env python3
"""
Xiaomi MiMo Token Statistics
============================
本地 Token 用量统计服务（纯标准库，零第三方依赖）。

数据源：本机 mimocode.db（自动探测 MiMoCode 数据目录，可用 --db 或 MIMO_DB_PATH 指定）
算法对齐 MiMo Desktop：assistant 消息 tokens =
  input + output + reasoning + cache.read + cache.write
  （优先使用 tokens.total 字段）

用法:
  python server.py
  python server.py --port 8765 --password 强口令          # 默认仅本机 127.0.0.1
  python server.py --host 0.0.0.0 --password 强口令      # 需要局域网访问时
  python server.py --no-auth
"""

from __future__ import annotations

import argparse
import csv
import gc
import hmac
import io
import json
import os
import secrets
import sqlite3
import sys
import threading
import time
import urllib.parse
from collections import defaultdict
from datetime import datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

# ── paths ────────────────────────────────────────────────────────────────────

IS_WINDOWS = sys.platform.startswith("win")
if IS_WINDOWS:
    APP_DATA_DIR = Path(os.environ.get("APPDATA", Path.home())) / "Xiaomi MiMo"
else:
    APP_DATA_DIR = Path.home() / "Library" / "Application Support" / "Xiaomi MiMo"

# mimocode.db 历史默认位置（旧版本 / 目录联接兼容）
LEGACY_DB_PATH = Path.home() / ".local" / "share" / "mimocode" / "mimocode.db"


def db_search_candidates() -> List[Path]:
    """按优先级返回 mimocode.db 候选路径（去重、保序）。

    优先级：MIMO_DB_PATH 环境变量 > MIMOCODE_HOME/MIMOCODE_DATA_DIR
    > Windows 各盘符 \\mimocode\\data\\ > XDG_DATA_HOME > 旧版 ~/.local/share。
    """
    cands: List[Path] = []
    seen = set()

    def add(p: Path) -> None:
        key = str(p).lower()
        if key not in seen:
            seen.add(key)
            cands.append(p)

    env_db = os.environ.get("MIMO_DB_PATH")
    if env_db:
        add(Path(env_db).expanduser())
    for key in ("MIMOCODE_HOME", "MIMOCODE_DATA_DIR"):
        val = os.environ.get(key)
        if val:
            home = Path(val).expanduser()
            add(home / "data" / "mimocode.db")
            add(home / "mimocode.db")
    if IS_WINDOWS:
        for letter in "CDEFGHIJKLMNOPQRSTUVWXYZ":
            add(Path(f"{letter}:/mimocode/data/mimocode.db"))
    else:
        xdg = os.environ.get("XDG_DATA_HOME")
        if xdg:
            add(Path(xdg) / "mimocode" / "mimocode.db")
    add(LEGACY_DB_PATH)
    return cands


def resolve_db_path() -> Path:
    """返回第一个实际存在的 mimocode.db；都不存在时回退旧默认路径（供报错提示）。"""
    for cand in db_search_candidates():
        try:
            if cand.is_file():
                return cand
        except OSError:
            continue
    return LEGACY_DB_PATH


MIMO_DB_PATH = resolve_db_path()
COOKIE_CANDIDATES = [
    APP_DATA_DIR / "Partitions" / "xiaomi-account" / "Network" / "Cookies",
    APP_DATA_DIR / "Partitions" / "xiaomi-account" / "Cookies",
]
FRONTEND_ROOT = Path(__file__).resolve().parent
DEFAULT_PORT = 8765
AUTH_COOKIE = "mimo_stats_auth"
AUTH_ENABLED = True
AUTH_PASSWORD = ""  # 无内置默认口令；启用登录时由 --password / 环境变量提供
_AUTH_TOKENS: set = set()
_AUTH_LOCK = threading.Lock()
_LOGIN_FAILS: Dict[str, List[float]] = {}
_LOGIN_FAILS_LOCK = threading.Lock()
LOGIN_MAX_FAILS = 10
LOGIN_LOCKOUT_SEC = 300

MIME = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".webp": "image/webp",
    ".ico": "image/x-icon",
    ".woff2": "font/woff2",
    ".txt": "text/plain; charset=utf-8",
    ".csv": "text/csv; charset=utf-8",
}

# ── cache ────────────────────────────────────────────────────────────────────

_CACHE: Dict[str, Tuple[float, int, Any]] = {}
_CACHE_LOCK = threading.Lock()
CACHE_TTL = 180.0  # seconds — 与内存 items 缓存一致，范围切换可秒回
CACHE_MAX_KEYS = 256  # 硬上限：大量 providers/models 筛选组合会撑爆缓存
_ITEMS_GEN = 0  # items 每次刷新 +1；派生缓存绑定代数，数据更新后自动失效


def cache_get(key: str) -> Optional[Any]:
    with _CACHE_LOCK:
        hit = _CACHE.get(key)
        if not hit:
            return None
        ts, gen, val = hit
        if time.time() - ts > CACHE_TTL or gen != _ITEMS_GEN:
            _CACHE.pop(key, None)
            return None
        return val


def cache_set(key: str, val: Any) -> None:
    with _CACHE_LOCK:
        now = time.time()
        _CACHE[key] = (now, _ITEMS_GEN, val)
        if len(_CACHE) > CACHE_MAX_KEYS:
            stale = [k for k, (ts, g, _) in _CACHE.items() if now - ts > CACHE_TTL or g != _ITEMS_GEN]
            for k in stale:
                _CACHE.pop(k, None)
        if len(_CACHE) > CACHE_MAX_KEYS:
            # 过期项清完仍超限：淘汰最旧的，避免被任意多的 filter 组合撑爆
            overflow = len(_CACHE) - CACHE_MAX_KEYS
            for k, _ in sorted(_CACHE.items(), key=lambda kv: kv[1][0])[:overflow]:
                _CACHE.pop(k, None)


def cache_clear() -> None:
    with _CACHE_LOCK:
        _CACHE.clear()


# ── settings（服务端持久化，重启不丢） ──────────────────────────────────────

SETTINGS_FILE = FRONTEND_ROOT / "settings.json"
_SETTINGS_LOCK = threading.Lock()


def load_settings() -> Dict[str, Any]:
    try:
        with open(SETTINGS_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def save_settings(patch: Dict[str, Any]) -> Dict[str, Any]:
    with _SETTINGS_LOCK:
        data = load_settings()
        data.update(patch)
        tmp = SETTINGS_FILE.with_suffix(".json.tmp")
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        os.replace(tmp, SETTINGS_FILE)
        return data


# ── helpers ──────────────────────────────────────────────────────────────────

def format_token_lx(val: float) -> str:
    """中文单位缩写：万 / 亿"""
    n = int(val or 0)
    if n >= 100_000_000:
        s = f"{n / 100_000_000:.3f}".rstrip("0").rstrip(".")
        return f"{s}亿"
    if n >= 10_000:
        s = f"{n / 10_000:.2f}".rstrip("0").rstrip(".")
        return f"{s}万"
    return f"{n:,}"


def cache_hit_rate(cr: int, cw: int, inp: int) -> int:
    denom = cr + cw + inp
    return round((cr / denom) * 100) if denom > 0 else 0


def percentile(sorted_vals: List[int], p: float) -> int:
    """sorted_vals 升序；p 取 0-100。空列表返回 0。"""
    if not sorted_vals:
        return 0
    k = (len(sorted_vals) - 1) * p / 100.0
    lo = int(k)
    hi = min(lo + 1, len(sorted_vals) - 1)
    return int(round(sorted_vals[lo] + (sorted_vals[hi] - sorted_vals[lo]) * (k - lo)))


def percentile_f(sorted_vals: List[float], p: float) -> float:
    """同 percentile，保留 1 位小数（用于 tok/s 这类小数指标）。"""
    if not sorted_vals:
        return 0.0
    k = (len(sorted_vals) - 1) * p / 100.0
    lo = int(k)
    hi = min(lo + 1, len(sorted_vals) - 1)
    return round(sorted_vals[lo] + (sorted_vals[hi] - sorted_vals[lo]) * (k - lo), 1)


def format_speed(v: float) -> str:
    if not v or v <= 0:
        return "—"
    s = f"{v:.1f}".rstrip("0").rstrip(".")
    return f"{s} tok/s"


def format_duration_ms(ms: int) -> str:
    if ms <= 0:
        return "—"
    s = ms / 1000.0
    if s < 60:
        return f"{s:.1f}s"
    m = int(s // 60)
    rest = s - m * 60
    if m < 60:
        return f"{m}m{rest:04.1f}s"
    return f"{m // 60}h{m % 60:02d}m"


def open_db() -> sqlite3.Connection:
    global MIMO_DB_PATH
    if not MIMO_DB_PATH.is_file():
        MIMO_DB_PATH = resolve_db_path()
    if not MIMO_DB_PATH.is_file():
        searched = "\n".join(f"    - {p}" for p in db_search_candidates())
        raise FileNotFoundError(f"未找到 mimocode.db，已搜索：\n{searched}")
    uri = MIMO_DB_PATH.resolve().as_uri() + "?mode=ro"
    conn = sqlite3.connect(uri, uri=True, timeout=8)
    conn.row_factory = sqlite3.Row
    return conn


def parse_tokens(raw: Optional[str]) -> Optional[Dict[str, int]]:
    """从 message.data 中提取 token 统计；无效消息返回 None。"""
    if not raw:
        return None
    try:
        d = json.loads(raw)
    except Exception:
        return None
    if not isinstance(d, dict) or d.get("role") != "assistant":
        return None
    tok = d.get("tokens") or {}
    if not isinstance(tok, dict):
        return None

    inp = int(tok.get("input") or 0)
    outp = int(tok.get("output") or 0)
    reasoning = int(tok.get("reasoning") or 0)
    cache = tok.get("cache") or {}
    if not isinstance(cache, dict):
        cache = {}
    cr = int(cache.get("read") or 0)
    cw = int(cache.get("write") or 0)
    total = int(tok.get("total") or 0)
    if total <= 0:
        total = inp + outp + reasoning + cr + cw
    if total <= 0 and inp == 0 and outp == 0 and cr == 0 and cw == 0 and reasoning == 0:
        return None

    model_field = d.get("model")
    model_obj = model_field if isinstance(model_field, dict) else {}
    mid = d.get("modelID") or model_obj.get("id") or model_obj.get("modelID")
    if not mid and isinstance(model_field, str):
        mid = model_field
    provider = d.get("providerID") or model_obj.get("providerID") or "unknown"

    tm = d.get("time") or {}
    created = int(tm.get("created") or 0)
    completed = int(tm.get("completed") or 0)
    duration = completed - created if created and completed and completed > created else 0

    return {
        "input": inp,
        "output": outp,
        "reasoning": reasoning,
        "cache_read": cr,
        "cache_write": cw,
        "total": total,
        "model": mid or "unknown",
        "provider": provider,
        "finish": d.get("finish") or "",
        "duration": duration,
        "msg_time": created,
    }


MAX_RANGE_DAYS = 3650  # range 参数上界，防超大值拖垮日历/图表分配


def range_days(range_key: str) -> Optional[int]:
    """返回要纳入统计的天数；None = 全部历史。"""
    k = (range_key or "7").lower()
    if k in ("all", "0", "*"):
        return None
    if k == "today":
        return 1
    try:
        n = int(k)
    except ValueError:
        return 7
    if n <= 0:
        return None
    return min(n, MAX_RANGE_DAYS)


def range_label(range_key: str) -> str:
    k = (range_key or "7").lower()
    mapping = {
        "all": "全部历史",
        "today": "今天",
        "1": "今天",
        "7": "近 7 天",
        "14": "近 14 天",
        "30": "近 30 天",
        "90": "近 90 天",
    }
    if k in mapping:
        return mapping[k]
    days = range_days(k)
    return f"近 {days} 天" if days else "全部历史"


def day_key(ms: int) -> str:
    return datetime.fromtimestamp(ms / 1000).strftime("%Y-%m-%d")


def day_label(ms_or_key) -> str:
    if isinstance(ms_or_key, str):
        return ms_or_key[5:]  # MM-DD
    return datetime.fromtimestamp(ms_or_key / 1000).strftime("%m-%d")


def new_mstat() -> Dict[str, int]:
    return {
        "tokens": 0, "turns": 0, "input": 0, "output": 0, "reasoning": 0, "cache_read": 0, "cache_write": 0,
    }


def bump_mstat(st: Dict[str, int], it: Dict[str, Any], t: int) -> None:
    st["tokens"] += t
    st["turns"] += 1
    st["input"] += it["input"]
    st["output"] += it["output"]
    st["reasoning"] += it["reasoning"]
    st["cache_read"] += it["cache_read"]
    st["cache_write"] += it["cache_write"]


def pack_mstat(mid: str, st: Dict[str, int], denom_tokens: int = 0) -> Dict[str, Any]:
    cache = st.get("cache_read", 0) + st.get("cache_write", 0)
    outp = st.get("output", 0) + st.get("reasoning", 0)
    turns = st.get("turns", 0) or 0
    return {
        "model": mid,
        "tokens": st.get("tokens", 0),
        "fmt": format_token_lx(st.get("tokens", 0)),
        "share": round(st.get("tokens", 0) / denom_tokens * 100, 1) if denom_tokens else 0,
        "turns": turns,
        "input": st.get("input", 0),
        "output": outp,
        "reasoning": st.get("reasoning", 0),
        "cache": cache,
        "cache_read": st.get("cache_read", 0),
        "cache_write": st.get("cache_write", 0),
        "cache_hit": cache_hit_rate(st.get("cache_read", 0), st.get("cache_write", 0), st.get("input", 0)),
        "avg": round(st.get("tokens", 0) / turns) if turns else 0,
        "avg_fmt": format_token_lx(st.get("tokens", 0) / turns) if turns else "0",
    }


# ── aggregation core ─────────────────────────────────────────────────────────

_FULL_ITEMS: Optional[List[Dict[str, Any]]] = None
_FULL_META: Optional[Dict[str, Any]] = None
_FULL_ITEMS_AT = 0.0
_FULL_ITEMS_TTL = 180.0  # 一次全量扫描后，各时间范围共用内存结果
_IDLE_EVICT_GRACE = 600.0  # 扫描后若持续无请求超过 TTL+宽限，释放缓存，让常驻服务闲时回到低内存水位
_SCAN_LOCK = threading.Lock()  # 串行化源库扫描，避免 TTL 到期时的惊群重复扫

# 生成速度可信上限：分片时间戳失真（一次性落库）时算出的 tok/s 会远超真实解码速度
SPEED_MAX_TOK_S = 300.0


def load_part_spans_for(message_ids: List[str]) -> Dict[str, Dict[str, int]]:
    """按需取指定消息的流式分片时间：message_id -> {first_ts, first_text_ts, gen_ms}。

    first_ts：首个非 synthetic 生成分片（reasoning/text）的创建时间，用于首 token 时间。
              不含 tool——tool 分片是工具开始执行，不是模型出字。
    first_text_ts：首个非 synthetic text 分片的创建时间，用于「首字（正文）」体感指标。
    gen_ms：reasoning/text 分片 (updated-created) 之和，用于估算纯生成速度。
    只查本次扫描到的消息，避免整表扫 part。
    """
    spans: Dict[str, Dict[str, int]] = {}
    ids = [i for i in (message_ids or []) if i]
    if not ids:
        return spans

    conn = open_db()
    try:
        c = conn.cursor()
        for i in range(0, len(ids), 400):
            chunk = ids[i:i + 400]
            ph = ",".join("?" * len(chunk))
            try:
                c.execute(
                    f"""
                    SELECT message_id, time_created, time_updated,
                           json_extract(data, '$.type') AS ptype,
                           json_extract(data, '$.synthetic') AS syn
                    FROM part WHERE message_id IN ({ph})
                    """,
                    chunk,
                )
                raw_rows = [
                    (r["message_id"], int(r["time_created"] or 0), int(r["time_updated"] or 0), r["ptype"], bool(r["syn"]))
                    for r in c.fetchall()
                ]
            except Exception:
                c.execute(f"SELECT message_id, time_created, time_updated, data FROM part WHERE message_id IN ({ph})", chunk)
                raw_rows = []
                for r in c.fetchall():
                    try:
                        pd = json.loads(r["data"] or "")
                    except Exception:
                        continue
                    if not isinstance(pd, dict):
                        continue
                    raw_rows.append(
                        (r["message_id"], int(r["time_created"] or 0), int(r["time_updated"] or 0), pd.get("type"), bool(pd.get("synthetic")))
                    )
            for msg_id, tc, tu, ptype, syn in raw_rows:
                if syn or not msg_id or not tc:
                    continue
                sp = spans.setdefault(msg_id, {"first_ts": 0, "first_text_ts": 0, "gen_ms": 0})
                if ptype in ("reasoning", "text"):
                    if not sp["first_ts"] or tc < sp["first_ts"]:
                        sp["first_ts"] = tc
                if ptype == "text":
                    if not sp["first_text_ts"] or tc < sp["first_text_ts"]:
                        sp["first_text_ts"] = tc
                if ptype in ("reasoning", "text") and tu and tu > tc:
                    sp["gen_ms"] += tu - tc
    finally:
        conn.close()
    return spans


def attach_speed(
    msg_id: Optional[str],
    parsed: Dict[str, Any],
    span: Optional[Dict[str, int]] = None,
) -> Dict[str, Any]:
    """为消息补充 ttft / ttft_text / gen_ms / speed / thru 字段并写回 parsed。

    ttft：首个生成分片（reasoning/text）− 消息创建（毫秒，0=不可用）；
         即「发起本轮调用 → 模型首 token」，含排队与预填充，thinking 计为首 token。
    ttft_text：首个正文分片 − 消息创建（毫秒，0=无正文或不可用），体感「首字」。
    speed：(output+reasoning) ÷ 生成活跃时长（tok/s，仅保留可信样本，0=不可用）；
    thru：(output+reasoning) ÷ 全程耗时（tok/s，含排队/预填充/工具执行）。
    span 来自 load_part_spans_for()，缺省视为该消息没有分片时间。
    """
    gen_tokens = int(parsed.get("output") or 0) + int(parsed.get("reasoning") or 0)
    duration = int(parsed.get("duration") or 0)
    created = int(parsed.get("msg_time") or 0)
    span = span or {}
    first_ts = int(span.get("first_ts") or 0)
    first_text_ts = int(span.get("first_text_ts") or 0)
    gen_ms = int(span.get("gen_ms") or 0)

    def _wait(ts: int) -> int:
        if not ts or not created or ts < created:
            return 0
        w = ts - created
        if duration and w > duration:
            return 0
        return w

    ttft = _wait(first_ts)
    ttft_text = _wait(first_text_ts)

    thru = round(gen_tokens / duration * 1000, 1) if duration > 0 and gen_tokens > 0 else 0.0
    speed = 0.0
    if gen_ms >= 300 and gen_tokens >= 20:
        sp = gen_tokens / gen_ms * 1000
        if 1 <= sp <= SPEED_MAX_TOK_S:
            speed = round(sp, 1)

    parsed["ttft"] = ttft
    parsed["ttft_text"] = ttft_text
    parsed["gen_ms"] = gen_ms
    parsed["speed"] = speed
    parsed["thru"] = thru
    return parsed


def _load_session_meta() -> Dict[str, Any]:
    conn = open_db()
    try:
        c = conn.cursor()
        c.execute("SELECT id, title, directory, project_id, time_created, time_updated FROM session")
        sessions = {
            r["id"]: {
                "title": (r["title"] or "").strip(),
                "directory": r["directory"] or "",
                "project_id": r["project_id"] or "",
                "created": int(r["time_created"] or 0),
                "updated": int(r["time_updated"] or 0),
            }
            for r in c.fetchall()
        }
        c.execute("SELECT id, worktree, name FROM project")
        projects = {
            r["id"]: {"worktree": r["worktree"] or "", "name": (r["name"] or "").strip()}
            for r in c.fetchall()
        }
        return {"sessions": sessions, "projects": projects}
    finally:
        conn.close()


def _parse_message_rows(rows) -> List[Dict[str, Any]]:
    items: List[Dict[str, Any]] = []
    for r in rows:
        parsed = parse_tokens(r["data"])
        if not parsed:
            continue
        tc = parsed["msg_time"] or int(r["time_created"] or 0)
        sid = r["session_id"] or ""
        items.append(
            {
                "session_id": sid,
                "title": "",
                "directory": "",
                "project_name": "",
                "time": tc,
                **parsed,
            }
        )
    return items


# ── 归档库：统计口径永久留存（不含任何会话内容） ────────────────────────────
# 客户端删除会话时 mimocode.db 里的行会一并消失，实时统计随之缩水。归档库
# 只落统计实际用到的字段（token 计数 / 模型 / 耗时 / 派生速度），不存消息
# 正文；写入按 message id upsert、只增不删。出数时按 id 合并「归档 ∪ 当前
# 库」，同 id 以当前库为准。

ARCHIVE_DIR = FRONTEND_ROOT / "data"
ARCHIVE_FILE = ARCHIVE_DIR / "archive.db"
_ARCHIVE_LOCK = threading.RLock()  # 可重入：archive_sync 持锁后会经 _arch_db() 回到 init_archive
_ARCH_READY = False


def _arch_db() -> sqlite3.Connection:
    init_archive()
    conn = sqlite3.connect(str(ARCHIVE_FILE), timeout=8)
    conn.row_factory = sqlite3.Row
    return conn


def init_archive() -> None:
    global _ARCH_READY
    if _ARCH_READY:
        return
    with _ARCHIVE_LOCK:
        if _ARCH_READY:
            return
        ARCHIVE_DIR.mkdir(parents=True, exist_ok=True)
        legacy = FRONTEND_ROOT / "archive.db"
        if legacy.is_file() and not ARCHIVE_FILE.exists():
            os.replace(legacy, ARCHIVE_FILE)  # 旧位置整库搬迁，保留已归档数据
        conn = sqlite3.connect(str(ARCHIVE_FILE), timeout=8)
        try:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS turn (
                    id TEXT PRIMARY KEY,
                    session_id TEXT NOT NULL DEFAULT '',
                    ts INTEGER NOT NULL DEFAULT 0,
                    input INTEGER NOT NULL DEFAULT 0,
                    output INTEGER NOT NULL DEFAULT 0,
                    reasoning INTEGER NOT NULL DEFAULT 0,
                    cache_read INTEGER NOT NULL DEFAULT 0,
                    cache_write INTEGER NOT NULL DEFAULT 0,
                    total INTEGER NOT NULL DEFAULT 0,
                    model TEXT NOT NULL DEFAULT 'unknown',
                    provider TEXT NOT NULL DEFAULT 'unknown',
                    finish TEXT NOT NULL DEFAULT '',
                    duration_ms INTEGER NOT NULL DEFAULT 0,
                    ttft_ms INTEGER NOT NULL DEFAULT 0,
                    ttft_text_ms INTEGER NOT NULL DEFAULT 0,
                    gen_ms INTEGER NOT NULL DEFAULT 0,
                    speed REAL NOT NULL DEFAULT 0,
                    thru REAL NOT NULL DEFAULT 0,
                    fp TEXT NOT NULL DEFAULT ''
                );
                CREATE INDEX IF NOT EXISTS idx_turn_ts ON turn(ts);
                CREATE INDEX IF NOT EXISTS idx_turn_sess ON turn(session_id);
                CREATE TABLE IF NOT EXISTS session_meta (
                    id TEXT PRIMARY KEY,
                    title TEXT NOT NULL DEFAULT '',
                    directory TEXT NOT NULL DEFAULT '',
                    project_name TEXT NOT NULL DEFAULT '',
                    created INTEGER NOT NULL DEFAULT 0,
                    updated INTEGER NOT NULL DEFAULT 0
                );
                CREATE TABLE IF NOT EXISTS sync_state (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL DEFAULT ''
                );
                """
            )
            conn.commit()
            # 旧库迁移：补「首字（正文）」列；并重置扫描水位线，让历史行重扫回填
            try:
                cols = {r[1] for r in conn.execute("PRAGMA table_info(turn)")}
                if "ttft_text_ms" not in cols:
                    conn.execute(
                        "ALTER TABLE turn ADD COLUMN ttft_text_ms INTEGER NOT NULL DEFAULT 0"
                    )
                    conn.execute(
                        "INSERT OR REPLACE INTO sync_state(key, value) VALUES('msg_scan_wm', '0')"
                    )
                    conn.commit()
            except Exception:
                pass
        finally:
            conn.close()
        _ARCH_READY = True


def _turn_fingerprint(it: Dict[str, Any]) -> str:
    """统计行内容指纹，用于跳过未变化的行，避免每次全量重写。"""
    vals = (
        it.get("session_id") or "",
        it.get("time") or 0,
        it.get("input") or 0,
        it.get("output") or 0,
        it.get("reasoning") or 0,
        it.get("cache_read") or 0,
        it.get("cache_write") or 0,
        it.get("total") or 0,
        it.get("model") or "unknown",
        it.get("provider") or "unknown",
        it.get("finish") or "",
        it.get("duration") or 0,
        it.get("ttft") or 0,
        it.get("ttft_text") or 0,
        it.get("gen_ms") or 0,
        it.get("speed") or 0,
        it.get("thru") or 0,
    )
    return "|".join(str(v) for v in vals)


def scan_watermark(conn: Optional[sqlite3.Connection] = None) -> int:
    """源库 message 表的扫描水位线（time_updated 毫秒）；0 = 尚未建立，需全量扫。"""
    own = conn is None
    if own:
        conn = _arch_db()
    try:
        r = conn.execute("SELECT value FROM sync_state WHERE key = 'msg_scan_wm'").fetchone()
    except Exception:
        return 0
    finally:
        if own:
            conn.close()
    try:
        return int((r["value"] if r else 0) or 0)
    except Exception:
        return 0


def archive_sync(
    items: List[Dict[str, Any]],
    meta: Optional[Dict[str, Any]] = None,
    watermark: Optional[int] = None,
) -> bool:
    """把本轮扫描到的统计行落入归档库；只写新增/变化行，从不删除。

    watermark 为本轮覆盖到的最大 time_updated，与归档写入同一事务推进——
    归档没写成则水位线不动，下次从旧进度重扫，不会漏行。
    """
    try:
        with _ARCHIVE_LOCK:
            conn = _arch_db()
            try:
                cur = conn.cursor()
                # 只查本批次涉及的 id 的指纹（主键点查），避免常驻 O(全部消息) 的字典
                batch_ids = [it["id"] for it in items if it.get("id")]
                known: Dict[str, str] = {}
                for i in range(0, len(batch_ids), 400):
                    chunk = batch_ids[i:i + 400]
                    ph = ",".join("?" * len(chunk))
                    for r in cur.execute(f"SELECT id, fp FROM turn WHERE id IN ({ph})", chunk):
                        known[r["id"]] = r["fp"] or ""

                rows = []
                for it in items:
                    tid = it.get("id") or ""
                    if not tid:
                        continue
                    fp = _turn_fingerprint(it)
                    if known.get(tid) == fp:
                        continue
                    rows.append((
                        tid,
                        it.get("session_id") or "",
                        int(it.get("time") or 0),
                        int(it.get("input") or 0),
                        int(it.get("output") or 0),
                        int(it.get("reasoning") or 0),
                        int(it.get("cache_read") or 0),
                        int(it.get("cache_write") or 0),
                        int(it.get("total") or 0),
                        it.get("model") or "unknown",
                        it.get("provider") or "unknown",
                        it.get("finish") or "",
                        int(it.get("duration") or 0),
                        int(it.get("ttft") or 0),
                        int(it.get("ttft_text") or 0),
                        int(it.get("gen_ms") or 0),
                        float(it.get("speed") or 0),
                        float(it.get("thru") or 0),
                        fp,
                    ))
                if rows:
                    cur.executemany(
                        """
                        INSERT INTO turn (
                            id, session_id, ts, input, output, reasoning, cache_read, cache_write,
                            total, model, provider, finish, duration_ms, ttft_ms, ttft_text_ms, gen_ms, speed, thru, fp
                        ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                        ON CONFLICT(id) DO UPDATE SET
                            session_id=excluded.session_id, ts=excluded.ts, input=excluded.input,
                            output=excluded.output, reasoning=excluded.reasoning,
                            cache_read=excluded.cache_read, cache_write=excluded.cache_write,
                            total=excluded.total, model=excluded.model, provider=excluded.provider,
                            finish=excluded.finish, duration_ms=excluded.duration_ms,
                            ttft_ms=CASE WHEN excluded.ttft_ms > 0 THEN excluded.ttft_ms ELSE turn.ttft_ms END,
                            ttft_text_ms=CASE WHEN excluded.ttft_text_ms > 0 THEN excluded.ttft_text_ms ELSE turn.ttft_text_ms END,
                            gen_ms=CASE WHEN excluded.gen_ms > 0 THEN excluded.gen_ms ELSE turn.gen_ms END,
                            speed=excluded.speed,
                            thru=excluded.thru, fp=excluded.fp
                        """,
                        rows,
                    )

                srows = []
                for sid, sm in ((meta or {}).get("sessions") or {}).items():
                    if not sid:
                        continue
                    directory = sm.get("directory") or ""
                    if directory:
                        pname = os.path.basename(directory.rstrip("/\\")) or directory
                    else:
                        pname = "(未分配目录)"
                    srows.append((
                        sid,
                        sm.get("title") or "",
                        directory,
                        pname,
                        int(sm.get("created") or 0),
                        int(sm.get("updated") or 0),
                    ))
                if srows:
                    cur.executemany(
                        """
                        INSERT INTO session_meta (id, title, directory, project_name, created, updated)
                        VALUES (?,?,?,?,?,?)
                        ON CONFLICT(id) DO UPDATE SET
                            title=excluded.title, directory=excluded.directory,
                            project_name=excluded.project_name, created=excluded.created,
                            updated=excluded.updated
                        """,
                        srows,
                    )
                if watermark:
                    cur.execute(
                        """
                        INSERT INTO sync_state (key, value) VALUES ('msg_scan_wm', ?)
                        ON CONFLICT(key) DO UPDATE SET value = excluded.value
                        """,
                        (str(int(watermark)),),
                    )
                conn.commit()
                return True
            except Exception:
                try:
                    conn.rollback()
                except Exception:
                    pass
                raise
            finally:
                conn.close()
    except Exception as e:
        print(f"[archive] 写入失败（统计仍可用，水位线不动，下次重扫）: {e}")
        return False


def load_archive_items() -> List[Dict[str, Any]]:
    """归档库全量统计行（含会话元信息），供与当前库合并。"""
    try:
        conn = _arch_db()
    except Exception:
        return []
    try:
        rows = conn.execute(
            """
            SELECT t.id, t.session_id, t.ts, t.input, t.output, t.reasoning, t.cache_read,
                   t.cache_write, t.total, t.model, t.provider, t.finish, t.duration_ms,
                   t.ttft_ms, t.ttft_text_ms, t.gen_ms, t.speed, t.thru,
                   m.title, m.directory, m.project_name
            FROM turn t LEFT JOIN session_meta m ON m.id = t.session_id
            """
        ).fetchall()
    except Exception:
        return []
    finally:
        conn.close()

    items: List[Dict[str, Any]] = []
    for r in rows:
        sid = r["session_id"] or ""
        title = (r["title"] or "").strip()
        items.append({
            "id": r["id"],
            "session_id": sid,
            "title": title or sid[:16],
            "directory": r["directory"] or "",
            "project_name": r["project_name"] or "(未分配目录)",
            "time": int(r["ts"] or 0),
            "input": int(r["input"] or 0),
            "output": int(r["output"] or 0),
            "reasoning": int(r["reasoning"] or 0),
            "cache_read": int(r["cache_read"] or 0),
            "cache_write": int(r["cache_write"] or 0),
            "total": int(r["total"] or 0),
            "model": r["model"] or "unknown",
            "provider": r["provider"] or "unknown",
            "finish": r["finish"] or "",
            "duration": int(r["duration_ms"] or 0),
            "msg_time": int(r["ts"] or 0),
            "ttft": int(r["ttft_ms"] or 0),
            "ttft_text": int(r["ttft_text_ms"] or 0),
            "gen_ms": int(r["gen_ms"] or 0),
            "speed": float(r["speed"] or 0),
            "thru": float(r["thru"] or 0),
        })
    return items


def session_meta_lookup(session_id: str) -> Optional[Dict[str, Any]]:
    """会话元信息：优先当前库；会话已被删除时回退归档库。"""
    try:
        conn = open_db()
        try:
            c = conn.cursor()
            c.execute(
                "SELECT title, directory, time_created, time_updated FROM session WHERE id = ?",
                (session_id,),
            )
            r = c.fetchone()
        finally:
            conn.close()
        if r:
            return {
                "title": (r["title"] or "").strip(),
                "directory": r["directory"] or "",
                "created": int(r["time_created"] or 0),
                "updated": int(r["time_updated"] or 0),
            }
    except Exception:
        pass
    try:
        conn = _arch_db()
        try:
            c = conn.cursor()
            c.execute(
                "SELECT title, directory, created, updated FROM session_meta WHERE id = ?",
                (session_id,),
            )
            r = c.fetchone()
        finally:
            conn.close()
        if r:
            return {
                "title": (r["title"] or "").strip(),
                "directory": r["directory"] or "",
                "created": int(r["created"] or 0),
                "updated": int(r["updated"] or 0),
            }
    except Exception:
        pass
    return None


def load_full_items(force: bool = False) -> List[Dict[str, Any]]:
    """全量 assistant token 行（带内存缓存，供各 range 复用）。"""
    global _FULL_ITEMS, _FULL_META, _FULL_ITEMS_AT, _ITEMS_GEN
    if (
        not force
        and _FULL_ITEMS is not None
        and _FULL_META is not None
        and time.time() - _FULL_ITEMS_AT < _FULL_ITEMS_TTL
    ):
        return _FULL_ITEMS

    with _SCAN_LOCK:
        # 双重检查：排队等锁期间可能已被别的线程刷新，避免重复扫描
        if (
            not force
            and _FULL_ITEMS is not None
            and _FULL_META is not None
            and time.time() - _FULL_ITEMS_AT < _FULL_ITEMS_TTL
        ):
            return _FULL_ITEMS
        items, meta = _scan_items()
        _FULL_ITEMS = items
        _FULL_META = meta
        _FULL_ITEMS_AT = time.time()
        _ITEMS_GEN += 1  # 派生缓存（aggregate 等）随数据版本整体失效
        return items


def _evict_idle_caches() -> None:
    """空闲一段时间后释放全量 items 与派生缓存；由 main() 启动的守护线程周期调用。

    活跃使用时每次请求最多 180 秒就会重扫并刷新 _FULL_ITEMS_AT，不会被误清；
    只有持续无请求（超过 TTL + 宽限）才清空，下次访问时按水位线增量重建。
    """
    global _FULL_ITEMS, _FULL_META, _FULL_ITEMS_AT
    while True:
        time.sleep(60)
        try:
            if _FULL_ITEMS is None:
                continue
            if time.time() - _FULL_ITEMS_AT < _FULL_ITEMS_TTL + _IDLE_EVICT_GRACE:
                continue
            with _SCAN_LOCK:
                # 等锁期间可能已有请求触发重扫，二次确认后再清
                if _FULL_ITEMS is None or time.time() - _FULL_ITEMS_AT < _FULL_ITEMS_TTL + _IDLE_EVICT_GRACE:
                    continue
                _FULL_ITEMS = None
                _FULL_META = None
                _FULL_ITEMS_AT = 0.0
            cache_clear()
            gc.collect()
        except Exception:
            pass


def _scan_items() -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    """扫源库（按水位线增量）并合并归档，返回 (items, meta)。调用方需持 _SCAN_LOCK。"""
    # 水位线：0 = 首次建仓需整表扫；>0 = 只取 time_updated >= 水位线的行
    # （含被事后改写的旧行，因此新增与改写都能捕获）
    try:
        wm = scan_watermark()
    except Exception:
        wm = 0

    conn = open_db()
    try:
        c = conn.cursor()
        cols = "id, session_id, data, time_created, time_updated"
        # SQL 预过滤：只取 assistant，显著减少 JSON 解析量
        try:
            if wm > 0:
                c.execute(
                    f"SELECT {cols} FROM message"
                    " WHERE time_updated >= ? AND json_extract(data, '$.role') = 'assistant'",
                    (wm,),
                )
            else:
                c.execute(f"SELECT {cols} FROM message WHERE json_extract(data, '$.role') = 'assistant'")
            rows = c.fetchall()
            if not rows and wm <= 0:
                raise sqlite3.OperationalError("empty json_extract")
        except Exception:
            if wm > 0:
                c.execute(f"SELECT {cols} FROM message WHERE time_updated >= ?", (wm,))
            else:
                c.execute(f"SELECT {cols} FROM message")
            rows = c.fetchall()
        meta = _load_session_meta()
    finally:
        conn.close()

    max_tu = 0
    for r in rows:
        try:
            tu = int(r["time_updated"] or 0)
        except Exception:
            tu = 0
        if tu > max_tu:
            max_tu = tu

    spans = load_part_spans_for([r["id"] for r in rows])

    sessions = meta["sessions"]
    scanned: List[Dict[str, Any]] = []
    for r in rows:
        parsed = parse_tokens(r["data"])
        if not parsed:
            continue
        if not parsed.get("msg_time"):
            parsed["msg_time"] = int(r["time_created"] or 0)
        attach_speed(r["id"], parsed, spans.get(r["id"]))
        tc = parsed["msg_time"] or int(r["time_created"] or 0)
        sid = r["session_id"] or ""
        smeta = sessions.get(sid) or {}
        directory = smeta.get("directory") or ""
        if directory:
            pname = os.path.basename(directory.rstrip("/\\")) or directory
        else:
            pname = "(未分配目录)"
        scanned.append(
            {
                "id": r["id"],
                "session_id": sid,
                "title": smeta.get("title") or sid[:16],
                "directory": directory,
                "project_name": pname,
                "time": tc,
                **parsed,
            }
        )
    archive_sync(scanned, meta, watermark=max_tu or None)

    merged: Dict[str, Any] = {}
    for it in load_archive_items():
        iid = it.get("id") or ""
        if iid:
            merged[iid] = it
    for it in scanned:
        merged[it["id"]] = it  # 当前库同 id 覆盖归档（更新过的行）
    return sorted(merged.values(), key=lambda x: x["time"]), meta


def parse_filter(qs: Dict[str, str]) -> Tuple[Optional[set], Optional[set]]:
    """解析 providers / models 过滤参数（逗号分隔）；空 = 不过滤。"""
    prov = {x.strip() for x in (qs.get("providers") or "").split(",") if x.strip()}
    mods = {x.strip() for x in (qs.get("models") or "").split(",") if x.strip()}
    return (prov or None, mods or None)


def item_match(it: Dict[str, Any], providers: Optional[set], models: Optional[set]) -> bool:
    if providers and (it.get("provider") or "unknown") not in providers:
        return False
    if models and (it.get("model") or "unknown") not in models:
        return False
    return True


def filter_sig(providers: Optional[set], models: Optional[set]) -> str:
    if not providers and not models:
        return ""
    return "|" + json.dumps([sorted(providers or []), sorted(models or [])], ensure_ascii=False)


def filter_options() -> Dict[str, List[str]]:
    """全部可选 provider / model（不受过滤影响，供下拉选项）。"""
    cache_key = "filteropts"
    hit = cache_get(cache_key)
    if hit is not None:
        return hit
    items = load_full_items()
    res = {
        "providers": sorted({(it.get("provider") or "unknown") for it in items}),
        "models": sorted({(it.get("model") or "unknown") for it in items}),
    }
    cache_set(cache_key, res)
    return res


def collect_rows(range_key: str, min_days: int = 0, providers: Optional[set] = None, models: Optional[set] = None) -> List[Dict[str, Any]]:
    """读取范围内所有有效 assistant token 消耗。min_days 会放宽窗口（用于日历热力图）。"""
    days = range_days(range_key)
    now_ms = int(time.time() * 1000)
    if days is None:
        since_ms = 0
    else:
        effective = max(days, min_days) if min_days > 0 else days
        if (range_key or "").lower() in ("today", "1") and min_days <= 0:
            local = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
            since_ms = int(local.timestamp() * 1000)
        else:
            since_ms = now_ms - effective * 86400 * 1000

    all_items = load_full_items()
    rows = all_items if since_ms <= 0 else [it for it in all_items if it["time"] >= since_ms]
    if providers or models:
        rows = [it for it in rows if item_match(it, providers, models)]
    return rows


def aggregate(range_key: str, providers: Optional[set] = None, models: Optional[set] = None) -> Dict[str, Any]:
    """主统计：KPI + 每日序列 + 模型/项目/会话/小时。"""
    cache_key = f"agg:{range_key}{filter_sig(providers, models)}"
    hit = cache_get(cache_key)
    if hit is not None:
        return hit

    # ── 历史累计（不受顶部区间影响，供「历史累计」卡片）──
    # 注意：必须在函数开头算，后面 models 会被累加器重新赋值遮蔽掉过滤参数
    all_items = load_full_items()
    if providers or models:
        all_items = [it for it in all_items if item_match(it, providers, models)]
    all_tokens = sum(it["total"] for it in all_items)
    all_time = {
        "tokens": all_tokens,
        "fmt": format_token_lx(all_tokens),
        "turns": len(all_items),
        "sessions": len({it["session_id"] for it in all_items if it["session_id"]}),
        "models": len({it.get("model") or "unknown" for it in all_items}),
    }

    # 热力图至少铺 26 周，观感接近 GitHub contribution graph
    HEATMAP_MIN_DAYS = 182
    items_all = collect_rows(range_key, min_days=HEATMAP_MIN_DAYS, providers=providers, models=models)
    days = range_days(range_key)
    now = datetime.now()
    today_str = now.strftime("%Y-%m-%d")

    # range cutoff for KPI / tables / hourly
    if days is None:
        range_since = 0
    elif (range_key or "").lower() in ("today", "1"):
        local = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
        range_since = int(local.timestamp() * 1000)
    else:
        range_since = int((time.time() - days * 86400) * 1000)

    items = [it for it in items_all if it["time"] >= range_since] if range_since else list(items_all)

    # chart / heatmap day list
    # 日历热力图始终铺满 HEATMAP_MIN_DAYS，与顶部时间范围解耦（副标题保持「最近 N 天」）
    heat_days = HEATMAP_MIN_DAYS
    if days is None:
        if items_all:
            first = datetime.fromtimestamp(items_all[0]["time"] / 1000)
            span = (now - first).days + 1
            chart_days = max(1, span)
        else:
            chart_days = 7
    elif (range_key or "").lower() in ("today", "1"):
        chart_days = 1
    else:
        chart_days = days

    # heatmap day slots (always wide enough for calendar)
    heat_map: Dict[str, Dict[str, Any]] = {}
    for i in range(heat_days - 1, -1, -1):
        d = (now - timedelta(days=i)).strftime("%Y-%m-%d")
        heat_map[d] = {
            "date": d,
            "label": d[5:],
            "weekday": (now - timedelta(days=i)).weekday(),
            "tokens": 0,
            "turns": 0,
            "input": 0,
            "output": 0,
            "reasoning": 0,
            "cache": 0,
            "cache_read": 0,
            "cache_write": 0,
            "is_today": d == today_str,
            "models": defaultdict(int),
        }

    day_map: Dict[str, Dict[str, Any]] = {}
    for i in range(chart_days - 1, -1, -1):
        d = (now - timedelta(days=i)).strftime("%Y-%m-%d")
        day_map[d] = {
            "date": d,
            "label": d[5:],
            "weekday": (now - timedelta(days=i)).weekday(),  # Mon=0
            "tokens": 0,
            "turns": 0,
            "input": 0,
            "output": 0,
            "reasoning": 0,
            "cache": 0,
            "is_today": d == today_str,
            "models": defaultdict(int),
        }

    model_agg: Dict[str, Dict[str, int]] = defaultdict(
        lambda: {
            "tokens": 0,
            "turns": 0,
            "input": 0,
            "output": 0,
            "reasoning": 0,
            "cache_read": 0,
            "cache_write": 0,
        }
    )
    provider_agg: Dict[str, Dict[str, Any]] = defaultdict(
        lambda: {
            "tokens": 0,
            "turns": 0,
            "input": 0,
            "output": 0,
            "reasoning": 0,
            "cache_read": 0,
            "cache_write": 0,
            "durations": [],
            "ttfts": [],
            "speeds": [],
            "thrus": [],
            "model_stats": defaultdict(new_mstat),
            "sessions": set(),
            "last": 0,
        }
    )
    sess_agg: Dict[str, Dict[str, Any]] = {}
    proj_agg: Dict[str, Dict[str, Any]] = {}
    model_durations: Dict[str, List[int]] = defaultdict(list)
    hour_tokens = [0] * 24
    hour_turns = [0] * 24
    hour_models: List[Dict[str, Dict[str, int]]] = [defaultdict(new_mstat) for _ in range(24)]
    # weekday(0=Mon) × hour
    wd_hour: List[List[int]] = [[0] * 24 for _ in range(7)]
    wd_hour_turns: List[List[int]] = [[0] * 24 for _ in range(7)]
    wd_hour_models: List[List[Dict[str, int]]] = [[defaultdict(int) for _ in range(24)] for _ in range(7)]
    heat_model_stats: Dict[str, Dict[str, Dict[str, int]]] = defaultdict(lambda: defaultdict(new_mstat))

    total = 0
    total_today = 0
    total_turns = 0
    sum_in = sum_out = sum_reason = sum_cr = sum_cw = 0
    all_durations: List[int] = []
    all_ttft: List[int] = []
    all_ttft_text: List[int] = []
    all_speeds: List[float] = []
    all_thrus: List[float] = []
    model_ttft: Dict[str, List[int]] = defaultdict(list)
    model_speeds: Dict[str, List[float]] = defaultdict(list)
    model_thrus: Dict[str, List[float]] = defaultdict(list)
    tool_call_turns = 0

    # heatmap: always fill from wider window
    for it in items_all:
        t = it["total"]
        dk = day_key(it["time"])
        if dk in heat_map:
            slot = heat_map[dk]
            slot["tokens"] += t
            slot["turns"] += 1
            slot["input"] += it["input"]
            slot["output"] += it["output"] + it["reasoning"]
            slot["cache"] += it["cache_read"] + it["cache_write"]
            slot["cache_read"] += it["cache_read"]
            slot["cache_write"] += it["cache_write"]
            slot["models"][it["model"]] += t
            bump_mstat(heat_model_stats[dk][it["model"]], it, t)

    for it in items:
        t = it["total"]
        total += t
        total_turns += 1
        sum_in += it["input"]
        sum_out += it["output"]
        sum_reason += it["reasoning"]
        sum_cr += it["cache_read"]
        sum_cw += it["cache_write"]

        mid = it["model"]
        dk = day_key(it["time"])
        if dk in day_map:
            slot = day_map[dk]
            slot["tokens"] += t
            slot["turns"] += 1
            slot["input"] += it["input"]
            slot["output"] += it["output"] + it["reasoning"]
            slot["cache"] += it["cache_read"] + it["cache_write"]
            slot["models"][mid] += t
        if dk == today_str:
            total_today += t

        hour = datetime.fromtimestamp(it["time"] / 1000).hour
        hour_tokens[hour] += t
        hour_turns[hour] += 1
        bump_mstat(hour_models[hour][mid], it, t)
        wd = datetime.fromtimestamp(it["time"] / 1000).weekday()
        wd_hour[wd][hour] += t
        wd_hour_turns[wd][hour] += 1
        wd_hour_models[wd][hour][mid] += t

        m = model_agg[mid]
        m["tokens"] += t
        m["turns"] += 1
        m["input"] += it["input"]
        m["output"] += it["output"]
        m["reasoning"] += it["reasoning"]
        m["cache_read"] += it["cache_read"]
        m["cache_write"] += it["cache_write"]
        if it["time"] > m.get("last", 0):
            m["last"] = it["time"]

        if it.get("duration", 0) > 0:
            all_durations.append(it["duration"])
            model_durations[mid].append(it["duration"])
        if it.get("finish") == "tool-calls":
            tool_call_turns += 1

        pid = it.get("provider") or "unknown"
        pv = provider_agg[pid]
        pv["tokens"] += t
        pv["turns"] += 1
        pv["input"] += it["input"]
        pv["output"] += it["output"]
        pv["reasoning"] += it["reasoning"]
        pv["cache_read"] += it["cache_read"]
        pv["cache_write"] += it["cache_write"]
        if it.get("duration", 0) > 0:
            pv["durations"].append(it["duration"])
        pv["last"] = max(pv["last"], it["time"])
        bump_mstat(pv["model_stats"][mid], it, t)

        if it.get("ttft", 0) > 0:
            all_ttft.append(it["ttft"])
            model_ttft[mid].append(it["ttft"])
            pv["ttfts"].append(it["ttft"])
        if it.get("ttft_text", 0) > 0:
            all_ttft_text.append(it["ttft_text"])
        if it.get("speed", 0) > 0:
            all_speeds.append(it["speed"])
            model_speeds[mid].append(it["speed"])
            pv["speeds"].append(it["speed"])
        if it.get("thru", 0) > 0:
            all_thrus.append(it["thru"])
            model_thrus[mid].append(it["thru"])
            pv["thrus"].append(it["thru"])

        sid = it["session_id"]
        if sid:
            pv["sessions"].add(sid)
            s = sess_agg.setdefault(
                sid,
                {
                    "id": sid,
                    "title": it["title"],
                    "directory": it["directory"],
                    "project_name": it["project_name"],
                    "tokens": 0,
                    "turns": 0,
                    "input": 0,
                    "output": 0,
                    "reasoning": 0,
                    "cache_read": 0,
                    "cache_write": 0,
                    "last": 0,
                    "models": defaultdict(int),
                },
            )
            s["tokens"] += t
            s["turns"] += 1
            s["input"] += it["input"]
            s["output"] += it["output"]
            s["reasoning"] += it["reasoning"]
            s["cache_read"] += it["cache_read"]
            s["cache_write"] += it["cache_write"]
            s["last"] = max(s["last"], it["time"])
            s["models"][it["model"]] += t
            if it["title"] and (not s["title"] or len(it["title"]) > len(s["title"])):
                pass

        pkey = it["project_name"] or "(未分配目录)"
        p = proj_agg.setdefault(
            pkey,
            {
                "name": pkey,
                "path": it["directory"] if pkey != "(未分配目录)" else "",
                "tokens": 0,
                "turns": 0,
                "input": 0,
                "output": 0,
                "cache_read": 0,
                "cache_write": 0,
                "sessions": set(),
                "model_stats": defaultdict(lambda: {
                    "tokens": 0, "turns": 0, "input": 0, "output": 0, "reasoning": 0, "cache_read": 0, "cache_write": 0,
                }),
            },
        )
        p["tokens"] += t
        p["turns"] += 1
        p["input"] += it["input"]
        p["output"] += it["output"] + it["reasoning"]
        p["cache_read"] += it["cache_read"]
        p["cache_write"] += it["cache_write"]
        if it["time"] > p.get("last", 0):
            p["last"] = it["time"]
        if sid:
            p["sessions"].add(sid)
        bump_mstat(p["model_stats"][it["model"]], it, t)

    days_list = []
    max_day = max((d["tokens"] for d in day_map.values()), default=0) or 1
    for d in day_map.values():
        models = [
            {"model": mid, "tokens": mt, "share": round(mt / d["tokens"] * 100, 1) if d["tokens"] else 0}
            for mid, mt in sorted(d["models"].items(), key=lambda x: -x[1])
        ][:6]
        days_list.append(
            {
                "date": d["date"],
                "label": d["label"],
                "weekday": d["weekday"],
                "tokens": d["tokens"],
                "turns": d["turns"],
                "input": d["input"],
                "output": d["output"],
                "cache": d["cache"],
                "is_today": d["is_today"],
                "pct": round(d["tokens"] / max_day * 100),
                "fmt": format_token_lx(d["tokens"]),
                "models": models,
            }
        )
    days_list.sort(key=lambda x: x["date"])

    # 模型 -> [(sid, tokens)] 一次倒排，替代 O(模型×会话) 的双重扫描
    sess_by_model: Dict[str, List[Tuple[str, int]]] = defaultdict(list)
    for sid, s in sess_agg.items():
        for mid_, mt_ in (s.get("models") or {}).items():
            if mt_ > 0:
                sess_by_model[mid_].append((sid, mt_))

    by_model = []
    for mid, m in sorted(model_agg.items(), key=lambda x: -x[1]["tokens"]):
        top_sess = []
        for sid, mt in sess_by_model.get(mid, ()):
            s = sess_agg[sid]
            top_sess.append(
                {
                    "id": sid,
                    "title": (s["title"] or sid)[:60],
                    "tokens": mt,
                    "fmt": format_token_lx(mt),
                    "project_name": s["project_name"],
                    "share": round(mt / s["tokens"] * 100, 1) if s["tokens"] else 0,
                }
            )
        top_sess.sort(key=lambda x: -x["tokens"])
        durs = sorted(model_durations.get(mid) or [])
        avg_dur = int(round(sum(durs) / len(durs))) if durs else 0
        ttft_vals = sorted(model_ttft.get(mid) or [])
        speed_vals = sorted(model_speeds.get(mid) or [])
        thru_vals = sorted(model_thrus.get(mid) or [])
        by_model.append(
            {
                "model": mid,
                "tokens": m["tokens"],
                "fmt": format_token_lx(m["tokens"]),
                "share": round(m["tokens"] / total * 100, 1) if total else 0,
                "turns": m["turns"],
                "avg": round(m["tokens"] / m["turns"]) if m["turns"] else 0,
                "avg_fmt": format_token_lx(m["tokens"] / m["turns"]) if m["turns"] else "0",
                "input": m["input"],
                "output": m["output"],
                "reasoning": m["reasoning"],
                "cache": m["cache_read"] + m["cache_write"],
                "cache_read": m["cache_read"],
                "cache_write": m["cache_write"],
                "cache_hit": cache_hit_rate(m["cache_read"], m["cache_write"], m["input"]),
                "sessions": len(top_sess),
                "last": m.get("last", 0),
                "last_label": datetime.fromtimestamp(m.get("last", 0) / 1000).strftime("%m-%d %H:%M") if m.get("last") else "",
                "avg_duration_ms": avg_dur,
                "avg_duration_fmt": format_duration_ms(avg_dur),
                "ttft_p50_ms": percentile(ttft_vals, 50),
                "ttft_p50_fmt": format_duration_ms(percentile(ttft_vals, 50)),
                "speed_p50": percentile_f(speed_vals, 50),
                "speed_n": len(speed_vals),
                "thru_p50": percentile_f(thru_vals, 50),
                "top_sessions": top_sess[:8],
            }
        )

    by_provider = []
    for pid, pv in sorted(provider_agg.items(), key=lambda x: -x[1]["tokens"]):
        models = [
            pack_mstat(mid, st, pv["tokens"])
            for mid, st in sorted(pv["model_stats"].items(), key=lambda x: -x[1]["tokens"])
        ]
        top_sess = []
        for sid in pv["sessions"]:
            s = sess_agg.get(sid)
            if not s:
                continue
            top_sess.append(
                {
                    "id": sid,
                    "title": (s["title"] or sid)[:60],
                    "tokens": s["tokens"],
                    "fmt": format_token_lx(s["tokens"]),
                    "turns": s["turns"],
                    "project_name": s["project_name"],
                }
            )
        top_sess.sort(key=lambda x: -x["tokens"])
        durs = sorted(pv["durations"])
        avg_dur = int(round(sum(durs) / len(durs))) if durs else 0
        turns = pv["turns"] or 0
        ttft_vals = sorted(pv.get("ttfts") or [])
        speed_vals = sorted(pv.get("speeds") or [])
        thru_vals = sorted(pv.get("thrus") or [])
        by_provider.append(
            {
                "provider": pid,
                "tokens": pv["tokens"],
                "fmt": format_token_lx(pv["tokens"]),
                "share": round(pv["tokens"] / total * 100, 1) if total else 0,
                "turns": turns,
                "avg": round(pv["tokens"] / turns) if turns else 0,
                "avg_fmt": format_token_lx(pv["tokens"] / turns) if turns else "0",
                "input": pv["input"],
                "output": pv["output"],
                "reasoning": pv["reasoning"],
                "cache": pv["cache_read"] + pv["cache_write"],
                "cache_read": pv["cache_read"],
                "cache_write": pv["cache_write"],
                "cache_hit": cache_hit_rate(pv["cache_read"], pv["cache_write"], pv["input"]),
                "sessions": len(pv["sessions"]),
                "models_count": len(models),
                "last": pv["last"],
                "last_label": datetime.fromtimestamp(pv["last"] / 1000).strftime("%m-%d %H:%M") if pv["last"] else "",
                "avg_duration_ms": avg_dur,
                "avg_duration_fmt": format_duration_ms(avg_dur),
                "p50_duration_ms": percentile(durs, 50),
                "p50_duration_fmt": format_duration_ms(percentile(durs, 50)),
                "ttft_p50_ms": percentile(ttft_vals, 50),
                "ttft_p50_fmt": format_duration_ms(percentile(ttft_vals, 50)),
                "speed_p50": percentile_f(speed_vals, 50),
                "speed_n": len(speed_vals),
                "thru_p50": percentile_f(thru_vals, 50),
                "models": models,
                "top_sessions": top_sess[:8],
            }
        )

    by_session = []
    for sid, s in sorted(sess_agg.items(), key=lambda x: -x[1]["tokens"])[:50]:
        models = [
            {"model": mid, "tokens": mt, "share": round(mt / s["tokens"] * 100, 1) if s["tokens"] else 0}
            for mid, mt in sorted(s["models"].items(), key=lambda x: -x[1])
        ]
        by_session.append(
            {
                "id": sid,
                "title": (s["title"] or sid)[:80],
                "directory": s["directory"],
                "project_name": s["project_name"],
                "tokens": s["tokens"],
                "fmt": format_token_lx(s["tokens"]),
                "share": round(s["tokens"] / total * 100, 1) if total else 0,
                "turns": s["turns"],
                "last": s["last"],
                "last_label": datetime.fromtimestamp(s["last"] / 1000).strftime("%m-%d %H:%M") if s["last"] else "",
                "input": s.get("input", 0),
                "output": s.get("output", 0) + s.get("reasoning", 0),
                "cache": s.get("cache_read", 0) + s.get("cache_write", 0),
                "avg": round(s["tokens"] / s["turns"]) if s["turns"] else 0,
                "avg_fmt": format_token_lx(s["tokens"] / s["turns"]) if s["turns"] else "0",
                "cache_hit": cache_hit_rate(s["cache_read"], s["cache_write"], s["input"]),
                "models": models[:4],
            }
        )
    max_sess = by_session[0]["tokens"] if by_session else 1
    for s in by_session:
        s["pct"] = round(s["tokens"] / max_sess * 100) if max_sess else 0

    by_project = []
    for pkey, p in sorted(proj_agg.items(), key=lambda x: -x[1]["tokens"])[:30]:
        models = [
            pack_mstat(mid, st, p["tokens"])
            for mid, st in sorted(p["model_stats"].items(), key=lambda x: -x[1]["tokens"])
        ]
        top_sess = []
        for sid, s in sess_agg.items():
            if s["project_name"] == p["name"] or (p["path"] and s["directory"] == p["path"]):
                top_sess.append(
                    {
                        "id": sid,
                        "title": (s["title"] or sid)[:60],
                        "tokens": s["tokens"],
                        "fmt": format_token_lx(s["tokens"]),
                        "turns": s["turns"],
                        "models": [
                            {"model": mid, "tokens": mt, "share": round(mt / s["tokens"] * 100, 1) if s["tokens"] else 0}
                            for mid, mt in sorted(s["models"].items(), key=lambda x: -x[1])[:3]
                        ],
                    }
                )
        top_sess.sort(key=lambda x: -x["tokens"])
        by_project.append(
            {
                "name": p["name"],
                "path": p["path"],
                "tokens": p["tokens"],
                "fmt": format_token_lx(p["tokens"]),
                "share": round(p["tokens"] / total * 100, 1) if total else 0,
                "turns": p["turns"],
                "sessions": len(p["sessions"]),
                "input": p.get("input", 0),
                "output": p.get("output", 0),
                "cache": p.get("cache_read", 0) + p.get("cache_write", 0),
                "avg": round(p["tokens"] / p["turns"]) if p["turns"] else 0,
                "avg_fmt": format_token_lx(p["tokens"] / p["turns"]) if p["turns"] else "0",
                "cache_hit": cache_hit_rate(p["cache_read"], p["cache_write"], p["input"]),
                "last": p.get("last", 0),
                "last_label": datetime.fromtimestamp(p.get("last", 0) / 1000).strftime("%m-%d %H:%M") if p.get("last") else "",
                "models": models,
                "top_sessions": top_sess[:8],
            }
        )
    max_proj = by_project[0]["tokens"] if by_project else 1
    for p in by_project:
        p["pct"] = round(p["tokens"] / max_proj * 100) if max_proj else 0

    max_hour = max(hour_tokens) if hour_tokens else 0
    # top overall models for hourly stacking
    top_models = [m["model"] for m in by_model[:5]]
    hourly = []
    for h in range(24):
        hm = hour_models[h]
        stacks = []
        other = {"tokens": 0, "turns": 0, "input": 0, "output": 0, "reasoning": 0, "cache_read": 0, "cache_write": 0}
        for mid in top_models:
            st = hm.get(mid)
            if st:
                stacks.append(pack_mstat(mid, st, hour_tokens[h]))
        for mid, st in hm.items():
            if mid not in top_models:
                for k in other:
                    other[k] += st.get(k, 0)
        if other["tokens"] > 0 or other["turns"] > 0:
            stacks.append(pack_mstat("其他", other, hour_tokens[h]))
        else:
            stacks.append({"model": "其他", "tokens": 0, "fmt": "0", "share": 0, "turns": 0,
                           "input": 0, "output": 0, "reasoning": 0, "cache": 0, "cache_read": 0,
                           "cache_write": 0, "cache_hit": 0, "avg": 0, "avg_fmt": "0"})
        # hour-level cache/io aggregate
        h_in = h_out = h_cr = h_cw = 0
        for mid, st in hm.items():
            h_in += st.get("input", 0)
            h_out += st.get("output", 0) + st.get("reasoning", 0)
            h_cr += st.get("cache_read", 0)
            h_cw += st.get("cache_write", 0)
        hourly.append(
            {
                "hour": h,
                "tokens": hour_tokens[h],
                "turns": hour_turns[h],
                "fmt": format_token_lx(hour_tokens[h]),
                "pct": round(hour_tokens[h] / max_hour * 100) if max_hour else 0,
                "input": h_in,
                "output": h_out,
                "cache": h_cr + h_cw,
                "cache_read": h_cr,
                "cache_write": h_cw,
                "cache_hit": cache_hit_rate(h_cr, h_cw, h_in),
                "avg": round(hour_tokens[h] / hour_turns[h]) if hour_turns[h] else 0,
                "avg_fmt": format_token_lx(hour_tokens[h] / hour_turns[h]) if hour_turns[h] else "0",
                "stacks": stacks,
            }
        )

    peak_day = max(days_list, key=lambda d: d["tokens"], default=None)
    peak_hour = max(hourly, key=lambda h: h["tokens"], default=None)
    avg_daily = round(total / chart_days) if chart_days else 0

    # calendar weeks for GitHub-style heatmap (pad to full weeks, Mon start)
    heat_list = []
    max_heat = max((d["tokens"] for d in heat_map.values()), default=0) or 1
    for d in heat_map.values():
        hms = heat_model_stats.get(d["date"]) or {}
        models = [pack_mstat(mid, st, d["tokens"]) for mid, st in sorted(hms.items(), key=lambda x: -x[1]["tokens"])][:6]
        heat_list.append(
            {
                "date": d["date"],
                "label": d["label"],
                "weekday": d["weekday"],
                "tokens": d["tokens"],
                "turns": d["turns"],
                "input": d["input"],
                "output": d["output"],
                "cache": d["cache"],
                "cache_read": d.get("cache_read", 0),
                "cache_write": d.get("cache_write", 0),
                "cache_hit": cache_hit_rate(d.get("cache_read", 0), d.get("cache_write", 0), d.get("input", 0)),
                "avg": round(d["tokens"] / d["turns"]) if d["turns"] else 0,
                "avg_fmt": format_token_lx(d["tokens"] / d["turns"]) if d["turns"] else "0",
                "is_today": d["is_today"],
                "pct": round(d["tokens"] / max_heat * 100),
                "fmt": format_token_lx(d["tokens"]),
                "models": models,
            }
        )
    heat_list.sort(key=lambda x: x["date"])

    heatmap_weeks = []
    if heat_list:
        first = datetime.strptime(heat_list[0]["date"], "%Y-%m-%d")
        pad_start = first.weekday()  # Mon=0
        week: List[Optional[Dict[str, Any]]] = [None] * pad_start
        for d in heat_list:
            week.append(d)
            if len(week) == 7:
                heatmap_weeks.append(week)
                week = []
        if week:
            while len(week) < 7:
                week.append(None)
            heatmap_weeks.append(week)

    # ── 活跃统计：有消耗的天数与连续天数 ──
    active_flags = [(d["date"], d["tokens"] > 0) for d in days_list]
    active_days = sum(1 for _, act in active_flags if act)
    max_streak = cur_streak = 0
    for _, act in active_flags:
        if act:
            cur_streak += 1
            max_streak = max(max_streak, cur_streak)
        else:
            cur_streak = 0
    # 当前连续：从最后一天（含今天）往前数
    trailing = 0
    for _, act in reversed(active_flags):
        if act:
            trailing += 1
        else:
            break

    # ── 请求时长分位数 ──
    durs_sorted = sorted(all_durations)
    dur_p50 = percentile(durs_sorted, 50)
    dur_p90 = percentile(durs_sorted, 90)
    dur_max = durs_sorted[-1] if durs_sorted else 0
    dur_avg = int(round(sum(durs_sorted) / len(durs_sorted))) if durs_sorted else 0

    # ── 首 token / 速度分位数 ──
    ttft_sorted = sorted(all_ttft)
    ttft_text_sorted = sorted(all_ttft_text)
    speed_sorted = sorted(all_speeds)
    thru_sorted = sorted(all_thrus)
    ttft_p50 = percentile(ttft_sorted, 50)
    ttft_p90 = percentile(ttft_sorted, 90)
    ttft_text_p50 = percentile(ttft_text_sorted, 50)
    speed_p50 = percentile_f(speed_sorted, 50)
    speed_p90 = percentile_f(speed_sorted, 90)
    thru_p50 = percentile_f(thru_sorted, 50)

    # ── 环比：与上一个等长周期对比（today 与昨天同一时刻对比；all 不比） ──
    trend: Optional[Dict[str, Any]] = None
    rk = (range_key or "7").lower()
    if rk not in ("all", "0", "*"):
        if rk in ("today", "1"):
            local_today = now.replace(hour=0, minute=0, second=0, microsecond=0)
            prev_start = int((local_today - timedelta(days=1)).timestamp() * 1000)
            # 昨天同一时刻（今天 0 点到现在对应的昨日窗口）
            prev_end = int((now - timedelta(days=1)).timestamp() * 1000)
            window_label = "较昨日同时"
        else:
            n = days or 7
            prev_end = range_since
            prev_start = prev_end - n * 86400 * 1000
            window_label = f"较前 {n} 天"
        prev_tokens = prev_turns = 0
        for it in items_all:
            if prev_start <= it["time"] < prev_end:
                prev_tokens += it["total"]
                prev_turns += 1

        def _pct_delta(cur_v: int, prev_v: int) -> Optional[float]:
            if prev_v <= 0:
                return None
            return round((cur_v - prev_v) / prev_v * 100, 1)

        trend = {
            "label": window_label,
            "prev_tokens": prev_tokens,
            "prev_tokens_fmt": format_token_lx(prev_tokens),
            "prev_turns": prev_turns,
            "tokens_delta_pct": _pct_delta(total, prev_tokens),
            "turns_delta_pct": _pct_delta(total_turns, prev_turns),
        }

    result = {
        "ok": True,
        "range": range_key or "7",
        "range_label": range_label(range_key),
        "filter_options": filter_options(),
        "generated_at": int(time.time() * 1000),
        "db_path": str(MIMO_DB_PATH),
        "db_exists": MIMO_DB_PATH.exists(),
        "chart_days": chart_days,
        "heat_days": heat_days,
        "all_time": all_time,
        "totals": {
            "tokens": total,
            "fmt": format_token_lx(total),
            "today": total_today,
            "today_fmt": format_token_lx(total_today),
            "turns": total_turns,
            "input": sum_in,
            "output": sum_out,
            "reasoning": sum_reason,
            "cache_read": sum_cr,
            "cache_write": sum_cw,
            "cache": sum_cr + sum_cw,
            "cache_hit": cache_hit_rate(sum_cr, sum_cw, sum_in),
            "avg_daily": avg_daily,
            "avg_daily_fmt": format_token_lx(avg_daily),
            "avg_per_turn": round(total / total_turns) if total_turns else 0,
            "avg_per_turn_fmt": format_token_lx(total / total_turns) if total_turns else "0",
            "sessions": len(sess_agg),
            "projects": len(proj_agg),
            "models": len(model_agg),
            "providers": len(provider_agg),
            "tool_call_turns": tool_call_turns,
            "tool_call_pct": round(tool_call_turns / total_turns * 100, 1) if total_turns else 0,
            "duration_p50_ms": dur_p50,
            "duration_p50_fmt": format_duration_ms(dur_p50),
            "duration_p90_ms": dur_p90,
            "duration_p90_fmt": format_duration_ms(dur_p90),
            "duration_max_ms": dur_max,
            "duration_max_fmt": format_duration_ms(dur_max),
            "duration_avg_ms": dur_avg,
            "duration_avg_fmt": format_duration_ms(dur_avg),
            "duration_samples": len(durs_sorted),
            "ttft_p50_ms": ttft_p50,
            "ttft_p50_fmt": format_duration_ms(ttft_p50),
            "ttft_p90_ms": ttft_p90,
            "ttft_p90_fmt": format_duration_ms(ttft_p90),
            "ttft_samples": len(ttft_sorted),
            "ttft_text_p50_ms": ttft_text_p50,
            "ttft_text_p50_fmt": format_duration_ms(ttft_text_p50),
            "ttft_text_samples": len(ttft_text_sorted),
            "speed_p50": speed_p50,
            "speed_p50_fmt": format_speed(speed_p50),
            "speed_p90": speed_p90,
            "speed_samples": len(speed_sorted),
            "thru_p50": thru_p50,
            "thru_p50_fmt": format_speed(thru_p50),
            "thru_samples": len(thru_sorted),
        },
        "activity": {
            "active_days": active_days,
            "total_days": len(days_list),
            "max_streak": max_streak,
            "current_streak": trailing,
        },
        "trend": trend,
        "insights": {
            "peak_day": {
                "date": peak_day["date"],
                "label": peak_day["label"],
                "tokens": peak_day["tokens"],
                "fmt": peak_day["fmt"],
            }
            if peak_day and peak_day["tokens"] > 0
            else None,
            "peak_hour": {
                "hour": peak_hour["hour"],
                "tokens": peak_hour["tokens"],
                "fmt": peak_hour["fmt"],
            }
            if peak_hour and peak_hour["tokens"] > 0
            else None,
            "busiest_model": by_model[0] if by_model else None,
            "busiest_provider": by_provider[0] if by_provider else None,
            "busiest_project": by_project[0] if by_project else None,
            "busiest_session": by_session[0] if by_session else None,
        },
        "days": days_list,
        "heatmap_weeks": heatmap_weeks,
        "hourly": hourly,
        "hourly_models": top_models + ["其他"],
        "weekday_hour": {
            "labels": ["一", "二", "三", "四", "五", "六", "日"],
            "tokens": wd_hour,
            "turns": wd_hour_turns,
            "max": max(max(row) for row in wd_hour) if wd_hour else 0,
            "models": [
                [
                    [
                        {"model": mid, "tokens": mt}
                        for mid, mt in sorted(wd_hour_models[w][h].items(), key=lambda x: -x[1])
                    ][:6]
                    for h in range(24)
                ]
                for w in range(7)
            ],
        },
        "by_model": by_model,
        "by_provider": by_provider,
        "by_project": by_project,
        "by_session": by_session,
        "composition": {
            "input": sum_in,
            "output": sum_out,
            "reasoning": sum_reason,
            "cache_read": sum_cr,
            "cache_write": sum_cw,
            "cache": sum_cr + sum_cw,
            "total": total or 1,
            "input_pct": round(sum_in / total * 100, 1) if total else 0,
            "output_pct": round(sum_out / total * 100, 1) if total else 0,
            "reasoning_pct": round(sum_reason / total * 100, 1) if total else 0,
            "cache_pct": round((sum_cr + sum_cw) / total * 100, 1) if total else 0,
            "cache_read_pct": round(sum_cr / total * 100, 1) if total else 0,
            "cache_write_pct": round(sum_cw / total * 100, 1) if total else 0,
            "input_fmt": format_token_lx(sum_in),
            "output_fmt": format_token_lx(sum_out),
            "reasoning_fmt": format_token_lx(sum_reason),
            "cache_read_fmt": format_token_lx(sum_cr),
            "cache_write_fmt": format_token_lx(sum_cw),
        },
    }
    cache_set(cache_key, result)
    return result


def session_detail(session_id: str, providers: Optional[set] = None, models: Optional[set] = None) -> Dict[str, Any]:
    cache_key = f"sess:{session_id}{filter_sig(providers, models)}"
    hit = cache_get(cache_key)
    if hit is not None:
        return hit

    meta = session_meta_lookup(session_id)
    rows = [it for it in load_full_items() if it["session_id"] == session_id]
    rows.sort(key=lambda x: x["time"])

    turns = []
    totals = {
        "tokens": 0,
        "input": 0,
        "output": 0,
        "reasoning": 0,
        "cache_read": 0,
        "cache_write": 0,
        "turns": 0,
    }
    model_acc: Dict[str, Dict[str, int]] = defaultdict(lambda: {
        "tokens": 0, "turns": 0, "input": 0, "output": 0, "reasoning": 0, "cache_read": 0, "cache_write": 0,
    })
    provider_acc: Dict[str, Dict[str, int]] = defaultdict(lambda: {
        "tokens": 0, "turns": 0, "input": 0, "output": 0, "reasoning": 0, "cache_read": 0, "cache_write": 0,
    })
    sess_ttft: List[int] = []
    sess_ttft_text: List[int] = []
    sess_speed: List[float] = []
    sess_thru: List[float] = []

    for parsed in rows:
        if not item_match(parsed, providers, models):
            continue
        tc = parsed["time"]
        if parsed.get("ttft", 0) > 0:
            sess_ttft.append(parsed["ttft"])
        if parsed.get("ttft_text", 0) > 0:
            sess_ttft_text.append(parsed["ttft_text"])
        if parsed.get("speed", 0) > 0:
            sess_speed.append(parsed["speed"])
        if parsed.get("thru", 0) > 0:
            sess_thru.append(parsed["thru"])
        totals["tokens"] += parsed["total"]
        totals["input"] += parsed["input"]
        totals["output"] += parsed["output"]
        totals["reasoning"] += parsed["reasoning"]
        totals["cache_read"] += parsed["cache_read"]
        totals["cache_write"] += parsed["cache_write"]
        totals["turns"] += 1
        st = model_acc[parsed["model"]]
        st["tokens"] += parsed["total"]
        st["turns"] += 1
        st["input"] += parsed["input"]
        st["output"] += parsed["output"]
        st["reasoning"] += parsed["reasoning"]
        st["cache_read"] += parsed["cache_read"]
        st["cache_write"] += parsed["cache_write"]
        pv = provider_acc[parsed.get("provider") or "unknown"]
        pv["tokens"] += parsed["total"]
        pv["turns"] += 1
        pv["input"] += parsed["input"]
        pv["output"] += parsed["output"]
        pv["reasoning"] += parsed["reasoning"]
        pv["cache_read"] += parsed["cache_read"]
        pv["cache_write"] += parsed["cache_write"]
        turns.append(
            {
                "time": tc,
                "time_label": datetime.fromtimestamp(tc / 1000).strftime("%m-%d %H:%M:%S") if tc else "",
                "model": parsed["model"],
                "provider": parsed.get("provider") or "unknown",
                "duration": parsed.get("duration", 0),
                "duration_fmt": format_duration_ms(parsed.get("duration", 0)),
                "ttft": parsed.get("ttft", 0),
                "ttft_fmt": format_duration_ms(parsed.get("ttft", 0)),
                "ttft_text": parsed.get("ttft_text", 0),
                "ttft_text_fmt": format_duration_ms(parsed.get("ttft_text", 0)),
                "speed": parsed.get("speed", 0.0),
                "thru": parsed.get("thru", 0.0),
                **{k: parsed[k] for k in ("input", "output", "reasoning", "cache_read", "cache_write", "total")},
            }
        )

    result = {
        "ok": True,
        "id": session_id,
        "title": (meta or {}).get("title") or session_id,
        "directory": (meta or {}).get("directory") or "",
        "project_name": os.path.basename(((meta or {}).get("directory") or "").rstrip("/\\")) or "(未分配目录)",
        "created": int((meta or {}).get("created") or 0),
        "updated": int((meta or {}).get("updated") or 0),
        "totals": {
            **totals,
            "fmt": format_token_lx(totals["tokens"]),
            "cache_hit": cache_hit_rate(totals["cache_read"], totals["cache_write"], totals["input"]),
            "ttft_p50_ms": percentile(sorted(sess_ttft), 50),
            "ttft_p50_fmt": format_duration_ms(percentile(sorted(sess_ttft), 50)),
            "ttft_text_p50_ms": percentile(sorted(sess_ttft_text), 50),
            "ttft_text_p50_fmt": format_duration_ms(percentile(sorted(sess_ttft_text), 50)),
            "speed_p50": percentile_f(sorted(sess_speed), 50),
            "speed_p50_fmt": format_speed(percentile_f(sorted(sess_speed), 50)),
            "thru_p50": percentile_f(sorted(sess_thru), 50),
        },
        "models": [
            pack_mstat(mid, st, totals["tokens"])
            for mid, st in sorted(model_acc.items(), key=lambda x: -x[1]["tokens"])
        ],
        "providers": [
            pack_mstat(pid, st, totals["tokens"])
            for pid, st in sorted(provider_acc.items(), key=lambda x: -x[1]["tokens"])
        ],
        "turns": turns[-200:],
    }
    cache_set(cache_key, result)
    return result


def get_day_hourly(date_str: str, providers: Optional[set] = None, models: Optional[set] = None) -> Dict[str, Any]:
    """某一天的 24 小时分模型用量（供点选日历后联动时段活跃）。"""
    cache_key = f"dayh:{date_str}{filter_sig(providers, models)}"
    hit = cache_get(cache_key)
    if hit is not None:
        return hit
    try:
        day = datetime.strptime(date_str, "%Y-%m-%d")
    except ValueError:
        return {"ok": False, "error": "bad date"}
    start = int(day.replace(hour=0, minute=0, second=0, microsecond=0).timestamp() * 1000)
    end = start + 86400 * 1000
    # 取当天统计行；load_full_items 已合并「归档 ∪ 当前库」，被删会话仍计入
    items: List[Dict[str, Any]] = [
        it
        for it in load_full_items()
        if start <= it["time"] < end and item_match(it, providers, models)
    ]

    hour_tokens = [0] * 24
    hour_turns = [0] * 24
    hour_models: List[Dict[str, Dict[str, int]]] = [defaultdict(new_mstat) for _ in range(24)]
    for it in items:
        h = datetime.fromtimestamp(it["time"] / 1000).hour
        hour_tokens[h] += it["total"]
        hour_turns[h] += 1
        bump_mstat(hour_models[h][it["model"]], it, it["total"])

    # rank models for this day
    model_tot: Dict[str, int] = defaultdict(int)
    for st_list in hour_models:
        for mid, st in st_list.items():
            model_tot[mid] += st.get("tokens", 0)
    top_models = [mid for mid, _ in sorted(model_tot.items(), key=lambda x: -x[1])[:5]]

    max_hour = max(hour_tokens) if hour_tokens else 0
    hourly = []
    total = sum(hour_tokens)
    for h in range(24):
        hm = hour_models[h]
        stacks = []
        for mid in top_models:
            st = hm.get(mid)
            if st:
                stacks.append(pack_mstat(mid, st, hour_tokens[h]))
        o_tok = o_in = o_out = o_cr = o_cw = o_turns = 0
        for mid, st in hm.items():
            if mid not in top_models:
                o_tok += st.get("tokens", 0)
                o_in += st.get("input", 0)
                o_out += st.get("output", 0) + st.get("reasoning", 0)
                o_cr += st.get("cache_read", 0)
                o_cw += st.get("cache_write", 0)
                o_turns += st.get("turns", 0)
        if o_tok or o_turns:
            stacks.append(pack_mstat("其他", {
                "tokens": o_tok, "turns": o_turns, "input": o_in, "output": o_out,
                "reasoning": 0, "cache_read": o_cr, "cache_write": o_cw,
            }, hour_tokens[h]))
        hourly.append({
            "hour": h,
            "tokens": hour_tokens[h],
            "turns": hour_turns[h],
            "fmt": format_token_lx(hour_tokens[h]),
            "pct": round(hour_tokens[h] / max_hour * 100) if max_hour else 0,
            "stacks": stacks,
        })

    result = {
        "ok": True,
        "date": date_str,
        "total": total,
        "total_fmt": format_token_lx(total),
        "turns": sum(hour_turns),
        "input": 0,
        "output": 0,
        "cache": 0,
        "cache_hit": 0,
        "avg": 0,
        "avg_fmt": "0",
        "models": [],
        "hourly": hourly,
        "hourly_models": top_models + ["其他"],
        "peak_hour": max(hourly, key=lambda x: x["tokens"])["hour"] if any(h["tokens"] for h in hourly) else None,
    }
    # 当日合计 IO / 命中
    t_in = t_out = t_cr = t_cw = 0
    day_model_tot: Dict[str, Dict[str, int]] = defaultdict(new_mstat)
    for it in items:
        t_in += it["input"]
        t_out += it["output"] + it["reasoning"]
        t_cr += it["cache_read"]
        t_cw += it["cache_write"]
        bump_mstat(day_model_tot[it["model"]], it, it["total"])
    result["input"] = t_in
    result["output"] = t_out
    result["cache"] = t_cr + t_cw
    result["cache_hit"] = cache_hit_rate(t_cr, t_cw, t_in)
    turns_n = result["turns"]
    result["avg"] = round(total / turns_n) if turns_n else 0
    result["avg_fmt"] = format_token_lx(total / turns_n) if turns_n else "0"
    result["models"] = [
        pack_mstat(mid, st, total)
        for mid, st in sorted(day_model_tot.items(), key=lambda x: -x[1]["tokens"])[:8]
    ]
    cache_set(cache_key, result)
    return result


def aggregate_dates_ranks(dates: List[str], providers: Optional[set] = None, models: Optional[set] = None) -> Dict[str, Any]:
    """按选中日期聚合模型 / 项目 / 会话排行（热力图多选联动）。"""
    day_set = set(dates)
    if not day_set:
        return {"by_model": [], "by_provider": [], "by_project": [], "by_session": []}

    items = [
        it
        for it in load_full_items()
        if day_key(it["time"]) in day_set and item_match(it, providers, models)
    ]

    model_agg: Dict[str, Dict[str, int]] = defaultdict(new_mstat)
    model_last: Dict[str, int] = {}
    model_ttft: Dict[str, List[int]] = defaultdict(list)
    model_speeds: Dict[str, List[float]] = defaultdict(list)
    model_thrus: Dict[str, List[float]] = defaultdict(list)
    provider_agg: Dict[str, Dict[str, Any]] = defaultdict(
        lambda: {
            **new_mstat(),
            "last": 0,
            "durations": [],
            "ttfts": [],
            "speeds": [],
            "thrus": [],
            "model_stats": defaultdict(new_mstat),
            "sessions": set(),
        }
    )
    sess_agg: Dict[str, Dict[str, Any]] = {}
    proj_agg: Dict[str, Dict[str, Any]] = {}
    total = 0

    for it in items:
        t = it["total"]
        total += t
        mid = it["model"]
        bump_mstat(model_agg[mid], it, t)
        model_last[mid] = max(model_last.get(mid, 0), it["time"])

        pid = it.get("provider") or "unknown"
        pv = provider_agg[pid]
        bump_mstat(pv, it, t)
        pv["last"] = max(pv["last"], it["time"])
        if it.get("duration", 0) > 0:
            pv["durations"].append(it["duration"])
        bump_mstat(pv["model_stats"][mid], it, t)

        if it.get("ttft", 0) > 0:
            model_ttft[mid].append(it["ttft"])
            pv["ttfts"].append(it["ttft"])
        if it.get("speed", 0) > 0:
            model_speeds[mid].append(it["speed"])
            pv["speeds"].append(it["speed"])
        if it.get("thru", 0) > 0:
            model_thrus[mid].append(it["thru"])
            pv["thrus"].append(it["thru"])

        sid = it["session_id"]
        if sid:
            pv["sessions"].add(sid)
            s = sess_agg.setdefault(
                sid,
                {
                    "id": sid,
                    "title": it["title"],
                    "directory": it["directory"],
                    "project_name": it["project_name"],
                    **new_mstat(),
                    "last": 0,
                    "models": defaultdict(int),
                },
            )
            bump_mstat(s, it, t)
            s["last"] = max(s["last"], it["time"])
            s["models"][mid] += t
            if it["title"] and len(it["title"]) > len(s["title"] or ""):
                s["title"] = it["title"]

        pkey = it["project_name"] or "(未分配目录)"
        p = proj_agg.setdefault(
            pkey,
            {
                "name": pkey,
                "path": it["directory"] if pkey != "(未分配目录)" else "",
                **new_mstat(),
                "last": 0,
                "sessions": set(),
                "model_stats": defaultdict(new_mstat),
            },
        )
        bump_mstat(p, it, t)
        p["output"] += it.get("reasoning", 0)
        p["last"] = max(p["last"], it["time"])
        if sid:
            p["sessions"].add(sid)
        bump_mstat(p["model_stats"][mid], it, t)

    by_model = []
    for mid, st in sorted(model_agg.items(), key=lambda x: -x[1]["tokens"]):
        top_sess = []
        for sid, s in sess_agg.items():
            mt = s["models"].get(mid, 0)
            if mt > 0:
                top_sess.append(
                    {
                        "id": sid,
                        "title": (s["title"] or sid)[:60],
                        "tokens": mt,
                        "fmt": format_token_lx(mt),
                        "project_name": s["project_name"],
                        "share": round(mt / s["tokens"] * 100, 1) if s["tokens"] else 0,
                    }
                )
        top_sess.sort(key=lambda x: -x["tokens"])
        turns = st["turns"] or 0
        ttft_vals = sorted(model_ttft.get(mid) or [])
        speed_vals = sorted(model_speeds.get(mid) or [])
        thru_vals = sorted(model_thrus.get(mid) or [])
        by_model.append(
            {
                "model": mid,
                "tokens": st["tokens"],
                "fmt": format_token_lx(st["tokens"]),
                "share": round(st["tokens"] / total * 100, 1) if total else 0,
                "turns": turns,
                "avg": round(st["tokens"] / turns) if turns else 0,
                "avg_fmt": format_token_lx(st["tokens"] / turns) if turns else "0",
                "input": st["input"],
                "output": st["output"] + st["reasoning"],
                "reasoning": st["reasoning"],
                "cache": st["cache_read"] + st["cache_write"],
                "cache_read": st["cache_read"],
                "cache_write": st["cache_write"],
                "cache_hit": cache_hit_rate(st["cache_read"], st["cache_write"], st["input"]),
                "sessions": len(top_sess),
                "last": model_last.get(mid, 0),
                "last_label": datetime.fromtimestamp(model_last.get(mid, 0) / 1000).strftime("%m-%d %H:%M")
                if model_last.get(mid)
                else "",
                "ttft_p50_ms": percentile(ttft_vals, 50),
                "ttft_p50_fmt": format_duration_ms(percentile(ttft_vals, 50)),
                "speed_p50": percentile_f(speed_vals, 50),
                "speed_n": len(speed_vals),
                "thru_p50": percentile_f(thru_vals, 50),
                "top_sessions": top_sess[:8],
            }
        )

    by_session = []
    for sid, s in sorted(sess_agg.items(), key=lambda x: -x[1]["tokens"])[:50]:
        turns = s["turns"] or 0
        models = [
            {"model": mid, "tokens": mt, "share": round(mt / s["tokens"] * 100, 1) if s["tokens"] else 0}
            for mid, mt in sorted(s["models"].items(), key=lambda x: -x[1])
        ]
        by_session.append(
            {
                "id": sid,
                "title": (s["title"] or sid)[:80],
                "directory": s["directory"],
                "project_name": s["project_name"],
                "tokens": s["tokens"],
                "fmt": format_token_lx(s["tokens"]),
                "share": round(s["tokens"] / total * 100, 1) if total else 0,
                "turns": turns,
                "last": s["last"],
                "last_label": datetime.fromtimestamp(s["last"] / 1000).strftime("%m-%d %H:%M") if s["last"] else "",
                "input": s["input"],
                "output": s["output"] + s["reasoning"],
                "cache": s["cache_read"] + s["cache_write"],
                "avg": round(s["tokens"] / turns) if turns else 0,
                "avg_fmt": format_token_lx(s["tokens"] / turns) if turns else "0",
                "cache_hit": cache_hit_rate(s["cache_read"], s["cache_write"], s["input"]),
                "models": models[:4],
            }
        )
    max_sess = by_session[0]["tokens"] if by_session else 1
    for s in by_session:
        s["pct"] = round(s["tokens"] / max_sess * 100) if max_sess else 0

    by_project = []
    for pkey, p in sorted(proj_agg.items(), key=lambda x: -x[1]["tokens"])[:30]:
        turns = p["turns"] or 0
        models = [pack_mstat(mid, st, p["tokens"]) for mid, st in sorted(p["model_stats"].items(), key=lambda x: -x[1]["tokens"])]
        top_sess = []
        for sid, s in sess_agg.items():
            if s["project_name"] == p["name"] or (p["path"] and s["directory"] == p["path"]):
                top_sess.append(
                    {
                        "id": sid,
                        "title": (s["title"] or sid)[:60],
                        "tokens": s["tokens"],
                        "fmt": format_token_lx(s["tokens"]),
                        "turns": s["turns"],
                        "models": [
                            {"model": mid, "tokens": mt, "share": round(mt / s["tokens"] * 100, 1) if s["tokens"] else 0}
                            for mid, mt in sorted(s["models"].items(), key=lambda x: -x[1])[:3]
                        ],
                    }
                )
        top_sess.sort(key=lambda x: -x["tokens"])
        by_project.append(
            {
                "name": p["name"],
                "path": p["path"],
                "tokens": p["tokens"],
                "fmt": format_token_lx(p["tokens"]),
                "share": round(p["tokens"] / total * 100, 1) if total else 0,
                "turns": turns,
                "sessions": len(p["sessions"]),
                "input": p["input"],
                "output": p["output"],
                "cache": p["cache_read"] + p["cache_write"],
                "avg": round(p["tokens"] / turns) if turns else 0,
                "avg_fmt": format_token_lx(p["tokens"] / turns) if turns else "0",
                "cache_hit": cache_hit_rate(p["cache_read"], p["cache_write"], p["input"]),
                "last": p["last"],
                "last_label": datetime.fromtimestamp(p["last"] / 1000).strftime("%m-%d %H:%M") if p["last"] else "",
                "models": models,
                "top_sessions": top_sess[:8],
            }
        )
    max_proj = by_project[0]["tokens"] if by_project else 1
    for p in by_project:
        p["pct"] = round(p["tokens"] / max_proj * 100) if max_proj else 0

    by_provider = []
    for pid, pv in sorted(provider_agg.items(), key=lambda x: -x[1]["tokens"]):
        models = [
            pack_mstat(mid, st, pv["tokens"])
            for mid, st in sorted(pv["model_stats"].items(), key=lambda x: -x[1]["tokens"])
        ]
        top_sess = []
        for sid in pv["sessions"]:
            s = sess_agg.get(sid)
            if not s:
                continue
            top_sess.append(
                {
                    "id": sid,
                    "title": (s["title"] or sid)[:60],
                    "tokens": s["tokens"],
                    "fmt": format_token_lx(s["tokens"]),
                    "turns": s["turns"],
                    "project_name": s["project_name"],
                }
            )
        top_sess.sort(key=lambda x: -x["tokens"])
        durs = sorted(pv["durations"])
        avg_dur = int(round(sum(durs) / len(durs))) if durs else 0
        turns = pv["turns"] or 0
        ttft_vals = sorted(pv.get("ttfts") or [])
        speed_vals = sorted(pv.get("speeds") or [])
        thru_vals = sorted(pv.get("thrus") or [])
        by_provider.append(
            {
                "provider": pid,
                "tokens": pv["tokens"],
                "fmt": format_token_lx(pv["tokens"]),
                "share": round(pv["tokens"] / total * 100, 1) if total else 0,
                "turns": turns,
                "avg": round(pv["tokens"] / turns) if turns else 0,
                "avg_fmt": format_token_lx(pv["tokens"] / turns) if turns else "0",
                "input": pv["input"],
                "output": pv["output"] + pv["reasoning"],
                "reasoning": pv["reasoning"],
                "cache": pv["cache_read"] + pv["cache_write"],
                "cache_read": pv["cache_read"],
                "cache_write": pv["cache_write"],
                "cache_hit": cache_hit_rate(pv["cache_read"], pv["cache_write"], pv["input"]),
                "sessions": len(pv["sessions"]),
                "models_count": len(models),
                "last": pv["last"],
                "last_label": datetime.fromtimestamp(pv["last"] / 1000).strftime("%m-%d %H:%M") if pv["last"] else "",
                "avg_duration_ms": avg_dur,
                "avg_duration_fmt": format_duration_ms(avg_dur),
                "p50_duration_ms": percentile(durs, 50),
                "p50_duration_fmt": format_duration_ms(percentile(durs, 50)),
                "ttft_p50_ms": percentile(ttft_vals, 50),
                "ttft_p50_fmt": format_duration_ms(percentile(ttft_vals, 50)),
                "speed_p50": percentile_f(speed_vals, 50),
                "speed_n": len(speed_vals),
                "thru_p50": percentile_f(thru_vals, 50),
                "models": models,
                "top_sessions": top_sess[:8],
            }
        )

    return {"by_model": by_model, "by_provider": by_provider, "by_project": by_project, "by_session": by_session}


def get_days_hourly(dates: List[str], providers: Optional[set] = None, models: Optional[set] = None) -> Dict[str, Any]:
    """多天合并后的 24 小时分模型用量（Shift 多选日历）。"""
    dates = [d for d in dates if d]
    cache_key = f"days:{','.join(sorted(set(dates)))}{filter_sig(providers, models)}"
    hit = cache_get(cache_key)
    if hit is not None:
        return hit
    if not dates:
        return {"ok": False, "error": "no dates"}

    # 合并各日 hourly / models
    hour_tokens = [0] * 24
    hour_turns = [0] * 24
    hour_models: List[Dict[str, Dict[str, int]]] = [defaultdict(new_mstat) for _ in range(24)]
    day_model_tot: Dict[str, Dict[str, int]] = defaultdict(new_mstat)
    total = turns_n = t_in = t_out = t_cr = t_cw = 0
    day_ttft: List[int] = []
    day_ttft_text: List[int] = []
    day_speed: List[float] = []
    day_thru: List[float] = []

    want_days = set()
    for ds in dates[:32]:  # 防过多
        try:
            datetime.strptime(ds, "%Y-%m-%d")
        except ValueError:
            continue
        want_days.add(ds)

    # load_full_items 已合并「归档 ∪ 当前库」，被删会话仍计入
    for it in load_full_items():
        if day_key(it["time"]) not in want_days:
            continue
        if not item_match(it, providers, models):
            continue
        if it.get("ttft", 0) > 0:
            day_ttft.append(it["ttft"])
        if it.get("ttft_text", 0) > 0:
            day_ttft_text.append(it["ttft_text"])
        if it.get("speed", 0) > 0:
            day_speed.append(it["speed"])
        if it.get("thru", 0) > 0:
            day_thru.append(it["thru"])
        h = datetime.fromtimestamp(it["time"] / 1000).hour
        hour_tokens[h] += it["total"]
        hour_turns[h] += 1
        bump_mstat(hour_models[h][it["model"]], it, it["total"])
        bump_mstat(day_model_tot[it["model"]], it, it["total"])
        total += it["total"]
        turns_n += 1
        t_in += it["input"]
        t_out += it["output"] + it["reasoning"]
        t_cr += it["cache_read"]
        t_cw += it["cache_write"]

    model_tot: Dict[str, int] = defaultdict(int)
    for st_list in hour_models:
        for mid, st in st_list.items():
            model_tot[mid] += st.get("tokens", 0)
    top_models = [mid for mid, _ in sorted(model_tot.items(), key=lambda x: -x[1])[:5]]
    max_hour = max(hour_tokens) if hour_tokens else 0
    hourly = []
    for h in range(24):
        hm = hour_models[h]
        stacks = []
        for mid in top_models:
            st = hm.get(mid)
            if st:
                stacks.append(pack_mstat(mid, st, hour_tokens[h]))
        o_tok = o_in = o_out = o_cr = o_cw = o_turns = 0
        for mid, st in hm.items():
            if mid not in top_models:
                o_tok += st.get("tokens", 0)
                o_in += st.get("input", 0)
                o_out += st.get("output", 0) + st.get("reasoning", 0)
                o_cr += st.get("cache_read", 0)
                o_cw += st.get("cache_write", 0)
                o_turns += st.get("turns", 0)
        if o_tok or o_turns:
            stacks.append(pack_mstat("其他", {
                "tokens": o_tok, "turns": o_turns, "input": o_in, "output": o_out,
                "reasoning": 0, "cache_read": o_cr, "cache_write": o_cw,
            }, hour_tokens[h]))
        hourly.append({
            "hour": h,
            "tokens": hour_tokens[h],
            "turns": hour_turns[h],
            "fmt": format_token_lx(hour_tokens[h]),
            "pct": round(hour_tokens[h] / max_hour * 100) if max_hour else 0,
            "stacks": stacks,
        })

    result = {
        "ok": True,
        "dates": dates[:32],
        "day_count": len(dates[:32]),
        "total": total,
        "total_fmt": format_token_lx(total),
        "turns": turns_n,
        "input": t_in,
        "output": t_out,
        "cache": t_cr + t_cw,
        "cache_hit": cache_hit_rate(t_cr, t_cw, t_in),
        "avg": round(total / turns_n) if turns_n else 0,
        "avg_fmt": format_token_lx(total / turns_n) if turns_n else "0",
        "ttft_p50_ms": percentile(sorted(day_ttft), 50),
        "ttft_p50_fmt": format_duration_ms(percentile(sorted(day_ttft), 50)),
        "ttft_text_p50_ms": percentile(sorted(day_ttft_text), 50),
        "ttft_text_p50_fmt": format_duration_ms(percentile(sorted(day_ttft_text), 50)),
        "speed_p50": percentile_f(sorted(day_speed), 50),
        "speed_p50_fmt": format_speed(percentile_f(sorted(day_speed), 50)),
        "thru_p50": percentile_f(sorted(day_thru), 50),
        "models": [
            pack_mstat(mid, st, total)
            for mid, st in sorted(day_model_tot.items(), key=lambda x: -x[1]["tokens"])[:8]
        ],
        "hourly": hourly,
        "hourly_models": top_models + ["其他"],
        "peak_hour": max(hourly, key=lambda x: x["tokens"])["hour"] if any(h["tokens"] for h in hourly) else None,
    }
    result.update(aggregate_dates_ranks(sorted(set(dates[:32])), providers=providers, models=models))
    cache_set(cache_key, result)
    return result


def _csv_safe(v: Any) -> str:
    """CSV 公式注入防护：Excel 等会把 =+-@ 开头的单元格当公式执行。"""
    s = "" if v is None else str(v)
    return "'" + s if s[:1] in ("=", "+", "-", "@") else s


def export_csv(range_key: str, providers: Optional[set] = None, models: Optional[set] = None) -> str:
    items = collect_rows(range_key, providers=providers, models=models)
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(
        [
            "time",
            "session_id",
            "title",
            "project",
            "directory",
            "model",
            "provider",
            "input",
            "output",
            "reasoning",
            "cache_read",
            "cache_write",
            "total",
            "duration_ms",
            "finish",
        ]
    )
    for it in items:
        ts = datetime.fromtimestamp(it["time"] / 1000).isoformat(sep=" ", timespec="seconds")
        w.writerow(
            [
                ts,
                _csv_safe(it["session_id"]),
                _csv_safe(it["title"]),
                _csv_safe(it["project_name"]),
                _csv_safe(it["directory"]),
                _csv_safe(it["model"]),
                _csv_safe(it.get("provider") or ""),
                it["input"],
                it["output"],
                it["reasoning"],
                it["cache_read"],
                it["cache_write"],
                it["total"],
                it.get("duration", 0),
                _csv_safe(it.get("finish") or ""),
            ]
        )
    return buf.getvalue()


def get_user_quota() -> Dict[str, Any]:
    """通过小米 SSO cookie 查询官方周配额（可选能力）。"""
    import shutil
    import tempfile
    import urllib.error
    import urllib.request

    cookie_path = next((p for p in COOKIE_CANDIDATES if p.exists()), None)
    if not cookie_path:
        return {"ok": False, "reason": "no-cookie-db", "percent": None, "resetDate": None}

    pass_token = user_id = None
    # mkdtemp 而非 mktemp：临时名可预测会被抢注；且异常路径也要保证清掉敏感副本
    tmpdir = tempfile.mkdtemp(prefix="mimo-stats-")
    try:
        tmp = os.path.join(tmpdir, "cookies.db")
        shutil.copy2(str(cookie_path), tmp)
        conn = sqlite3.connect(tmp, timeout=3)
        try:
            c = conn.cursor()
            c.execute("SELECT name, value FROM cookies WHERE name IN ('passToken','userId','cUserId')")
            for name, val in c.fetchall():
                if name == "passToken":
                    pass_token = val
                elif name == "userId":
                    user_id = val
        except Exception:
            pass
        finally:
            conn.close()
    except Exception:
        return {"ok": False, "reason": "cookie-read-failed", "percent": None, "resetDate": None}
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)

    if not pass_token or not user_id:
        return {"ok": False, "reason": "no-sso", "percent": None, "resetDate": None}

    for url in (
        "https://api.xiaomimimo.com/user/usage",
        "https://api.xiaomimimo.com/v1/user/usage",
    ):
        try:
            req = urllib.request.Request(
                url,
                headers={
                    "Cookie": f"passToken={pass_token}; userId={user_id}",
                    "User-Agent": "MiMo Token Stats/1.0",
                    "Accept": "application/json",
                },
            )
            resp = urllib.request.urlopen(req, timeout=6)
            data = json.loads(resp.read().decode())
            if isinstance(data, dict) and data.get("code") == 0:
                d = data.get("data") or {}
                return {
                    "ok": True,
                    "percent": d.get("percent"),
                    "resetDate": d.get("resetDate"),
                    "period": "1 周",
                }
        except urllib.error.HTTPError as e:
            if e.code == 401:
                return {"ok": False, "reason": "auth-expired", "percent": None, "resetDate": None}
        except Exception:
            continue

    return {"ok": False, "reason": "failed", "percent": None, "resetDate": None}


def archive_counts() -> Tuple[Optional[int], Optional[int]]:
    """归档库累计口径：统计行数、会话数。

    归档只增不删，当前库删会话不会让这两个数缩水，用作看板底部的数据规模。
    """
    try:
        conn = _arch_db()
    except Exception:
        return None, None
    try:
        turns = conn.execute("SELECT COUNT(*) FROM turn").fetchone()[0]
        sessions = conn.execute("SELECT COUNT(*) FROM session_meta").fetchone()[0]
        return turns, sessions
    except Exception:
        return None, None
    finally:
        conn.close()


def health_status() -> Dict[str, Any]:
    global MIMO_DB_PATH
    if not MIMO_DB_PATH.is_file():
        MIMO_DB_PATH = resolve_db_path()
    exists = MIMO_DB_PATH.is_file()
    size = MIMO_DB_PATH.stat().st_size if exists else 0
    msg_count = None
    sess_count = None
    err = None
    if exists:
        try:
            conn = open_db()
            try:
                c = conn.cursor()
                c.execute("SELECT COUNT(*) FROM message")
                msg_count = c.fetchone()[0]
                c.execute("SELECT COUNT(*) FROM session")
                sess_count = c.fetchone()[0]
            finally:
                conn.close()
        except Exception as e:
            err = str(e)
    arch_turns, arch_sessions = archive_counts()
    return {
        "ok": exists and err is None,
        "db_path": str(MIMO_DB_PATH),
        "db_exists": exists,
        "db_searched": [str(p) for p in db_search_candidates()],
        "db_size": size,
        "db_size_fmt": format_token_lx(size) if size else "0",
        "messages": msg_count,
        "sessions": sess_count,
        "arch_turns": arch_turns,
        "arch_sessions": arch_sessions,
        "error": err,
        "time": int(time.time() * 1000),
    }


# ── auth ─────────────────────────────────────────────────────────────────────

def _password_ok(candidate: str) -> bool:
    return hmac.compare_digest(str(candidate or "").encode("utf-8"), AUTH_PASSWORD.encode("utf-8"))


def _login_locked(ip: str) -> bool:
    """窗口内失败次数过多则临时锁定该 IP，防暴力破解。"""
    now = time.time()
    with _LOGIN_FAILS_LOCK:
        stamps = [t for t in _LOGIN_FAILS.get(ip, []) if now - t < LOGIN_LOCKOUT_SEC]
        _LOGIN_FAILS[ip] = stamps
        return len(stamps) >= LOGIN_MAX_FAILS


def _login_failed(ip: str) -> None:
    with _LOGIN_FAILS_LOCK:
        _LOGIN_FAILS.setdefault(ip, []).append(time.time())


def _login_ok(ip: str) -> None:
    with _LOGIN_FAILS_LOCK:
        _LOGIN_FAILS.pop(ip, None)


def issue_token() -> str:
    tok = secrets.token_urlsafe(32)
    with _AUTH_LOCK:
        _AUTH_TOKENS.add(tok)
    return tok


def revoke_token(tok: str) -> None:
    with _AUTH_LOCK:
        _AUTH_TOKENS.discard(tok)


def cookie_token(header: str) -> Optional[str]:
    if not header:
        return None
    for part in header.split(";"):
        k, _, v = part.strip().partition("=")
        if k == AUTH_COOKIE and v:
            return v
    return None


LOGIN_PAGE = """<!DOCTYPE html>
<html lang="zh-CN">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover" />
  <meta name="theme-color" content="#f3f5f8" />
  <title>登录 · MiMo Token Statistics</title>
  <script>
    (function () {
      var t = localStorage.getItem("mimo-ts-theme");
      if (!t) t = matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light";
      document.documentElement.setAttribute("data-theme", t);
      document.querySelector('meta[name="theme-color"]')?.setAttribute("content", t === "light" ? "#f3f5f8" : "#0b1017");
    })();
  </script>
  <style>
    :root {
      color-scheme: light dark;
      --bg: #f3f5f8; --panel: #fff; --ink: #152033; --muted: #667085;
      --line: #e6ebf2; --accent: #ff6a00; --danger: #c0392b;
    }
    [data-theme="dark"] {
      --bg: #0b1017; --panel: #121a24; --ink: #e8eef7; --muted: #8b97a8;
      --line: #1e2a3a; --accent: #ff8a3d; --danger: #ff7b72;
    }
    * { box-sizing: border-box; }
    body {
      margin: 0; min-height: 100vh; display: grid; place-items: center;
      font: 15px/1.5 -apple-system, BlinkMacSystemFont, "Segoe UI", "PingFang SC",
        "Microsoft YaHei", sans-serif; background: var(--bg); color: var(--ink); padding: 24px;
    }
    .card {
      width: min(380px, 100%); background: var(--panel); border: 1px solid var(--line);
      border-radius: 16px; padding: 28px 24px; box-shadow: 0 10px 40px rgba(15, 23, 42, 0.06);
    }
    .brand { display: flex; align-items: center; gap: 10px; margin-bottom: 18px; }
    .mark {
      width: 36px; height: 36px; border-radius: 10px; background: var(--accent);
      display: grid; place-items: center; color: #fff; font-weight: 700;
    }
    h1 { font-size: 18px; margin: 0; font-weight: 650; }
    .sub { color: var(--muted); font-size: 13px; margin: 2px 0 0; }
    label { display: block; font-size: 13px; color: var(--muted); margin: 16px 0 6px; }
    input[type="password"] {
      width: 100%; height: 42px; border-radius: 10px; border: 1px solid var(--line);
      background: transparent; color: var(--ink); padding: 0 12px; outline: none; font-size: 15px;
    }
    input[type="password"]:focus { border-color: var(--accent); box-shadow: 0 0 0 3px rgba(255,106,0,0.15); }
    button {
      width: 100%; margin-top: 18px; height: 42px; border: 0; border-radius: 10px;
      background: var(--accent); color: #fff; font-size: 15px; font-weight: 600; cursor: pointer;
    }
    button:disabled { opacity: 0.6; cursor: not-allowed; }
    .err { color: var(--danger); font-size: 13px; min-height: 1.2em; margin-top: 10px; }
    .hint { margin-top: 16px; color: var(--muted); font-size: 12px; line-height: 1.5; }
  </style>
</head>
<body>
  <form class="card" id="f" autocomplete="current-password">
    <div class="brand">
      <div class="mark">M</div>
      <div>
        <h1>MiMo Token Statistics</h1>
        <p class="sub">请输入访问密码</p>
      </div>
    </div>
    <label for="p">密码</label>
    <input id="p" name="password" type="password" required autofocus />
    <div class="err" id="e" role="alert"></div>
    <button type="submit" id="b">进入看板</button>
    <div class="hint">访问密码由 <code>--password</code> 参数或环境变量 <code>MIMO_STATS_PASSWORD</code> 设置。</div>
  </form>
  <script>
    document.getElementById("f").addEventListener("submit", async (e) => {
      e.preventDefault();
      const btn = document.getElementById("b");
      const err = document.getElementById("e");
      btn.disabled = true; err.textContent = "";
      try {
        const res = await fetch("/api/login", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ password: document.getElementById("p").value }),
        });
        const data = await res.json().catch(() => ({}));
        if (res.ok && data.ok) {
          location.replace("/");
          return;
        }
        err.textContent = data.error || "密码错误";
      } catch (_) {
        err.textContent = "登录失败，请重试";
      } finally {
        btn.disabled = false;
      }
    });
  </script>
</body>
</html>
"""


# ── HTTP ─────────────────────────────────────────────────────────────────────

class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "MiMoTokenStats/1.0.1"

    def log_message(self, fmt: str, *args: Any) -> None:
        sys.stderr.write("[%s] %s\n" % (self.log_date_time_string(), fmt % args))

    def _cookie_header(self, token: str, max_age: int = 60 * 60 * 24 * 30) -> str:
        parts = [
            f"{AUTH_COOKIE}={token}",
            "Path=/",
            "HttpOnly",
            "SameSite=Lax",
            f"Max-Age={max_age}",
        ]
        # 公网/HTTPS 场景下更安全；本地 http 会被忽略
        if self.headers.get("X-Forwarded-Proto", "").lower() == "https":
            parts.append("Secure")
        return "; ".join(parts)

    def _require_auth(self) -> bool:
        if not AUTH_ENABLED:
            return True
        tok = cookie_token(self.headers.get("Cookie", ""))
        if tok:
            with _AUTH_LOCK:
                if tok in _AUTH_TOKENS:
                    return True
        return False

    def _redirect_login(self) -> None:
        if self.path.startswith("/api/"):
            self._json({"ok": False, "error": "unauthorized", "login": "/login"}, 401)
            return
        self.send_response(302)
        self.send_header("Location", "/login")
        self.send_header("Content-Length", "0")
        self.end_headers()

    MAX_BODY = 64 * 1024

    def _read_body(self) -> bytes:
        """读取请求体。长度上界收紧，非法/超限一律按空处理，避免超大读。"""
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except (TypeError, ValueError):
            return b""
        if length <= 0 or length > self.MAX_BODY:
            return b""
        return self.rfile.read(length)

    @staticmethod
    def _body_dict(raw: bytes) -> Dict[str, Any]:
        """请求体解析：优先 JSON，回退 form-urlencoded。同一份字节只解析一次。"""
        if not raw:
            return {}
        try:
            data = json.loads(raw.decode("utf-8"))
            if isinstance(data, dict):
                return data
        except Exception:
            pass
        try:
            return dict(urllib.parse.parse_qsl(raw.decode("utf-8", "replace")))
        except Exception:
            return {}

    def _read_body_json(self) -> Dict[str, Any]:
        return self._body_dict(self._read_body())

    def do_POST(self) -> None:  # noqa: N802
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        try:
            if path == "/api/login":
                if not AUTH_ENABLED:
                    self._json({"ok": True, "enabled": False})
                    return
                ip = (self.client_address[0] if self.client_address else "") or ""
                if _login_locked(ip):
                    self._json({"ok": False, "error": "尝试次数过多，请稍后再试"}, 429)
                    return
                # JSON 与 form-urlencoded 都由 _body_dict 解析，只读一次请求体
                pwd = self._read_body_json().get("password")
                if not _password_ok(str(pwd or "")):
                    _login_failed(ip)
                    self._json({"ok": False, "error": "密码错误"}, 401)
                    return
                _login_ok(ip)
                tok = issue_token()
                body_b = json.dumps({"ok": True}).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(body_b)))
                self.send_header("Set-Cookie", self._cookie_header(tok))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(body_b)
                return

            if path == "/api/logout":
                tok = cookie_token(self.headers.get("Cookie", ""))
                if tok:
                    revoke_token(tok)
                body_b = json.dumps({"ok": True}).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(body_b)))
                self.send_header("Set-Cookie", f"{AUTH_COOKIE}=; Path=/; HttpOnly; SameSite=Lax; Max-Age=0")
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(body_b)
                return

            if path == "/api/password":
                if not AUTH_ENABLED:
                    self._json({"ok": False, "error": "鉴权已关闭，无需修改密码"}, 400)
                    return
                if not self._require_auth():
                    self._json({"ok": False, "error": "unauthorized", "login": "/login"}, 401)
                    return
                body = self._read_body_json()
                current = str(body.get("current") or "")
                nxt = str(body.get("next") or "")
                if not _password_ok(current):
                    self._json({"ok": False, "error": "当前密码错误"}, 401)
                    return
                if len(nxt) < 4:
                    self._json({"ok": False, "error": "新密码至少 4 位"}, 400)
                    return
                if nxt == current:
                    self._json({"ok": False, "error": "新密码不能与当前密码相同"}, 400)
                    return

                global AUTH_PASSWORD
                AUTH_PASSWORD = nxt
                # 换发新会话，旧 token 全部失效
                with _AUTH_LOCK:
                    _AUTH_TOKENS.clear()
                tok = issue_token()
                body_b = json.dumps({"ok": True}).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(body_b)))
                self.send_header("Set-Cookie", self._cookie_header(tok))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(body_b)
                return

            if path == "/api/settings":
                if not self._require_auth():
                    self._json({"ok": False, "error": "unauthorized", "login": "/login"}, 401)
                    return
                body = self._read_body_json()
                patch: Dict[str, Any] = {}
                if isinstance(body.get("costPrices"), dict):
                    patch["costPrices"] = body["costPrices"]
                if not patch:
                    self._json({"ok": False, "error": "empty settings"}, 400)
                    return
                saved = save_settings(patch)
                self._json({"ok": True, "settings": saved})
                return

            self._json({"ok": False, "error": "not found", "path": path}, 404)
        except BrokenPipeError:
            pass
        except ConnectionResetError:
            pass

    def _json(self, obj: Any, status: int = 200) -> None:
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        # 不下发 Access-Control-Allow-Origin：同源前端不需要；放开会让任意网页读走数据
        self.end_headers()
        self.wfile.write(body)

    def _text(self, text: str, content_type: str = "text/plain; charset=utf-8", status: int = 200) -> None:
        body = text.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _file(self, path: Path) -> None:
        if not path.is_file():
            self._json({"ok": False, "error": "not found"}, 404)
            return
        data = path.read_bytes()
        ext = path.suffix.lower()
        ctype = MIME.get(ext, "application/octet-stream")
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        self.wfile.write(data)

    def do_OPTIONS(self) -> None:  # noqa: N802
        # 不下发 Access-Control-Allow-Origin：本工具是同源前端，
        # 放开通配符会让任意网页读走未鉴权实例的用量数据
        self.send_response(204)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_GET(self) -> None:  # noqa: N802
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        qs = dict(urllib.parse.parse_qsl(parsed.query))

        try:
            if path == "/login":
                if not AUTH_ENABLED:
                    self.send_response(302)
                    self.send_header("Location", "/")
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                self._text(LOGIN_PAGE, "text/html; charset=utf-8")
                return

            if path == "/api/auth":
                self._json({"ok": True, "enabled": AUTH_ENABLED, "authed": self._require_auth()})
                return

            if not self._require_auth():
                self._redirect_login()
                return

            if path.startswith("/assets/") or path.startswith("/css/") or path.startswith("/js/"):
                rel = path.lstrip("/")
                # 只放行三个静态子目录，且解析后必须仍落在对应子目录内：
                # 仅约束到项目根会被 /js/../server.py 之类回跳绕过（可读到 .git、归档库）
                top = rel.split("/", 1)[0].lower()
                base = (FRONTEND_ROOT / top).resolve()
                target = (FRONTEND_ROOT / rel).resolve()
                if not str(target).startswith(str(base) + os.sep):
                    self._json({"ok": False, "error": "forbidden"}, 403)
                    return
                self._file(target)
                return

            if path in ("/", "/index.html"):
                self._file(FRONTEND_ROOT / "index.html")
                return

            if path == "/api/health" or path == "/api/status":
                self._json(health_status())
                return

            if path == "/api/overview" or path == "/api/usage":
                rk = qs.get("range", "7")
                prov, mods = parse_filter(qs)
                try:
                    self._json(aggregate(rk, prov, mods))
                except FileNotFoundError as e:
                    self._json({"ok": False, "error": str(e)}, 503)
                except Exception as e:
                    self._json({"ok": False, "error": str(e)}, 500)
                return

            if path == "/api/session":
                sid = qs.get("id", "")
                if not sid:
                    self._json({"ok": False, "error": "missing id"}, 400)
                    return
                prov, mods = parse_filter(qs)
                try:
                    self._json(session_detail(sid, prov, mods))
                except Exception as e:
                    self._json({"ok": False, "error": str(e)}, 500)
                return

            if path == "/api/day-hourly":
                date_s = qs.get("date", "")
                if not date_s:
                    self._json({"ok": False, "error": "missing date"}, 400)
                    return
                prov, mods = parse_filter(qs)
                try:
                    self._json(get_day_hourly(date_s, prov, mods))
                except Exception as e:
                    self._json({"ok": False, "error": str(e)}, 500)
                return

            if path == "/api/days-hourly":
                dates = qs.get("dates", "")
                date_list = [x.strip() for x in dates.split(",") if x.strip()]
                if not date_list:
                    self._json({"ok": False, "error": "missing dates"}, 400)
                    return
                prov, mods = parse_filter(qs)
                try:
                    self._json(get_days_hourly(date_list, prov, mods))
                except Exception as e:
                    self._json({"ok": False, "error": str(e)}, 500)
                return

            if path == "/api/quota":
                self._json(get_user_quota())
                return

            if path == "/api/settings":
                self._json({"ok": True, "settings": load_settings()})
                return

            if path == "/api/export.csv":
                rk = qs.get("range", "7")
                prov, mods = parse_filter(qs)
                try:
                    csv_text = export_csv(rk, prov, mods)
                except Exception as e:
                    self._json({"ok": False, "error": str(e)}, 500)
                    return
                # 文件名只保留安全字符：range 是用户输入，直接进响应头会造成 CRLF 注入
                safe_rk = "".join(ch for ch in (rk or "") if (ch.isascii() and ch.isalnum()) or ch in "-_")[:24] or "all"
                fname = f"mimo-token-{safe_rk}-{datetime.now().strftime('%Y%m%d-%H%M')}.csv"
                body = csv_text.encode("utf-8-sig")
                self.send_response(200)
                self.send_header("Content-Type", "text/csv; charset=utf-8")
                self.send_header("Content-Disposition", f'attachment; filename="{fname}"')
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return

            if path == "/api/refresh":
                cache_clear()
                global _FULL_ITEMS, _FULL_META, _FULL_ITEMS_AT
                _FULL_ITEMS = None
                _FULL_META = None
                _FULL_ITEMS_AT = 0.0
                self._json({"ok": True, "cleared": True})
                return

            self._json({"ok": False, "error": "not found", "path": path}, 404)
        except BrokenPipeError:
            pass
        except ConnectionResetError:
            pass


def main() -> None:
    parser = argparse.ArgumentParser(description="Xiaomi MiMo Token Statistics")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument("--host", type=str, default="127.0.0.1")
    parser.add_argument("--db", type=str, default=None, help="自定义 mimocode.db 路径")
    parser.add_argument(
        "--password",
        type=str,
        default=os.environ.get("MIMO_STATS_PASSWORD"),
        help="访问密码（指定后启用登录；不指定则本机直连，无登录。可用环境变量 MIMO_STATS_PASSWORD）",
    )
    parser.add_argument("--no-auth", action="store_true", help="强制关闭登录（与 --password 同时给出时以此为准）")
    args = parser.parse_args()

    global MIMO_DB_PATH, AUTH_ENABLED, AUTH_PASSWORD
    if args.db:
        MIMO_DB_PATH = Path(args.db).expanduser().resolve()

    AUTH_ENABLED = bool(args.password) and not args.no_auth
    AUTH_PASSWORD = str(args.password or "")

    print("=" * 56)
    print("  Xiaomi MiMo Token Statistics")
    print("=" * 56)
    print(f"  数据库 : {MIMO_DB_PATH}")
    if MIMO_DB_PATH.is_file():
        print("  状态   : 已找到")
    else:
        print("  状态   : 未找到（请确认 MiMo Desktop 已使用过，或用 --db 指定路径）")
        print("  已搜索 :")
        for cand in db_search_candidates():
            print(f"    - {cand}")
    print(f"  前端   : {FRONTEND_ROOT / 'index.html'}")
    print(f"  归档   : {ARCHIVE_FILE}（统计口径永久留存，不含会话内容）")
    init_archive()
    print(f"  地址   : http://{args.host}:{args.port}/")
    if AUTH_ENABLED:
        print(f"  登录   : 已启用（{os.environ.get('MIMO_STATS_PASSWORD') and '环境变量' or '--password'}）")
    else:
        print("  登录   : 已关闭（本机直连；如需登录加 --password 你的密码）")
        if args.host in ("0.0.0.0", "::"):
            print("  警告   : 未启用登录且监听所有网卡，同网段任何人都能查看你的用量")
    if args.host in ("0.0.0.0", "::"):
        try:
            import socket

            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            s.connect(("8.8.8.8", 80))
            ip = s.getsockname()[0]
            s.close()
            print(f"  局域网 : http://{ip}:{args.port}/")
        except Exception:
            pass
    print("  按 Ctrl+C 停止")
    print("=" * 56)

    threading.Thread(target=_evict_idle_caches, name="idle-evict", daemon=True).start()

    httpd = ThreadingHTTPServer((args.host, args.port), Handler)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\n已停止")
    finally:
        httpd.server_close()


if __name__ == "__main__":
    main()

import asyncio
import logging
import time
import io
import os
import json
import re
import html
import hmac
import hashlib
import base64
import uuid
import mimetypes
from urllib.parse import parse_qsl
import qrcode
import aiohttp
from aiohttp import web
from datetime import datetime
from typing import Any, Dict, Optional, List, Tuple
from functools import wraps

from aiogram import Bot, Dispatcher, F
from aiogram.filters import CommandStart, Command
from aiogram.types import (
    Message, CallbackQuery, ReplyKeyboardMarkup, KeyboardButton,
    ReplyKeyboardRemove, InlineKeyboardMarkup, InlineKeyboardButton,
    BufferedInputFile, LinkPreviewOptions, BotCommand,
    WebAppInfo, MenuButtonWebApp, MenuButtonDefault,
)
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.exceptions import (
    TelegramRetryAfter,
    TelegramForbiddenError,
    TelegramBadRequest,
)

# ====================================================================================================
# [ CONFIGURATION ]
# ====================================================================================================

BOT_TOKEN = os.getenv("BOT_TOKEN", "9009863798:AAHMatogjSdXBKDnwVmy3e5fHbw8-NaRhVk")
OWNER_ID  = int(os.getenv("OWNER_ID", "8600198449"))

KHQR_API_KEY    = os.getenv("KHQR_API_KEY", "sk_bd1d9747fdafe26b68884fba29810da9c0c5b8130358022d")
KHQR_CREATE_URL = "https://khqrpay.site/api/v1/aba/create"
KHQR_CHECK_URL  = "https://khqrpay.site/api/v1/payment"

DB_JSON_PATH       = os.getenv("DB_JSON_PATH", "reach.json")
PORT               = int(os.getenv("PORT", "8080"))
BASE_DIR           = os.path.dirname(os.path.abspath(__file__))
WEB_APP_HTML       = os.path.join(BASE_DIR, "index.html")
UPLOADS_DIR        = os.path.join(BASE_DIR, "uploads")
ADMIN_WEB_PASSWORD = os.getenv("ADMIN_WEB_PASSWORD", "PanelSinaStore")
os.makedirs(UPLOADS_DIR, exist_ok=True)

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - [%(levelname)s] - %(message)s'
)
logger = logging.getLogger("BSLOUN")

bot = Bot(token=BOT_TOKEN, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
dp = Dispatcher()

background_tasks = set()

def run_bg_task(coro):
    task = asyncio.create_task(coro)
    background_tasks.add(task)
    task.add_done_callback(background_tasks.discard)
    return task


# ====================================================================================================
# [ ⚡ SMOOTH CALLBACK HELPERS ]
# ====================================================================================================

async def quick_answer(call: CallbackQuery, text: Optional[str] = None, show_alert: bool = False):
    """Answer callback ភ្លាមៗ — ធ្វើឱ្យ button ចុចរលូន គ្មាន spinner យឺត"""
    try:
        await bot.answer_callback_query(
            callback_query_id=call.id,
            text=text,
            show_alert=show_alert,
        )
    except TelegramBadRequest:
        pass
    except Exception:
        pass


def auto_answer(text: Optional[str] = None, alert: bool = False):
    """Decorator: answer callback ភ្លាមៗមុន handler"""
    def decorator(handler):
        @wraps(handler)
        async def wrapper(call: CallbackQuery, *args, **kwargs):
            await quick_answer(call, text, alert)
            return await handler(call, *args, **kwargs)
        return wrapper
    return decorator


async def safe_edit_or_send(
    call: CallbackQuery,
    text: str,
    reply_markup: Optional[InlineKeyboardMarkup] = None,
    disable_preview: bool = True
):
    """Edit message បើអាច — បើមិនបាន delete+send (smooth)"""
    try:
        await call.message.edit_text(
            text,
            reply_markup=reply_markup,
            link_preview_options=LinkPreviewOptions(is_disabled=disable_preview)
        )
        return
    except TelegramBadRequest as e:
        err = str(e).lower()
        if "message is not modified" in err:
            return
        if "message to edit not found" in err or "message can't be edited" in err:
            pass
    except Exception:
        pass

    try:
        await call.message.delete()
    except Exception:
        pass
    try:
        await bot.send_message(
            call.message.chat.id,
            text,
            reply_markup=reply_markup,
            link_preview_options=LinkPreviewOptions(is_disabled=disable_preview)
        )
    except Exception as e:
        logger.error(f"safe_edit_or_send failed: {e}")


fast_answer = quick_answer

cancelled_payments = set()
_processed_payments: Dict[str, float] = {}

# 📌 តាមដាន QR Message សកម្មតាម User (uid -> (chat_id, msg_id, payment_id))
_active_user_qrs: Dict[int, Tuple[int, int, str]] = {}

# ✅ Premium Icon IDs
ICON_CREATE_PRODUCT = "5904258298764334001"
ICON_DELETE_PRODUCT = "6039404727542747508"
ICON_ADD_PIC_VIDEO  = "6039451237743595514"
ICON_DEL_PIC_VIDEO  = "6039779802741739617"
ICON_ADD_PLAN       = "5944753741512052670"
ICON_DEL_PLAN       = "6028205772117118673"
ICON_ADD_FILE_LINK  = "6039522349517115015"
ICON_DEL_FILE_LINK  = "5983580310292402968"
ICON_BACK           = "5447506720316225765"  # ✅ Back Button Icon
ICON_BUY_NOW        = "5312361253610475399"
ICON_ADMIN_PANEL    = "5445372439397691719"
ICON_HELLO          = "6179440452601647526"
ICON_STORE          = "6039451237743595514"

# 👑 Admin Icons
ICON_ADD_ADMIN      = "5985596818912712352"
ICON_DEL_ADMIN      = "5985346521103604145"
ICON_VIEW_ADMINS    = "5985346521103604145"

# 🛠️ Maintenance Icons
ICON_MAINT_TITLE    = "6021401276904905698"
ICON_MAINT_STATUS   = "6195074326832619538"
ICON_MAINT_OPEN     = "5215685881989442149"
ICON_MAINT_CLOSE    = "5215313353706057331"

# 📦 Stock Plan Icons
ICON_STOCK_PLAN     = "6024106569430472546"
ICON_STK_PRODUCT    = "6017174676898321263"
ICON_STK_PLAN       = "5447187153274567373"
ICON_STK_PRICE      = "6030352469786105758"
ICON_STK_RESELLER   = "5886763041541853781"
ICON_STK_STOCK      = "5931472654660800739"

# 👥 Reseller List Icons
ICON_RES_TITLE       = "6021690418398239007"
ICON_RES_ID          = "5884366771913233289"
ICON_RES_USER        = "6008118472066732010"
ICON_RES_ORDERS      = "6024106569430472546"
ICON_RES_PRICE       = "6030352469786105758"
ICON_RES_TOTAL_MONEY = "5444960062407732826"
ICON_REFRESH         = "5447282724886839705"

# 🎉 Delivery & Status Emojis
ICON_CREATING_KHQR    = "5386367538735104399"
ICON_BUY_SUCCESS      = "5312361253610475399"
ICON_KEY_LIST         = "6284816251143331422"
ICON_THANK_YOU        = "5285070644864628879"
ICON_INSTALL_LINK     = "5274099962655816924"
ICON_INSTALL_BTN      = "6147890838320979470"
ICON_PAY_CANCELLED    = "5445092669522996408"
ICON_STOCK_OUT        = "5445005936953424165"
ICON_QR_EXPIRED       = "5445350406215465190"

# 📢 Order Group Notification Emojis
ICON_GP_ORDER_NEW   = "5444860552310457690"
ICON_GP_PRODUCT     = "5447319442562251569"
ICON_GP_TOTAL_KEY   = "5447579253723918909"
ICON_GP_USERNAME    = "5447311106030726740"
ICON_GP_TIME_BUY    = "5445358884480916784"

# 🛒 Confirm Order / Quantity Emojis
ICON_CONFIRM_TITLE      = "5444860552310457690"
ICON_CONFIRM_PRODUCT    = "5447319442562251569"
ICON_CONFIRM_PLAN       = "5445033158456145975"
ICON_CONFIRM_UNITPRICE  = "5447579253723918909"
ICON_CONFIRM_STOCK      = "5445137435967126342"
ICON_CONFIRM_QTY        = "5447387942995655277"
ICON_CONFIRM_TOTAL      = "5447298551841322535"

# ⚙️ Setup Group Icons
ICON_SETUP_GROUP    = "5445059250382469069"
ICON_ADD_GROUP      = "5445372439397691719"
ICON_DEL_GROUP      = "5445092669522996408"
ICON_VIEW_GROUP     = "5444869180899752137"

# ====================================================================================================
# [ HTTP SESSION ]
# ====================================================================================================

KHQR_TIMEOUT = aiohttp.ClientTimeout(total=40, connect=15, sock_read=25)
_http_session: Optional[aiohttp.ClientSession] = None


def get_http() -> aiohttp.ClientSession:
    global _http_session
    if _http_session is None or _http_session.closed:
        connector = aiohttp.TCPConnector(
            limit=100,
            limit_per_host=20,
            ttl_dns_cache=300,
            keepalive_timeout=30,
            enable_cleanup_closed=True,
        )
        _http_session = aiohttp.ClientSession(
            timeout=KHQR_TIMEOUT, connector=connector
        )
    return _http_session


async def close_http():
    global _http_session
    if _http_session and not _http_session.closed:
        await _http_session.close()
        _http_session = None

# ====================================================================================================
# [ JSON DATABASE ]
# ====================================================================================================

DEFAULT_DB = {
    "users": {},
    "categories": [],
    "items": [],
    "stock": [],
    "orders": [],
    "settings": {
        "contact_admin": "@TheGhoul01",
        "bot_name": "REACH MOD VIP",
        "maintenance": "0",
        "order_group_id": "",
        "order_groups": [],
        "admin_lang": "en",
        "mini_app_url": "",
        "profile_img": "",
        "banner_img": "",
        "default_product_media": None
    },
    "counters": {"categories": 0, "items": 0, "stock": 0, "orders": 0}
}

_db_cache: Optional[dict] = None
_item_index: Dict[int, dict] = {}
_cat_index:  Dict[int, dict] = {}
_stock_by_item: Dict[int, List[dict]] = {}


def _write_db_file(data: dict):
    tmp = DB_JSON_PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
    os.replace(tmp, DB_JSON_PATH)


def _rebuild_indexes(data: dict):
    _item_index.clear()
    _cat_index.clear()
    _stock_by_item.clear()
    for c in data.get("categories", []):
        _cat_index[c["id"]] = c
    for i in data.get("items", []):
        _item_index[i["id"]] = i
        _stock_by_item[i["id"]] = []
    for s in data.get("stock", []):
        if s["item_id"] in _stock_by_item:
            _stock_by_item[s["item_id"]].append(s)


def _load_db() -> dict:
    global _db_cache
    if _db_cache is not None:
        return _db_cache

    if not os.path.exists(DB_JSON_PATH):
        logger.info(f"📁 Creating new JSON DB: {DB_JSON_PATH}")
        data = json.loads(json.dumps(DEFAULT_DB))
        _write_db_file(data)
    else:
        try:
            with open(DB_JSON_PATH, "r", encoding="utf-8") as f:
                data = json.load(f)
        except Exception as e:
            logger.error(f"❌ JSON DB corrupted: {e} — recreating")
            data = json.loads(json.dumps(DEFAULT_DB))
            _write_db_file(data)

    for k, v in DEFAULT_DB.items():
        if k not in data:
            data[k] = json.loads(json.dumps(v))

    for item in data.get("items", []):
        if "reseller_price" not in item:
            item["reseller_price"] = float(item.get("price", 0.0))

    _db_cache = data
    _rebuild_indexes(data)
    return _db_cache


def _save_db(data: dict):
    global _db_cache
    _db_cache = data
    _rebuild_indexes(data)
    try:
        _write_db_file(data)
    except Exception as e:
        logger.error(f"❌ DB save failed: {e}")


def _next_id(data: dict, table: str) -> int:
    data["counters"][table] = data["counters"].get(table, 0) + 1
    return data["counters"][table]


def init_db():
    data = _load_db()
    owner_key = str(OWNER_ID)
    if owner_key not in data["users"]:
        data["users"][owner_key] = {
            "is_admin": 1, "is_reseller": 0,
            "first_name": "Owner", "username": "",
            "total_orders": 0, "total_spent": 0.0
        }
    else:
        data["users"][owner_key]["is_admin"] = 1
    _save_db(data)
    logger.info(f"✅ JSON DB ready: {DB_JSON_PATH} (items={len(data['items'])}, stock={len(data['stock'])})")


def db_get_user(uid: int) -> dict:
    return _load_db()["users"].get(str(uid), {})


def db_upsert_user(uid: int, **fields):
    data = _load_db()
    key = str(uid)
    if key not in data["users"]:
        data["users"][key] = {
            "is_admin": 0, "is_reseller": 0,
            "first_name": "", "username": "",
            "total_orders": 0, "total_spent": 0.0
        }
    data["users"][key].update(fields)
    _save_db(data)


def db_all_users():
    return list(_load_db()["users"].keys())


def db_get_balance(uid: int) -> float:
    u = db_get_user(uid)
    try:
        return round(float(u.get("balance", 0.0)), 2)
    except (TypeError, ValueError):
        return 0.0


def db_add_balance(uid: int, amount: float) -> float:
    data = _load_db()
    key = str(uid)
    if key not in data["users"]:
        data["users"][key] = {
            "is_admin": 0, "is_reseller": 0,
            "first_name": "", "username": "",
            "total_orders": 0, "total_spent": 0.0,
            "balance": 0.0
        }
    cur = float(data["users"][key].get("balance", 0.0))
    new_bal = round(max(0.0, cur + float(amount)), 2)
    data["users"][key]["balance"] = new_bal
    _save_db(data)
    return new_bal


def db_deduct_balance(uid: int, amount: float) -> Tuple[bool, float]:
    data = _load_db()
    key = str(uid)
    if key not in data["users"]:
        return False, 0.0
    cur = float(data["users"][key].get("balance", 0.0))
    amt = round(float(amount), 2)
    if cur + 1e-9 < amt:
        return False, round(cur, 2)
    new_bal = round(max(0.0, cur - amt), 2)
    data["users"][key]["balance"] = new_bal
    _save_db(data)
    return True, new_bal


def get_mini_app_url() -> str:
    url = (
        get_setting("mini_app_url", "")
        or os.getenv("MINI_APP_URL", "")
        or os.getenv("RENDER_EXTERNAL_URL", "")
        or ""
    ).strip().rstrip("/")
    if url.startswith("https://"):
        return url
    return ""


def get_effective_khqr_key() -> str:
    custom = (get_setting("khqr_api_key", "") or "").strip()
    return custom if custom else KHQR_API_KEY


def is_user_reseller(uid: int) -> bool:
    u = db_get_user(uid)
    val = u.get("is_reseller", 0)
    return bool(val) or str(val).strip().lower() in ("1", "true")


def get_item_price(item: dict, is_reseller: bool) -> float:
    if not item:
        return 0.0
    if is_reseller:
        res_p = item.get("reseller_price")
        if res_p is not None:
            try:
                return float(res_p)
            except (ValueError, TypeError):
                pass
    return float(item.get("price", 0.0))


def db_get_resellers():
    data = _load_db()
    resellers = []
    for uid, u in data["users"].items():
        if is_user_reseller(int(uid)):
            resellers.append({
                "id": uid,
                "first_name": u.get("first_name", "Unknown"),
                "username": u.get("username", ""),
                "total_orders": u.get("total_orders", 0),
                "total_spent": u.get("total_spent", 0.0),
            })
    resellers.sort(key=lambda x: x["total_spent"], reverse=True)
    return resellers


def db_get_admins():
    data = _load_db()
    admins = []
    for uid, u in data.get("users", {}).items():
        if int(uid) == OWNER_ID or bool(u.get("is_admin", 0)):
            admins.append({
                "id": uid,
                "first_name": u.get("first_name", "Unknown"),
                "username": u.get("username", ""),
                "is_owner": int(uid) == OWNER_ID
            })
    return admins


def db_set_setting(key: str, value: str):
    data = _load_db()
    data["settings"][key] = value
    _save_db(data)


def get_setting(key, default=None):
    return _load_db()["settings"].get(key, default)


def add_category(name: str, icon: Optional[str] = None, name_html: Optional[str] = None) -> int:
    data = _load_db()
    cid = _next_id(data, "categories")
    cat = {"id": cid, "name": name, "name_html": name_html, "icon": icon, "media_data": None}
    data["categories"].append(cat)
    _save_db(data)
    return cid


def update_category_name(cid: int, name: str, icon: Optional[str] = None, name_html: Optional[str] = None):
    data = _load_db()
    for c in data.get("categories", []):
        if c["id"] == cid:
            c["name"] = name
            c["icon"] = icon
            c["name_html"] = name_html
            break
    _save_db(data)


def get_categories():
    return [(c["id"], c["name"], c.get("icon")) for c in _load_db()["categories"]]


def del_category(cid: int):
    data = _load_db()
    data["categories"] = [c for c in data["categories"] if c["id"] != cid]
    item_ids = [i["id"] for i in data["items"] if i["cat_id"] == cid]
    data["items"] = [i for i in data["items"] if i["cat_id"] != cid]
    data["stock"] = [s for s in data["stock"] if s["item_id"] not in item_ids]
    _save_db(data)


def set_category_media(cid: int, media):
    data = _load_db()
    for c in data["categories"]:
        if c["id"] == cid:
            c["media_data"] = media
            break
    _save_db(data)


def get_category(cid: int):
    return _cat_index.get(cid)


def add_item(cat_id, name, price, reseller_price, icon, name_html: Optional[str] = None) -> int:
    data = _load_db()
    iid = _next_id(data, "items")
    item = {
        "id": iid, "cat_id": cat_id, "name": name, "name_html": name_html,
        "price": float(price), "reseller_price": float(reseller_price),
        "icon": icon, "post_media": None
    }
    data["items"].append(item)
    _save_db(data)
    return iid


def update_item_name(item_id: int, name: str, name_html: Optional[str] = None,
                     icon: Optional[str] = None, update_icon: bool = False):
    data = _load_db()
    for i in data.get("items", []):
        if i["id"] == item_id:
            i["name"] = name
            i["name_html"] = name_html
            if update_icon:
                i["icon"] = icon
            break
    _save_db(data)


def update_item_prices(item_id: int, price: float, reseller_price: float):
    data = _load_db()
    for i in data.get("items", []):
        if i["id"] == item_id:
            i["price"] = float(price)
            i["reseller_price"] = float(reseller_price)
            break
    _save_db(data)


def get_items(cat_id: int):
    return [i for i in _load_db()["items"] if i["cat_id"] == cat_id]


def get_all_items():
    return _load_db()["items"]


def get_item(item_id: int):
    return _item_index.get(item_id)


def del_item(item_id: int):
    data = _load_db()
    data["items"] = [i for i in data["items"] if i["id"] != item_id]
    data["stock"] = [s for s in data["stock"] if s["item_id"] != item_id]
    _save_db(data)


def set_item_post_media(item_id: int, media):
    data = _load_db()
    for i in data["items"]:
        if i["id"] == item_id:
            i["post_media"] = media
            break
    _save_db(data)


def add_stock_row(item_id: int, key_data: str, stype: str) -> int:
    return add_stock_rows_bulk(item_id, [(key_data, stype)])


def add_stock_rows_bulk(item_id: int, rows: List[Tuple[str, str]], is_unlimited: int = 0) -> int:
    data = _load_db()
    n = 0
    for key_data, stype in rows:
        sid = _next_id(data, "stock")
        data["stock"].append({
            "id": sid, "item_id": item_id, "key_data": key_data,
            "is_sold": 0, "is_unlimited": is_unlimited,
            "type": stype, "sold_to": None, "sold_at": None
        })
        n += 1
    if n:
        _save_db(data)
    return n


def set_unlimited_stock(item_id: int, key_data: str, stype: str) -> int:
    data = _load_db()
    data["stock"] = [
        s for s in data["stock"]
        if not (s["item_id"] == item_id and s.get("is_unlimited", 0) == 1)
    ]
    sid = _next_id(data, "stock")
    data["stock"].append({
        "id": sid, "item_id": item_id, "key_data": key_data,
        "is_sold": 0, "is_unlimited": 1,
        "type": stype, "sold_to": None, "sold_at": None
    })
    _save_db(data)
    return sid


def clear_unlimited_stock(item_id: int):
    data = _load_db()
    data["stock"] = [
        s for s in data["stock"]
        if not (s["item_id"] == item_id and s.get("is_unlimited", 0) == 1)
    ]
    _save_db(data)


def get_unlimited_stock_row(item_id: int) -> Optional[dict]:
    bucket = _stock_by_item.get(item_id) or []
    for s in bucket:
        if s["is_sold"] == 0 and s.get("is_unlimited", 0) == 1:
            return s
    return None


def is_item_unlimited(item_id: int) -> bool:
    return get_unlimited_stock_row(item_id) is not None


def count_stock(item_id: int) -> int:
    bucket = _stock_by_item.get(item_id)
    if not bucket:
        return 0
    return sum(1 for s in bucket if s["is_sold"] == 0 and s.get("is_unlimited", 0) == 0)


def has_stock(item_id: int, qty: int = 1) -> bool:
    if is_item_unlimited(item_id):
        return True
    return count_stock(item_id) >= qty


def get_stock_list(item_id: int):
    bucket = _stock_by_item.get(item_id) or []
    rows = [s for s in bucket if s["is_sold"] == 0]
    rows.sort(key=lambda x: x["id"])
    return [(s["id"], s["key_data"], s["type"]) for s in rows]


def del_stock_row(stock_id: int):
    data = _load_db()
    target = None
    for s in data["stock"]:
        if s["id"] == stock_id and s["is_sold"] == 0:
            target = s
            break
    if target is None:
        return
    data["stock"] = [s for s in data["stock"] if s["id"] != stock_id]
    _save_db(data)


def reserve_stock(item_id: int, qty: int):
    u_row = get_unlimited_stock_row(item_id)
    if u_row is not None:
        return [(u_row["id"], u_row["key_data"], u_row["type"]) for _ in range(qty)]
    data = _load_db()
    bucket = _stock_by_item.get(item_id) or []
    available = [s for s in bucket if s["is_sold"] == 0 and s.get("is_unlimited", 0) == 0]
    available.sort(key=lambda x: x["id"])
    if len(available) < qty:
        return []
    picked = available[:qty]
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    for s in picked:
        s["is_sold"] = 1
        s["sold_at"] = now
    _save_db(data)
    return [(s["id"], s["key_data"], s["type"]) for s in picked]


def record_order(uid, item_id, item_name, qty, total, payment_id="",
                 keys_delivered="", delivery_link="", product_name=""):
    data = _load_db()
    oid = _next_id(data, "orders")
    data["orders"].append({
        "id": oid, "user_id": uid, "item_id": item_id,
        "product_name": product_name,
        "item_name": item_name, "qty": qty, "total": round(float(total), 2),
        "payment_id": payment_id,
        "keys_delivered": keys_delivered,
        "delivery_link": delivery_link,
        "created_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    })
    key = str(uid)
    if key in data["users"]:
        data["users"][key]["total_orders"] = data["users"][key].get("total_orders", 0) + 1
        data["users"][key]["total_spent"] = round(float(data["users"][key].get("total_spent", 0.0)) + float(total), 2)
    _save_db(data)
    return oid


def get_user_orders(uid: int, limit: int = 20):
    rows = [o for o in _load_db()["orders"] if o["user_id"] == uid]
    rows.sort(key=lambda x: x["id"], reverse=True)
    return rows[:limit]


init_db()

# ====================================================================================================
# [ UI HELPERS ]
# ====================================================================================================

def _is_premium_id(s) -> bool:
    try:
        s2 = str(s).strip()
        return s2.isdigit() and len(s2) >= 15
    except Exception:
        return False


def tg_emoji(emoji_id: str, fallback: str = "✨") -> str:
    s = str(emoji_id or "").strip()
    if _is_premium_id(s):
        return f'<tg-emoji emoji-id="{s}">{fallback}</tg-emoji>'
    return s if s else fallback


_TG_EMOJI_TAG_RE = re.compile(
    r'<tg-emoji\s+emoji-id=["\'](\d{15,25})["\']>(.*?)</tg-emoji>',
    re.DOTALL
)
_RAW_EMOJI_ID_RE = re.compile(r'(?<!\d)(\d{15,22})(?!\d)')


def _parse_raw_ids_segment(seg: str, found_ids: list) -> Tuple[str, str]:
    html_parts = []
    plain_parts = []
    pos = 0
    for m in _RAW_EMOJI_ID_RE.finditer(seg):
        before = seg[pos:m.start()]
        if before:
            html_parts.append(html.escape(before))
            plain_parts.append(before)
        cid = m.group(1)
        found_ids.append(cid)
        html_parts.append(f'<tg-emoji emoji-id="{cid}">✨</tg-emoji>')
        pos = m.end()

    tail = seg[pos:]
    if tail:
        html_parts.append(html.escape(tail))
        plain_parts.append(tail)

    return "".join(html_parts), "".join(plain_parts)


def _parse_plain_segment(seg: str, found_ids: list) -> Tuple[str, str]:
    html_parts = []
    plain_parts = []
    pos = 0

    for m in _TG_EMOJI_TAG_RE.finditer(seg):
        before = seg[pos:m.start()]
        if before:
            b_html, b_plain = _parse_raw_ids_segment(before, found_ids)
            html_parts.append(b_html)
            plain_parts.append(b_plain)

        cid = m.group(1)
        fb = m.group(2) or "✨"
        is_first_overall = (len(found_ids) == 0 and pos == 0 and not before.strip())
        found_ids.append(cid)
        html_parts.append(f'<tg-emoji emoji-id="{cid}">{html.escape(fb)}</tg-emoji>')
        if not is_first_overall:
            plain_parts.append(fb)
        pos = m.end()

    tail = seg[pos:]
    if tail:
        t_html, t_plain = _parse_raw_ids_segment(tail, found_ids)
        html_parts.append(t_html)
        plain_parts.append(t_plain)

    return "".join(html_parts), "".join(plain_parts)


def parse_name_with_emojis(msg: Message) -> Tuple[str, str, Optional[str]]:
    """
    Parse name containing any number of Telegram Premium Emojis, raw Premium IDs,
    <tg-emoji> tags, regular emojis, and text all in one message.
    Returns: (plain_name, html_name, primary_icon_id)
    """
    raw_text = msg.text or ""
    if not raw_text.strip():
        return "", "", None

    entities = [
        e for e in (msg.entities or [])
        if e.type == "custom_emoji" and getattr(e, "custom_emoji_id", None)
    ]
    entities.sort(key=lambda e: e.offset)

    utf16_bytes = raw_text.encode("utf-16-le")
    total_u16 = len(utf16_bytes) // 2

    def u16_slice(start: int, end: int) -> str:
        return utf16_bytes[start * 2 : end * 2].decode("utf-16-le")

    html_parts = []
    plain_parts = []
    found_ids = []
    cursor = 0

    for ent in entities:
        if ent.offset < cursor:
            continue
        if ent.offset > cursor:
            seg = u16_slice(cursor, ent.offset)
            s_html, s_plain = _parse_plain_segment(seg, found_ids)
            html_parts.append(s_html)
            plain_parts.append(s_plain)

        end_off = min(ent.offset + ent.length, total_u16)
        fb = u16_slice(ent.offset, end_off)
        cid = str(ent.custom_emoji_id)

        leading_prefix = u16_slice(0, ent.offset)
        is_leading_primary = (len(found_ids) == 0 and not leading_prefix.strip())

        found_ids.append(cid)
        html_parts.append(f'<tg-emoji emoji-id="{cid}">{html.escape(fb)}</tg-emoji>')
        if not is_leading_primary:
            plain_parts.append(fb)
        cursor = end_off

    if cursor < total_u16:
        seg = u16_slice(cursor, total_u16)
        s_html, s_plain = _parse_plain_segment(seg, found_ids)
        html_parts.append(s_html)
        plain_parts.append(s_plain)

    html_name = "".join(html_parts).strip()
    plain_name = re.sub(r'\s+', ' ', "".join(plain_parts)).strip()
    primary_icon_id = found_ids[0] if found_ids else None

    if not plain_name:
        stripped_raw = _RAW_EMOJI_ID_RE.sub("", _TG_EMOJI_TAG_RE.sub(r"\2", raw_text)).strip()
        plain_name = stripped_raw if stripped_raw else "✨"

    return plain_name, html_name, primary_icon_id


def format_cat_html(cat: Optional[dict]) -> str:
    if not cat:
        return "ទំនិញ"
    if cat.get("name_html"):
        return cat["name_html"]
    cat_icon = str(cat.get("icon") or "").strip()
    safe_name = html.escape(str(cat.get("name", "")))
    if _is_premium_id(cat_icon):
        return f'<tg-emoji emoji-id="{cat_icon}">📦</tg-emoji> {safe_name}'
    elif cat_icon:
        return f"{html.escape(cat_icon)} {safe_name}"
    return safe_name


def format_item_html(item: Optional[dict]) -> str:
    if not item:
        return ""
    if item.get("name_html"):
        return item["name_html"]
    return html.escape(str(item.get("name", "")))


_IKB_FIELDS = None

def _ikb_has(field: str) -> bool:
    global _IKB_FIELDS
    if _IKB_FIELDS is None:
        try:
            _IKB_FIELDS = set(InlineKeyboardButton.model_fields.keys())
        except Exception:
            _IKB_FIELDS = set()
    return field in _IKB_FIELDS


def IBtn(text, callback_data=None, style=None, icon_custom_emoji_id=None, url=None, web_app=None):
    display_text = text
    real_icon = None

    if icon_custom_emoji_id:
        s = str(icon_custom_emoji_id).strip()
        if _is_premium_id(s):
            real_icon = s
        elif s:
            display_text = f"{s} {text}".strip()

    kwargs = {"text": display_text}
    if web_app:
        kwargs["web_app"] = web_app if isinstance(web_app, WebAppInfo) else WebAppInfo(url=str(web_app))
    elif url:
        kwargs["url"] = url
    else:
        kwargs["callback_data"] = callback_data

    if real_icon and _ikb_has("icon_custom_emoji_id"):
        kwargs["icon_custom_emoji_id"] = real_icon
    if style and _ikb_has("style"):
        kwargs["style"] = style

    return InlineKeyboardButton(**kwargs)


def RBtn(text, style=None, icon_custom_emoji_id=None, web_app=None):
    display_text = text
    real_icon = None

    if icon_custom_emoji_id:
        s = str(icon_custom_emoji_id).strip()
        if _is_premium_id(s):
            real_icon = s
        elif s:
            display_text = f"{s} {text}".strip()

    if web_app:
        wa = web_app if isinstance(web_app, WebAppInfo) else WebAppInfo(url=str(web_app))
        btn = KeyboardButton(text=display_text, web_app=wa)
    else:
        btn = KeyboardButton(text=display_text)
    if style:
        try:
            object.__setattr__(btn, 'style', style)
        except Exception:
            pass
    if real_icon:
        try:
            object.__setattr__(btn, 'icon_custom_emoji_id', real_icon)
        except Exception:
            pass
    return btn



ADMIN_TEXTS = {
    "admin_panel": {"en": "ADMIN PANEL", "km": "ផ្ទាំងគ្រប់គ្រង Admin"},
    "manage_products": {"en": "Manage Products", "km": "គ្រប់គ្រងទំនិញ"},
    "view_stock": {"en": "View Stock", "km": "មើលស្តុក"},
    "manage_stock": {"en": "Manage Stock", "km": "គ្រប់គ្រងស្តុក"},
    "broadcast": {"en": "Broadcast", "km": "ផ្ញើសារទូទៅ"},
    "manage_reseller": {"en": "Manage Reseller", "km": "គ្រប់គ្រង Reseller"},
    "manage_admins": {"en": "Manage Admins", "km": "គ្រប់គ្រង Admin"},
    "set_start_media": {"en": "Set Start Media", "km": "កំណត់ Media ចាប់ផ្ដើម"},
    "setup_group": {"en": "🛒 Setup Group", "km": "🛒 កំណត់ Group"},
    "maintenance": {"en": "Maintenance", "km": "ការថែទាំ Bot"},
    "mini_app_url": {"en": "🌐 Mini App URL", "km": "🌐 កំណត់លីង Mini App"},
    "change_lang": {"en": "🌐 Change Language", "km": "🌐 ប្ដូរភាសា"},
    "back": {"en": "Back", "km": "ត្រឡប់ក្រោយ"},
    "cancel": {"en": "Cancel", "km": "បោះបង់"},
    "create_product": {"en": "Create Product", "km": "បង្កើតទំនិញ"},
    "delete_product": {"en": "Delete Product", "km": "លុបទំនិញ"},
    "add_pic_video": {"en": "Add Picture/Video", "km": "បន្ថែមរូប/វីដេអូ"},
    "del_pic_video": {"en": "Delete Picture/Video", "km": "លុបរូប/វីដេអូ"},
    "add_plan": {"en": "Add Plan", "km": "បន្ថែមផ្លង់"},
    "del_plan": {"en": "Delete Plan", "km": "លុបផ្លង់"},
    "edit_price_plan": {"en": "Edit Price Plan", "km": "កែតម្លៃផ្លង់"},
    "edit_product_name": {"en": "Edit Product Name", "km": "កែឈ្មោះផលិតផល"},
    "edit_plan_name": {"en": "Edit Plan Name", "km": "កែឈ្មោះរយៈពេល"},
    "add_file_link": {"en": "Add File/Link", "km": "បន្ថែមឯកសារ/លីង"},
    "del_file_link": {"en": "Delete File/Link", "km": "លុបឯកសារ/លីង"},
    "manage_products_title": {"en": "<b>Manage Products & Items</b>", "km": "<b>គ្រប់គ្រងទំនិញ & ផ្លង់</b>"},
    "add_stock": {"en": "Add Stock", "km": "បន្ថែមស្តុក"},
    "view_key": {"en": "View Key", "km": "មើល Key"},
    "view_resellers": {"en": "View Resellers (Total Buy)", "km": "មើល Reseller (សរុបទិញ)"},
    "add_reseller": {"en": "Add Reseller", "km": "បន្ថែម Reseller"},
    "del_reseller": {"en": "Del Reseller", "km": "លុប Reseller"},
    "refresh": {"en": "Refresh", "km": "ផ្ទុកឡើងវិញ"},
    "manage_reseller_title": {"en": "<b>Manage Reseller</b>\n\nChoose an option:", "km": "<b>គ្រប់គ្រង Reseller</b>\n\nសូមជ្រើសរើស៖"},
    "view_admins": {"en": "View Admins", "km": "មើលបញ្ជី Admin"},
    "add_admin": {"en": "Add Admin", "km": "បន្ថែម Admin"},
    "del_admin": {"en": "Del Admin", "km": "លុប Admin"},
    "manage_admins_title": {"en": "<b>MANAGE ADMINS</b>", "km": "<b>គ្រប់គ្រង ADMIN</b>"},
    "add_group": {"en": "🛒 Add Group", "km": "🛒 បន្ថែម Group"},
    "del_group": {"en": "🗑 Del Group", "km": "🗑 លុប Group"},
    "view_groups": {"en": "📋 View Groups", "km": "📋 មើល Group"},
    "open": {"en": "Open", "km": "បើក"},
    "close": {"en": "Close", "km": "បិទ"},
    "lang_switched_en": {"en": "✅ Language switched to English", "km": "✅ បានប្ដូរទៅភាសាអង់គ្លេស"},
    "lang_switched_km": {"en": "✅ Language switched to Khmer", "km": "✅ បានប្ដូរទៅភាសាខ្មែរ"},
}

def get_admin_lang() -> str:
    lang = get_setting("admin_lang", "en")
    return lang if lang in ("en", "km") else "en"

def t(key: str) -> str:
    lang = get_admin_lang()
    entry = ADMIN_TEXTS.get(key, {})
    return entry.get(lang) or entry.get("en") or key


def cancel_inline():
    return InlineKeyboardMarkup(inline_keyboard=[[
        IBtn(text=t("cancel"), callback_data="cancel_action", style="danger")
    ]])


def get_main_reply_kb(uid: int) -> ReplyKeyboardMarkup:
    mini_url = get_mini_app_url()
    row1 = [RBtn(text="ទិញឥឡូវនេះ", style="success", icon_custom_emoji_id=ICON_BUY_NOW)]
    if mini_url:
        row1.insert(0, RBtn(text="🛍️ បើកហាង (Mini App)", style="primary", web_app=WebAppInfo(url=mini_url)))
    kb = [row1]
    if is_admin_user(uid):
        kb.append([RBtn(text="Admin Panel", style="danger", icon_custom_emoji_id=ICON_ADMIN_PANEL)])
    return ReplyKeyboardMarkup(keyboard=kb, resize_keyboard=True)


async def cancel_and_delete_user_qr(uid: int):
    info = _active_user_qrs.pop(uid, None)
    if info:
        chat_id, msg_id, payment_id = info
        cancelled_payments.add(payment_id)
        try:
            await bot.delete_message(chat_id, msg_id)
        except Exception:
            pass


def get_order_groups():
    data = _load_db()
    settings = data.get("settings", {})
    groups = settings.get("order_groups")
    if isinstance(groups, list) and groups:
        return [str(g) for g in groups if g]
    old = settings.get("order_group_id") or settings.get("channel_id") or ""
    if old:
        settings["order_groups"] = [str(old)]
        _save_db(data)
        return [str(old)]
    return []


async def alert_to_channel(text):
    groups = get_order_groups()
    if not groups:
        return
    for gid in groups:
        try:
            await bot.send_message(int(gid), text)
        except Exception as e:
            logger.warning(f"alert_to_channel failed for {gid}: {e}")
        await asyncio.sleep(0.05)


def is_admin_user(uid: int) -> bool:
    if uid == OWNER_ID:
        return True
    return bool(db_get_user(uid).get("is_admin", 0))


def admin_main_kb():
    return InlineKeyboardMarkup(inline_keyboard=[
        [IBtn(text=t("manage_products"), callback_data="adm_manage_products", style="primary",
              icon_custom_emoji_id=ICON_CREATE_PRODUCT)],
        [IBtn(text=t("view_stock"), callback_data="adm_view_stock", style="primary",
              icon_custom_emoji_id=ICON_DELETE_PRODUCT),
         IBtn(text=t("manage_stock"), callback_data="adm_manage_stock", style="primary",
              icon_custom_emoji_id=ICON_ADD_PIC_VIDEO)],
        [IBtn(text=t("broadcast"), callback_data="adm_broadcast", style="primary",
              icon_custom_emoji_id=ICON_ADD_PLAN),
         IBtn(text=t("manage_reseller"), callback_data="adm_reseller", style="primary",
              icon_custom_emoji_id=ICON_DEL_PLAN)],
        [IBtn(text=t("manage_admins"), callback_data="adm_manage_admins", style="primary",
              icon_custom_emoji_id=ICON_ADD_ADMIN),
         IBtn(text=t("set_start_media"), callback_data="adm_start_media", style="primary",
              icon_custom_emoji_id=ICON_DEL_FILE_LINK)],
        [IBtn(text=t("setup_group"), callback_data="adm_setup_group", style="success",
              icon_custom_emoji_id=ICON_SETUP_GROUP),
         IBtn(text=t("maintenance"), callback_data="adm_maintenance", style="primary",
              icon_custom_emoji_id=ICON_MAINT_OPEN)],
        [IBtn(text=t("mini_app_url"), callback_data="adm_mini_app_url", style="success"),
         IBtn(text=t("change_lang"), callback_data="adm_change_lang", style="primary")]
    ])


def setup_group_kb():
    return InlineKeyboardMarkup(inline_keyboard=[
        [IBtn(text=t("add_group"), callback_data="adm_add_group", style="success",
              icon_custom_emoji_id=ICON_ADD_GROUP)],
        [IBtn(text=t("del_group"), callback_data="adm_del_group", style="danger",
              icon_custom_emoji_id=ICON_DEL_GROUP),
         IBtn(text=t("view_groups"), callback_data="adm_view_group", style="success",
              icon_custom_emoji_id=ICON_VIEW_GROUP)],
        [IBtn(text=t("back"), callback_data="back_admin", style="primary",
              icon_custom_emoji_id=ICON_BACK)]
    ])


def manage_products_kb():
    return InlineKeyboardMarkup(inline_keyboard=[
        [IBtn(text=t("create_product"), callback_data="adm_add_cat", style="success",
              icon_custom_emoji_id=ICON_CREATE_PRODUCT),
         IBtn(text=t("delete_product"), callback_data="adm_del_cat", style="danger",
              icon_custom_emoji_id=ICON_DELETE_PRODUCT)],
        [IBtn(text=t("edit_product_name"), callback_data="adm_edit_cat_name", style="primary",
              icon_custom_emoji_id=ICON_CREATE_PRODUCT),
         IBtn(text=t("edit_plan_name"), callback_data="adm_edit_item_name", style="primary",
              icon_custom_emoji_id=ICON_ADD_PLAN)],
        [IBtn(text=t("add_pic_video"), callback_data="adm_add_cat_media", style="success",
              icon_custom_emoji_id=ICON_ADD_PIC_VIDEO),
         IBtn(text=t("del_pic_video"), callback_data="adm_del_cat_media", style="danger",
              icon_custom_emoji_id=ICON_DEL_PIC_VIDEO)],
        [IBtn(text=t("add_plan"), callback_data="adm_add_item", style="success",
              icon_custom_emoji_id=ICON_ADD_PLAN),
         IBtn(text=t("del_plan"), callback_data="adm_del_item", style="danger",
              icon_custom_emoji_id=ICON_DEL_PLAN)],
        [IBtn(text=t("edit_price_plan"), callback_data="adm_edit_item_price", style="primary",
              icon_custom_emoji_id=ICON_ADD_PLAN)],
        [IBtn(text=t("add_file_link"), callback_data="adm_add_post_media", style="success",
              icon_custom_emoji_id=ICON_ADD_FILE_LINK),
         IBtn(text=t("del_file_link"), callback_data="adm_del_post_media", style="danger",
              icon_custom_emoji_id=ICON_DEL_FILE_LINK)],
        [IBtn(text=t("back"), callback_data="back_admin", style="primary",
              icon_custom_emoji_id=ICON_BACK)]
    ])


def manage_admins_kb():
    return InlineKeyboardMarkup(inline_keyboard=[
        [IBtn(text=t("view_admins"), callback_data="adm_view_admins", style="success",
              icon_custom_emoji_id=ICON_VIEW_ADMINS)],
        [IBtn(text=t("add_admin"), callback_data="adm_add_admin", style="success",
              icon_custom_emoji_id=ICON_ADD_ADMIN),
         IBtn(text=t("del_admin"), callback_data="adm_del_admin", style="danger",
              icon_custom_emoji_id=ICON_DEL_ADMIN)],
        [IBtn(text=t("back"), callback_data="back_admin", style="primary",
              icon_custom_emoji_id=ICON_BACK)]
    ])


def maintenance_kb():
    is_closed = get_setting("maintenance", "0") == "1"
    status_label = (
        f"<tg-emoji emoji-id=\"{ICON_MAINT_CLOSE}\">🔴</tg-emoji> <b>CLOSED (បិទ)</b>"
        if is_closed else
        f"<tg-emoji emoji-id=\"{ICON_MAINT_OPEN}\">🟢</tg-emoji> <b>OPEN (បើកដំណើរការ)</b>"
    )

    text = (
        f"<tg-emoji emoji-id=\"{ICON_MAINT_TITLE}\">🛠️</tg-emoji> <b>BOT MAINTENANCE</b>\n"
        f"━━━━━━━━━━━━━━━━━━━\n"
        f"<tg-emoji emoji-id=\"{ICON_MAINT_STATUS}\">🚦</tg-emoji> ស្ថានភាពបច្ចុប្បន្ន៖ {status_label}\n\n"
        f"<tg-emoji emoji-id=\"{ICON_MAINT_OPEN}\">🟢</tg-emoji> • <b>Open</b> : បើកឱ្យ User ទិញទំនិញធម្មតា\n"
        f"<tg-emoji emoji-id=\"{ICON_MAINT_CLOSE}\">🔴</tg-emoji> • <b>Close</b> : បិទ Bot (ពេល User ចុច Buy Now នឹងលោត \"Bot Update សូមរងចាំ\")\n"
        f"━━━━━━━━━━━━━━━━━━━"
    )

    kb = InlineKeyboardMarkup(inline_keyboard=[
        [IBtn(text="Open", callback_data="adm_maint_open", style="success",
              icon_custom_emoji_id=ICON_MAINT_OPEN),
         IBtn(text="Close", callback_data="adm_maint_close", style="danger",
              icon_custom_emoji_id=ICON_MAINT_CLOSE)],
        [IBtn(text="Back", callback_data="back_admin", style="primary",
              icon_custom_emoji_id=ICON_BACK)]
    ])
    return text, kb


MANAGE_PRODUCTS_TEXT = "<b>Manage Products & Items</b>"
ADMIN_PANEL_TEXT = "<b>ADMIN PANEL</b>"

# ====================================================================================================
# [ QR CODE GENERATION ]
# ====================================================================================================

def render_khqr_png(qr_string: str) -> Optional[io.BytesIO]:
    if not qr_string:
        return None
    try:
        qr = qrcode.QRCode(
            version=None,
            error_correction=qrcode.constants.ERROR_CORRECT_M,
            box_size=10,
            border=2,
        )
        qr.add_data(qr_string)
        qr.make(fit=True)
        img = qr.make_image(fill_color="black", back_color="white")
        buf = io.BytesIO()
        img.save(buf, format="PNG")
        buf.seek(0)
        return buf
    except Exception as e:
        logger.error(f"QRCode render failed: {e}")
        return None

# ====================================================================================================
# [ GLOBAL CANCEL ]
# ====================================================================================================

@dp.callback_query(F.data == "cancel_action")
@auto_answer()
async def cancel_action_handler(call: CallbackQuery, state: FSMContext):
    current_state = await state.get_state()
    state_data = await state.get_data()
    await state.clear()
    await cancel_and_delete_user_qr(call.from_user.id)
    try:
        await call.message.delete()
    except Exception:
        pass

    if current_state == OrderFSM.custom_qty.state:
        item_id = state_data.get("item_id")
        if item_id:
            await render_checkout(call, item_id, 1, is_edit=False)
        else:
            await send_categories(call)
        return

    if is_admin_user(call.from_user.id):
        await bot.send_message(call.message.chat.id, ADMIN_PANEL_TEXT,
                               reply_markup=admin_main_kb())
    else:
        await send_categories(call)


@dp.callback_query(F.data.startswith("cancelpay_"))
async def cancel_payment_handler(call: CallbackQuery, state: FSMContext):
    payment_id = call.data.split("_", 1)[1]
    final_status = await khqr_check_payment(payment_id)
    if final_status and final_status.lower() in PAID_STATUSES:
        return await quick_answer(call, "⚠️ ការទូទាត់បានជោគជ័យរួចហើយ! សូមរង់ចាំទំនិញ...", show_alert=True)

    cancelled_payments.add(payment_id)
    _active_user_qrs.pop(call.from_user.id, None)
    await quick_answer(call)
    await state.clear()

    try:
        await call.message.delete()
    except Exception:
        pass

    rk = get_main_reply_kb(call.from_user.id)
    await bot.send_message(
        call.message.chat.id,
        f"<tg-emoji emoji-id=\"{ICON_PAY_CANCELLED}\">❌</tg-emoji> <b>Payment cancelled.</b>",
        reply_markup=rk
    )
    await send_categories(call)


@dp.message(Command("cancel"))
async def cmd_cancel(msg: Message, state: FSMContext):
    await state.clear()
    await cancel_and_delete_user_qr(msg.from_user.id)
    rk = get_main_reply_kb(msg.from_user.id)
    await msg.answer(
        f"<tg-emoji emoji-id=\"{ICON_PAY_CANCELLED}\">❌</tg-emoji> <b>Payment cancelled.</b>",
        reply_markup=rk
    )

# ====================================================================================================
# [ KHQR API ]
# ====================================================================================================

PAID_STATUSES   = {"paid", "success", "completed", "approved", "successful"}
FAILED_STATUSES = {"expired", "failed", "underpaid", "cancelled", "canceled", "rejected"}


async def khqr_create_payment(amount: float) -> Dict[str, Any]:
    headers = {
        "Authorization": f"Bearer {get_effective_khqr_key()}",
        "Content-Type": "application/json"
    }
    try:
        amt = round(float(amount), 2)
    except (TypeError, ValueError):
        return {"ok": False, "error_text": "Invalid amount"}

    if amt < 0.01:
        return {"ok": False, "error_text": "Amount too small (min $0.01)"}

    payload = {"amount": amt}

    try:
        async with get_http().post(KHQR_CREATE_URL, json=payload, headers=headers) as resp:
            raw_text = await resp.text()
            try:
                data = json.loads(raw_text)
            except Exception:
                logger.warning(f"KHQR create non-JSON [{resp.status}]: {raw_text[:200]}")
                return {"ok": False, "error_text": f"HTTP {resp.status}: invalid JSON response"}

            if not isinstance(data, dict):
                return {"ok": False, "error_text": "Malformed API response"}

            if "ok" not in data:
                data["ok"] = bool(data.get("id") or data.get("qr"))

            logger.info(f"KHQR create [{resp.status}]: ok={data.get('ok')}, id={data.get('id')}, amount=${amt}")

            if not data.get("ok"):
                data.setdefault("error_text", f"HTTP {resp.status}: {data.get('msg') or raw_text[:150]}")
            if data.get("ok") and not data.get("qr"):
                return {"ok": False, "error_text": "API returned ok but missing QR string"}
            return data

    except asyncio.TimeoutError:
        return {"ok": False, "error_text": "Gateway timeout"}
    except aiohttp.ClientError as e:
        return {"ok": False, "error_text": f"Network error: {e}"}
    except Exception as e:
        logger.error(f"KHQR Create Error: {e}", exc_info=True)
        return {"ok": False, "error_text": str(e)}


async def khqr_check_payment(payment_id: str) -> str:
    if not payment_id:
        return ""
    headers = {"Authorization": f"Bearer {get_effective_khqr_key()}"}
    try:
        async with get_http().get(KHQR_CHECK_URL, headers=headers,
                                  params={"id": payment_id}) as resp:
            if resp.status != 200:
                logger.warning(f"KHQR check HTTP {resp.status} for {payment_id}")
                return ""
            try:
                data = await resp.json(content_type=None)
            except Exception:
                return ""
            if not isinstance(data, dict):
                return ""

            payment_obj = data.get("payment") if isinstance(data.get("payment"), dict) else data
            status = str(payment_obj.get("status") or "").strip().lower()
            return status
    except asyncio.TimeoutError:
        return ""
    except Exception as e:
        logger.error(f"KHQR Check Error: {e}")
        return ""


def _mark_processed(payment_id: str) -> bool:
    if not payment_id:
        return True
    now = time.time()
    stale = [k for k, t in _processed_payments.items() if now - t > 1800]
    for k in stale:
        _processed_payments.pop(k, None)
    if payment_id in _processed_payments:
        return False
    _processed_payments[payment_id] = now
    return True

# ====================================================================================================
# [ FSM STATES ]
# ====================================================================================================

class OrderFSM(StatesGroup):
    custom_qty = State()

class AdminAddCat(StatesGroup):
    name = State()

class AdminEditCatName(StatesGroup):
    cat_id = State()
    name = State()

class AdminAddItem(StatesGroup):
    cat_id = State(); name = State(); price = State()
    reseller_price = State(); icon = State()

class AdminEditItemName(StatesGroup):
    item_id = State()
    name = State()

class AdminEditItemPrice(StatesGroup):
    item_id = State()
    price = State()
    reseller_price = State()

class AdminAddStock(StatesGroup):
    item_id = State(); mode = State(); keys = State()

class AdminBroadcast(StatesGroup):
    msg = State()

class AdminReseller(StatesGroup):
    add_id = State(); del_id = State()

class AdminAdmin(StatesGroup):
    add_id = State(); del_id = State()

class AdminGroup(StatesGroup):
    add_id = State()

class AdminStartMedia(StatesGroup):
    media = State()

class AdminCatMedia(StatesGroup):
    cat_id = State(); media = State()

class AdminPostMedia(StatesGroup):
    item_id = State(); media = State()

class AdminMiniAppUrl(StatesGroup):
    url = State()

# ====================================================================================================
# [ START ]
# ====================================================================================================

@dp.message(CommandStart())
async def cmd_start(msg: Message, state: FSMContext):
    await state.clear()
    await cancel_and_delete_user_qr(msg.from_user.id)
    raw_fname = msg.from_user.first_name or "Unknown"
    fname = html.escape(raw_fname)
    uname = msg.from_user.username or ""

    db_upsert_user(msg.from_user.id, first_name=raw_fname, username=uname)

    rk = get_main_reply_kb(msg.from_user.id)

    e_hello = tg_emoji(ICON_HELLO, "👋")
    e_store = tg_emoji(ICON_STORE, "🏪")
    e_buy   = tg_emoji(ICON_BUY_NOW, "🛒")

    text = (
        f"{e_hello} <b>សួស្ដី {fname}</b>\n"
        f"{e_store} ស្វាគមន៍មកកាន់ហាងរបស់យើងខ្ញុំ សូមលោកអ្នកចុច {e_buy} <b>ទិញឥឡូវនេះ</b> ."
    )

    start_media = get_setting('start_media')
    if start_media:
        try:
            m_type, m_id = start_media.split(':', 1)
            if m_type == 'photo':
                await msg.answer_photo(m_id, caption=text, reply_markup=rk)
                return
            elif m_type == 'video':
                await msg.answer_video(m_id, caption=text, reply_markup=rk)
                return
        except Exception as e:
            logger.warning(f"start_media send failed: {e}")
    await msg.answer(text, reply_markup=rk)
    mini_url = get_mini_app_url()
    if mini_url:
        try:
            inline_wa = InlineKeyboardMarkup(inline_keyboard=[[
                IBtn(text="🛍️ បើកហាង SINA STORE (Mini App)", style="primary",
                     icon_custom_emoji_id=ICON_STORE, web_app=WebAppInfo(url=mini_url))
            ]])
            await msg.answer(
                f"{e_store} <b>ចុចប៊ូតុងខាងក្រោមដើម្បីបើកហាង Mini App ទិញដោយស្វ័យប្រវត្តិ 24/7៖</b>",
                reply_markup=inline_wa
            )
        except Exception as e:
            logger.warning(f"Mini App inline button send failed: {e}")


@dp.message(Command("app"))
async def cmd_open_mini_app(msg: Message):
    mini_url = get_mini_app_url()
    if not mini_url:
        return await msg.answer(
            "⚠️ មិនទាន់បានកំណត់លីង Mini App (HTTPS) នៅឡើយទេ!\n"
            "សូម Admin ចូល <b>Admin Panel → 🌐 Mini App URL</b> ដើម្បីដាក់លីង។"
        )
    kb = InlineKeyboardMarkup(inline_keyboard=[[
        IBtn(text="🛍️ បើកហាង (Mini App)", style="primary",
             icon_custom_emoji_id=ICON_STORE, web_app=WebAppInfo(url=mini_url))
    ]])
    await msg.answer("🛍️ <b>ចុចប៊ូតុងខាងក្រោមដើម្បីបើកហាង Mini App៖</b>", reply_markup=kb)

# ====================================================================================================
# [ SHOP FLOW ]
# ====================================================================================================

@dp.message(F.text == "ទិញឥឡូវនេះ")
@dp.message(Command("buy"))
async def shop_categories(msg: Message, state: FSMContext):
    if get_setting("maintenance", "0") == "1" and not is_admin_user(msg.from_user.id):
        return await msg.answer("Bot Update សូមរងចាំ")

    await state.clear()
    await cancel_and_delete_user_qr(msg.from_user.id)
    await send_categories(msg)


async def send_categories(event):
    cats = get_categories()
    if not cats:
        txt = "មិនទាន់បង្កើតទំនិញនោះឡើយទេ"
        if isinstance(event, CallbackQuery):
            return await safe_edit_or_send(event, txt)
        return await event.answer(txt)

    kb = [[IBtn(text=c[1], callback_data=f"sel_cat_{c[0]}",
                style="primary", icon_custom_emoji_id=c[2])] for c in cats]
    contact = get_setting("contact_admin", "") or ""
    owner_url = f"https://t.me/{contact.lstrip('@')}" if contact.startswith("@") else f"tg://user?id={OWNER_ID}"
    kb.append([IBtn(text="Contact Admin", url=owner_url, style="success",
                    icon_custom_emoji_id="5443038326535759644")])
    text = '<tg-emoji emoji-id="6284847737548578337">🛒</tg-emoji> <b>សូមជ្រើសរើសប្រភេទខាងក្រោម</b>'
    mk = InlineKeyboardMarkup(inline_keyboard=kb)

    if isinstance(event, CallbackQuery):
        await safe_edit_or_send(event, text, mk)
    else:
        await event.answer(text, reply_markup=mk)


@dp.callback_query(F.data.startswith("sel_cat_"))
@auto_answer()
async def shop_items(call: CallbackQuery):
    if get_setting("maintenance", "0") == "1" and not is_admin_user(call.from_user.id):
        return await quick_answer(call, "Bot Update សូមរងចាំ", show_alert=True)

    try:
        cat_id = int(call.data.split("_")[2])
    except (ValueError, IndexError):
        return
    cat = get_category(cat_id)
    if not cat:
        return
    items = get_items(cat_id)

    uid = call.from_user.id
    is_res = is_user_reseller(uid)

    kb = []
    for i in items:
        is_unlim = is_item_unlimited(i["id"])
        stock_count = count_stock(i["id"])
        effective_price = get_item_price(i, is_res)

        if is_res:
            price_part = f"(${effective_price:.2f} reseller)"
        else:
            price_part = f"(${effective_price:.2f})"

        if is_unlim:
            stock_part = "[Stock : Unlimited]"
            btn_style = "success"
        elif stock_count > 0:
            stock_part = f"[Stock : {stock_count}]"
            btn_style = "success"
        else:
            stock_part = "[Stock : Out]"
            btn_style = "danger"

        btn_text = f"{i['name']} {price_part} {stock_part}"
        kb.append([IBtn(text=btn_text, callback_data=f"sel_item_{i['id']}",
                        style=btn_style, icon_custom_emoji_id=i.get("icon"))])

    kb.append([IBtn(text="Back", callback_data="back_to_cat",
                    style="danger", icon_custom_emoji_id="5352759161945867747")])
    mk = InlineKeyboardMarkup(inline_keyboard=kb)

    text = f"<b>{format_cat_html(cat)}</b>"

    if cat.get("media_data"):
        try:
            await call.message.delete()
        except Exception:
            pass
        try:
            m_type, m_id = cat["media_data"].split(':', 1)
            if m_type == 'photo':
                await bot.send_photo(call.message.chat.id, m_id, caption=text, reply_markup=mk)
            elif m_type == 'video':
                await bot.send_video(call.message.chat.id, m_id, caption=text, reply_markup=mk)
            else:
                raise ValueError
        except Exception:
            await bot.send_message(call.message.chat.id, text, reply_markup=mk)
        return

    await safe_edit_or_send(call, text, mk)


@dp.callback_query(F.data == "back_to_cat")
@auto_answer()
async def back_to_cat_handler(call: CallbackQuery):
    await send_categories(call)


@dp.callback_query(F.data.startswith("sel_item_"))
@auto_answer()
async def pre_checkout_item(call: CallbackQuery, state: FSMContext):
    if get_setting("maintenance", "0") == "1" and not is_admin_user(call.from_user.id):
        return await quick_answer(call, "Bot Update សូមរងចាំ", show_alert=True)

    try:
        item_id = int(call.data.split("_")[2])
    except (ValueError, IndexError):
        return
    if not has_stock(item_id, 1):
        return await bot.send_message(
            call.message.chat.id,
            f"<tg-emoji emoji-id=\"{ICON_STOCK_OUT}\">⚠️</tg-emoji> <b>Stock Out! Please try again later.</b>"
        )
    await render_checkout(call, item_id, 1, is_edit=True)


@dp.callback_query(F.data.startswith("setqty_"))
@auto_answer()
async def ask_custom_qty(call: CallbackQuery, state: FSMContext):
    if get_setting("maintenance", "0") == "1" and not is_admin_user(call.from_user.id):
        return await quick_answer(call, "Bot Update សូមរងចាំ", show_alert=True)

    try:
        item_id = int(call.data.split("_")[1])
    except (ValueError, IndexError):
        return
    await state.update_data(item_id=item_id, msg_id=call.message.message_id)
    try:
        await call.message.edit_text("សូមវាយបញ្ចូលចំនួនដែលអ្នកចង់ទិញ (ជាលេខ):",
                                      reply_markup=cancel_inline())
    except Exception:
        pass
    await state.set_state(OrderFSM.custom_qty)


@dp.message(OrderFSM.custom_qty)
async def process_custom_qty(msg: Message, state: FSMContext):
    data = await state.get_data()
    try:
        qty = int((msg.text or "").strip())
        if qty <= 0:
            raise ValueError
    except Exception:
        return await msg.answer("❌ សូមបញ្ចូលចំនួនជាលេខត្រឹមត្រូវ!", reply_markup=cancel_inline())
    try:
        await msg.delete()
    except Exception:
        pass
    await render_checkout(msg, data['item_id'], qty, is_edit=False,
                          old_msg_id=data.get('msg_id'))
    await state.clear()


async def render_checkout(event, item_id, qty, is_edit=True, old_msg_id=None):
    uid = event.from_user.id
    chat_id = (
        event.message.chat.id
        if isinstance(event, CallbackQuery) and event.message
        else (event.chat.id if isinstance(event, Message) else event.from_user.id)
    )

    is_res = is_user_reseller(uid)
    item = get_item(item_id)
    if not item:
        return

    cat = get_category(item.get("cat_id"))

    u_price = get_item_price(item, is_res)
    total = u_price * qty
    is_unlim = is_item_unlimited(item_id)
    stock_count = count_stock(item_id)
    stock_display = "Unlimited" if is_unlim else str(stock_count)

    pay_enabled = True if is_unlim else (stock_count >= qty and stock_count > 0)

    safe_cat_name = format_cat_html(cat)
    safe_item_name = format_item_html(item)

    text = (
        f'<tg-emoji emoji-id="{ICON_CONFIRM_TITLE}">🛒</tg-emoji> <b>សូមជ្រើសរើស វិធីទូទាត់ប្រាក់</b>\n'
        f'━━━━━━━━━━━━━━━━━━━━━\n'
        f'<tg-emoji emoji-id="5312361253610475399">📦</tg-emoji> <b>ឈ្មោះទំនិញ៖</b> {safe_cat_name}\n'
        f'<tg-emoji emoji-id="5382194935057372936">🏷</tg-emoji> <b>រយៈពេល៖</b> {safe_item_name}\n'
        f'<tg-emoji emoji-id="6228765605080605101">💵</tg-emoji> <b>តម្លៃ៖</b> ${u_price:.2f}\n'
        f'━━━━━━━━━━━━━━━━━━━━━\n'
        f'<tg-emoji emoji-id="{ICON_CONFIRM_QTY}">🔢</tg-emoji> <b>ចំនួន key កំណត់៖</b> {qty}\n'
        f'<tg-emoji emoji-id="6228765605080605101">💰</tg-emoji> <b>តម្លៃសរុប៖</b> ${total:.2f}\n'
        f'<tg-emoji emoji-id="6269366244462301331">📊</tg-emoji> <b>ចំនួនស្តុក៖</b> {stock_display}\n\n'
        f'តើអ្នកចង់ទិញទំនិញនេះមែនសូមចុច " ទូទាត់ប្រាក់ " ដើម្បីបង់ប្រាក់ !'
    )

    kb_rows = [[IBtn(text="វាយចំនួន key ផ្ទាល់ខ្លួន", callback_data=f"setqty_{item_id}",
                     style="primary", icon_custom_emoji_id="5258215635996908355")]]

    if pay_enabled:
        kb_rows.append([IBtn(text=f"ទូទាត់ប្រាក់ [${total:.2f}]", callback_data=f"abapay_{item_id}_{qty}",
                             style="success", icon_custom_emoji_id="6181304696041378504")])
    else:
        kb_rows.append([IBtn(text="ទូទាត់ប្រាក់ (Out of Stock)", callback_data="out_of_stock",
                             style="danger", icon_custom_emoji_id="6316599954026535998")])

    kb_rows.append([IBtn(text="Back", callback_data=f"sel_cat_{item['cat_id']}",
                         style="danger", icon_custom_emoji_id="5352759161945867747")])
    kb = InlineKeyboardMarkup(inline_keyboard=kb_rows)

    if old_msg_id:
        try:
            await bot.delete_message(chat_id, old_msg_id)
        except Exception:
            pass

    if is_edit and isinstance(event, CallbackQuery) and event.message:
        await safe_edit_or_send(event, text, kb)
        return

    await bot.send_message(chat_id, text, reply_markup=kb)


@dp.callback_query(F.data == "out_of_stock")
@auto_answer("Stock Out! Please try again later.", alert=True)
async def out_of_stock_handler(call: CallbackQuery):
    pass

# ====================================================================================================
# [ ABA KHQR CHECKOUT ]
# ====================================================================================================

def _parse_expires_at(expires_at) -> Optional[float]:
    if expires_at is None:
        return None

    if isinstance(expires_at, (int, float)):
        v = float(expires_at)
        return v / 1000 if v > 1e12 else v

    s = str(expires_at).strip()
    if not s:
        return None

    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp()
    except Exception:
        pass

    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S",
                "%Y-%m-%d %H:%M", "%d-%m-%Y %H:%M:%S"):
        try:
            return datetime.strptime(s, fmt).timestamp()
        except ValueError:
            pass
    return None


async def _live_qr_countdown(chat_id: int, msg_id: int, payment_id: str,
                              expires_ts: float, caption_builder,
                              reply_markup: Optional[InlineKeyboardMarkup] = None):
    last_cap = None
    last_edit_time = 0

    while True:
        if payment_id in cancelled_payments:
            return

        remaining = int(expires_ts - time.time())
        if remaining < 0:
            remaining = 0

        cap = caption_builder(remaining)
        now = time.time()

        if cap != last_cap and (now - last_edit_time >= 0.9 or remaining <= 5):
            try:
                await bot.edit_message_caption(
                    chat_id=chat_id,
                    message_id=msg_id,
                    caption=cap,
                    reply_markup=reply_markup,
                )
                last_cap = cap
                last_edit_time = now
            except TelegramBadRequest as e:
                low = str(e).lower()
                if "message to edit not found" in low or "message can't be edited" in low:
                    return
                if "message is not modified" in low:
                    last_cap = cap
                elif "flood" in low or "retry" in low:
                    await asyncio.sleep(1.5)
            except Exception:
                pass

        if remaining <= 0:
            return

        if remaining > 10:
            await asyncio.sleep(0.5)
        else:
            await asyncio.sleep(0.2)


@dp.callback_query(F.data.startswith("abapay_"))
@auto_answer()
async def handle_aba_pay(call: CallbackQuery):
    uid = call.from_user.id

    if get_setting("maintenance", "0") == "1" and not is_admin_user(uid):
        return await bot.send_message(call.message.chat.id, "Bot Update សូមរងចាំ")

    parts = call.data.split("_")
    try:
        item_id, qty = int(parts[1]), int(parts[2])
    except (ValueError, IndexError):
        return await bot.send_message(call.message.chat.id, "❌ Invalid request.")

    if not is_item_unlimited(item_id):
        stock_qty = count_stock(item_id)
        if qty > stock_qty:
            return await bot.send_message(
                call.message.chat.id,
                f'<tg-emoji emoji-id="{ICON_STOCK_OUT}">⚠️</tg-emoji> <b>Stock Out! Please try again later.</b> (មាន {stock_qty})')

    is_res = is_user_reseller(uid)
    item = get_item(item_id)
    if not item:
        return await bot.send_message(call.message.chat.id, "Item not found.")

    u_price = get_item_price(item, is_res)
    total = round(u_price * qty, 2)

    await cancel_and_delete_user_qr(uid)

    try:
        await call.message.delete()
    except Exception:
        pass

    try:
        loading_msg = await bot.send_message(
            call.message.chat.id,
            f'<tg-emoji emoji-id="{ICON_CREATING_KHQR}">⏱️</tg-emoji> '
            f'<b>Creating your secure KHQR…</b>',
            reply_markup=ReplyKeyboardRemove()
        )
    except Exception:
        loading_msg = None

    res = await khqr_create_payment(total)

    if not res or not res.get("ok"):
        err = (
            (res or {}).get("msg")
            or (res or {}).get("error_text")
            or (res or {}).get("error")
            or "Unknown error"
        )
        if loading_msg:
            try:
                await loading_msg.delete()
            except Exception:
                pass
        rk = get_main_reply_kb(uid)
        return await bot.send_message(
            call.message.chat.id, f"❌ Failed to create QR!\n<code>{err}</code>",
            reply_markup=rk)

    payment_id   = str(res.get("id"))
    qr_string    = res.get("qr")
    expires_at   = res.get("expires_at")
    aba_deep     = res.get("aba_deeplink")

    expires_ts = _parse_expires_at(expires_at)
    if expires_ts is None or expires_ts <= time.time():
        expires_ts = time.time() + 600

    cap_template = (
        f"<tg-emoji emoji-id=\"6158997026747983036\">🏦</tg-emoji> <b>ABA PAY WAY (KHQR)</b>\n"
        f"- <tg-emoji emoji-id=\"5197434882321567830\">💵</tg-emoji> ចំនួនត្រូវ pay : <b>${total:.2f}</b>\n"
        f"- <tg-emoji emoji-id=\"5345987742276797245\">📦</tg-emoji> ទំនិញ : <b>{format_item_html(item)}</b> x{qty}\n"
        f"- <tg-emoji emoji-id=\"5444856076954520455\">🧾</tg-emoji> Ref : <code>{payment_id}</code>\n"
        f"- <tg-emoji emoji-id=\"5386367538735104399\">⏱️</tg-emoji> <b>QR Expires in :</b> <b>{{COUNTDOWN}}</b>\n"
        f"- <tg-emoji emoji-id=\"6129570565125577536\">⚡️</tg-emoji> ពេលផេររួច ទំនិញនឹងលូតដោយស្វ័យប្រវត្តិ"
    )

    def build_cap(remaining: int) -> str:
        mm, ss = divmod(max(0, remaining), 60)
        return cap_template.replace("{COUNTDOWN}", f"{mm:02d}:{ss:02d}")

    initial_cap = build_cap(int(expires_ts - time.time()))

    kb_arr = []
    if aba_deep:
        kb_arr.append([IBtn(text="Open ABA Mobile", url=aba_deep, style="primary",
                            icon_custom_emoji_id="6316599954026535998")])

    kb_arr.append([IBtn(text="Cancel QR / បោះបង់", callback_data=f"cancelpay_{payment_id}",
                        style="danger", icon_custom_emoji_id="6102914615107133393")])
    kb = InlineKeyboardMarkup(inline_keyboard=kb_arr)

    if loading_msg:
        try:
            await loading_msg.delete()
        except Exception:
            pass

    png_buf = await asyncio.to_thread(render_khqr_png, qr_string)

    try:
        if png_buf:
            sent_msg = await bot.send_photo(
                call.message.chat.id,
                photo=BufferedInputFile(png_buf.getvalue(), filename="aba_khqr.png"),
                caption=initial_cap, reply_markup=kb)
        else:
            sent_msg = await bot.send_message(
                call.message.chat.id, initial_cap, reply_markup=kb,
                link_preview_options=LinkPreviewOptions(is_disabled=False))
    except Exception as e:
        logger.error(f"send QR failed: {e}")
        rk = get_main_reply_kb(uid)
        return await bot.send_message(call.message.chat.id, "❌ Failed to send QR. Try again.", reply_markup=rk)

    _active_user_qrs[uid] = (call.message.chat.id, sent_msg.message_id, payment_id)

    run_bg_task(_live_qr_countdown(
        chat_id=call.message.chat.id,
        msg_id=sent_msg.message_id,
        payment_id=payment_id,
        expires_ts=expires_ts,
        caption_builder=build_cap,
        reply_markup=kb,
    ))

    run_bg_task(poll_payment(
        uid=uid,
        user_snapshot={"id": uid,
                       "first_name": call.from_user.first_name,
                       "username": call.from_user.username},
        chat_id=call.message.chat.id,
        payment_id=payment_id, item_id=item_id, qty=qty,
        msg_id=sent_msg.message_id, total_paid=total,
        item_name=item["name"]))


async def poll_payment(uid, user_snapshot, chat_id, payment_id, item_id, qty, msg_id,
                       total_paid, item_name):
    timeout = time.time() + 600
    consecutive_errors = 0
    start_time = time.time()

    while time.time() < timeout:
        elapsed = time.time() - start_time

        if elapsed < 60:
            interval = 0.5
        elif elapsed < 180:
            interval = 0.2
        else:
            interval = 0.1

        if payment_id in cancelled_payments:
            cancelled_payments.discard(payment_id)
            _active_user_qrs.pop(uid, None)
            return

        if payment_id in _processed_payments:
            _active_user_qrs.pop(uid, None)
            return

        status = await khqr_check_payment(payment_id)

        if not status:
            consecutive_errors += 1
            if consecutive_errors >= 10:
                logger.warning(f"Payment {payment_id}: 10 consecutive check failures")
                await asyncio.sleep(min(2.0, interval * 4))
                continue
        else:
            consecutive_errors = 0

        if status in PAID_STATUSES:
            cancelled_payments.discard(payment_id)
            _active_user_qrs.pop(uid, None)
            await deliver_item(uid, user_snapshot, chat_id, item_id, qty, msg_id,
                               total_paid, item_name, payment_id=payment_id)
            return

        if status in FAILED_STATUSES:
            cancelled_payments.discard(payment_id)
            _active_user_qrs.pop(uid, None)
            try:
                await bot.delete_message(chat_id, msg_id)
            except Exception:
                pass
            rk = get_main_reply_kb(uid)
            if status == "underpaid":
                await bot.send_message(chat_id,
                    "⚠️ Payment received but amount did not match. Please contact admin.",
                    reply_markup=rk)
            elif status in ("cancelled", "canceled"):
                await bot.send_message(
                    chat_id,
                    f"<tg-emoji emoji-id=\"{ICON_PAY_CANCELLED}\">❌</tg-emoji> <b>Payment cancelled.</b>",
                    reply_markup=rk
                )
            elif status == "expired":
                await bot.send_message(
                    chat_id,
                    f"<tg-emoji emoji-id=\"{ICON_QR_EXPIRED}\">⌛</tg-emoji> <b>QR payment expired.</b>",
                    reply_markup=rk
                )
            else:
                await bot.send_message(chat_id, f"⌛ Payment {status}.", reply_markup=rk)
            return

        await asyncio.sleep(interval)

    cancelled_payments.discard(payment_id)
    _active_user_qrs.pop(uid, None)
    try:
        await bot.delete_message(chat_id, msg_id)
    except Exception:
        pass
    rk = get_main_reply_kb(uid)
    await bot.send_message(
        chat_id,
        f"<tg-emoji emoji-id=\"{ICON_QR_EXPIRED}\">⌛</tg-emoji> <b>QR payment expired.</b>",
        reply_markup=rk
    )

# ====================================================================================================
# [ DELIVERY & KEY / LINK FORMATTING ]
# ====================================================================================================

async def deliver_item(uid, user_snapshot, chat_id, item_id, qty, msg_id,
                       total_paid, item_name, payment_id=""):
    if payment_id and not _mark_processed(payment_id):
        logger.warning(f"deliver_item: payment {payment_id} already processed, skipping.")
        return

    _active_user_qrs.pop(uid, None)

    stocks = reserve_stock(item_id, qty)
    rk = get_main_reply_kb(uid)
    if not stocks:
        return await bot.send_message(
            chat_id,
            f"<tg-emoji emoji-id=\"{ICON_STOCK_OUT}\">⚠️</tg-emoji> <b>Stock Out! Please try again later.</b>",
            reply_markup=rk
        )

    _bot_item_obj = get_item(item_id) or {}
    _bot_cat = get_category(_bot_item_obj.get("cat_id")) if _bot_item_obj else None
    _bot_prod_name = _bot_cat["name"] if _bot_cat else ""
    _bot_keys_joined = "\n".join([str(s[1]).strip() for s in stocks if s[2] == 'text'])
    _bot_link = str(_bot_item_obj.get("after_buy_link") or "").strip()
    if not _bot_link and _bot_item_obj.get("post_media") and str(_bot_item_obj.get("post_media")).startswith("text:"):
        _pm_urls = re.findall(r'https?://[^\s<>"]+|t\.me/[^\s<>"]+', str(_bot_item_obj["post_media"])[5:])
        if _pm_urls:
            _bot_link = _pm_urls[0] if _pm_urls[0].startswith("http") else f"https://{_pm_urls[0]}"
    record_order(
        uid, item_id, item_name, qty, total_paid, payment_id=payment_id,
        keys_delivered=_bot_keys_joined, delivery_link=_bot_link, product_name=_bot_prod_name
    )

    file_tasks = []
    key_lines = []
    extracted_urls: List[str] = []

    for s in stocks:
        if s[2] == 'text':
            k_val = str(s[1]).strip()
            found_urls = re.findall(r'https?://[^\s<>"]+|t\.me/[^\s<>"]+', k_val)
            for u in found_urls:
                u_full = u if u.startswith("http") else f"https://{u}"
                if u_full not in extracted_urls:
                    extracted_urls.append(u_full)

            key_lines.append(f"- <code>{k_val}</code>")
        else:
            m_type, m_id = s[1].split(':', 1)
            coro = None
            if m_type == 'photo':
                coro = bot.send_photo(chat_id, m_id, caption="នេះគឺជាឯកសាររបស់អ្នក!")
            elif m_type == 'video':
                coro = bot.send_video(chat_id, m_id, caption="នេះគឺជាឯកសាររបស់អ្នក!")
            elif m_type == 'document':
                coro = bot.send_document(chat_id, m_id, caption="នេះគឺជាឯកសាររបស់អ្នក!")
            if coro is not None:
                file_tasks.append(coro)

    if file_tasks:
        results = await asyncio.gather(*file_tasks, return_exceptions=True)
        for r in results:
            if isinstance(r, Exception):
                logger.warning(f"send file failed: {r}")

    item = get_item(item_id)
    post_media_text = ""
    if item and item.get("post_media"):
        try:
            m_type, content = item["post_media"].split(':', 1)
            senders = {
                'photo': bot.send_photo, 'video': bot.send_video,
                'document': bot.send_document, 'audio': bot.send_audio,
                'voice': bot.send_voice,
            }
            if m_type == 'text':
                post_media_text = content.strip()
                found_urls = re.findall(r'https?://[^\s<>"]+|t\.me/[^\s<>"]+', post_media_text)
                for u in found_urls:
                    u_full = u if u.startswith("http") else f"https://{u}"
                    if u_full not in extracted_urls:
                        extracted_urls.append(u_full)
            elif m_type in senders:
                await senders[m_type](chat_id, content)
        except Exception as e:
            logger.warning(f"post_media failed: {e}")

    link_display = ""
    if extracted_urls:
        link_display = "\n".join([f"- 👉 <a href=\"{u}\">{u}</a>" for u in extracted_urls])
    elif post_media_text:
        link_display = f"- {post_media_text}"
    else:
        link_display = "- <i>(គ្មានលីងបន្ថែមទេ)</i>"

    keys_formatted = "\n".join(key_lines) if key_lines else "- <code>[ឯកសារ File ត្រូវបានផ្ញើជូន]</code>"

    msg = (
        f"<tg-emoji emoji-id=\"{ICON_BUY_SUCCESS}\">✅</tg-emoji> <b>ទំនិញបានជោគជ័យ</b>\n\n"
        f"<tg-emoji emoji-id=\"{ICON_KEY_LIST}\">🔑</tg-emoji> <b>បញ្ជី Key របស់អ្នក [ សរុប {len(stocks)} Key ]</b>\n"
        f"{keys_formatted}\n\n"
        f"<tg-emoji emoji-id=\"{ICON_THANK_YOU}\">🙏</tg-emoji> <b>អរគុណសម្រាប់ការទិញទំនិញ</b> <tg-emoji emoji-id=\"{ICON_THANK_YOU}\">🙏</tg-emoji>\n\n"
        f"<tg-emoji emoji-id=\"{ICON_INSTALL_LINK}\">📲</tg-emoji> <b>ចុចលីងខាងក្រោមដើម្បីដំឡើង</b> <tg-emoji emoji-id=\"{ICON_INSTALL_LINK}\">📲</tg-emoji>\n"
        f"{link_display}"
    )

    try:
        await bot.delete_message(chat_id, msg_id)
    except Exception:
        pass

    link_buttons = []
    if extracted_urls:
        for idx, u in enumerate(extracted_urls, 1):
            btn_title = "ចុចទីនេះដើម្បីដំឡើង" if len(extracted_urls) == 1 else f"ចុចទីនេះដើម្បីដំឡើង {idx}"
            link_buttons.append([IBtn(text=btn_title, url=u, icon_custom_emoji_id=ICON_INSTALL_BTN)])

    continue_shopping_text = (
        f"<tg-emoji emoji-id=\"{ICON_BUY_NOW}\">🛒</tg-emoji> "
        f"<b>អរគុណច្រើនបងដែលជួយគាំទ្រ ទិញឥឡូវនេះ</b>"
    )

    try:
        if link_buttons:
            await bot.send_message(
                chat_id,
                msg,
                reply_markup=InlineKeyboardMarkup(inline_keyboard=link_buttons),
                link_preview_options=LinkPreviewOptions(is_disabled=False)
            )
            await bot.send_message(chat_id, continue_shopping_text, reply_markup=rk)
        else:
            await bot.send_message(
                chat_id,
                msg,
                link_preview_options=LinkPreviewOptions(is_disabled=False)
            )
            await bot.send_message(chat_id, continue_shopping_text, reply_markup=rk)
    except Exception as e:
        logger.error(f"deliver_item send failed: {e}")

    run_bg_task(_send_order_notifications(
        uid, user_snapshot, item_name, total_paid, qty, item_id))


async def _send_order_notifications(uid, user_snapshot, item_name, total_paid, qty, item_id):
    if user_snapshot.get("username"):
        u_user = f"@{user_snapshot['username']}"
    else:
        u_user = user_snapshot.get("first_name") or f"User_{uid}"

    date_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    item = get_item(item_id)
    cat_html = "Product"
    item_html = html.escape(str(item_name))
    if item:
        item_html = format_item_html(item)
        cat = get_category(item.get("cat_id"))
        if cat:
            cat_html = format_cat_html(cat)

    group_msg = (
        f"<tg-emoji emoji-id=\"{ICON_GP_ORDER_NEW}\">🛒</tg-emoji> <b>ORDER NEW</b>\n"
        f"<tg-emoji emoji-id=\"{ICON_GP_PRODUCT}\">📦</tg-emoji> <b>PRODUCT :</b> {cat_html} ({item_html})\n"
        f"<tg-emoji emoji-id=\"{ICON_GP_TOTAL_KEY}\">🔑</tg-emoji> <b>BUY TOTAL KEY :</b> {qty}\n"
        f"<tg-emoji emoji-id=\"{ICON_GP_USERNAME}\">👤</tg-emoji> <b>USER NAME :</b> {u_user}\n"
        f"<tg-emoji emoji-id=\"{ICON_GP_TIME_BUY}\">⏰</tg-emoji> <b>TIME BUY :</b> {date_str}"
    )

    await alert_to_channel(group_msg)

    if not is_item_unlimited(item_id):
        rem_stock = count_stock(item_id)
        if rem_stock <= 3:
            alert = (
                f'<tg-emoji emoji-id="6269366244462301331">📢</tg-emoji> '
                f'<b>ស្តុកជិតអស់ហេីយ!</b>\n'
                f'━━━━━━━━━━━━━━━━━━━━━\n'
                f'ទំនិញ៖ <b>{cat_html}</b>\n'
                f'កញ្ចប់៖ <b>{item_html}</b>\n'
                f'ស្តុកនៅសល់៖ <b>{rem_stock}</b>\n'
                f'━━━━━━━━━━━━━━━━━━━━━\n'
                f'<tg-emoji emoji-id="6181304696041378504">✅</tg-emoji> '
                f'<b>រួចរាល់សម្រាប់ទិញឥឡូវនេះ!</b>\n'
                f'<tg-emoji emoji-id="6071226041454564573">👉</tg-emoji> '
                f'ចុចប៊ូតុងខាងក្រោមដើម្បីទិញ៖'
            )
            if rem_stock == 0:
                alert = alert.replace("ស្តុកជិតអស់ហេីយ", "ស្តុកត្រូវបានលក់អស់ហើយ")
            kb = InlineKeyboardMarkup(inline_keyboard=[[IBtn(
                text="ទិញអីឥឡូវនេះ", callback_data="buy_now_direct",
                style="success", icon_custom_emoji_id="5312361253610475399")]])
            await broadcast_users(alert, kb)


async def broadcast_users(text: str, kb: Optional[InlineKeyboardMarkup] = None):
    users = db_all_users()
    if not users:
        return
    for uid_str in users:
        try:
            await bot.send_message(int(uid_str), text, reply_markup=kb)
            await asyncio.sleep(0.05)
        except TelegramRetryAfter as e:
            await asyncio.sleep(e.retry_after)
        except TelegramForbiddenError:
            pass
        except Exception:
            pass


@dp.callback_query(F.data == "buy_now_direct")
@auto_answer()
async def buy_now_direct_btn(call: CallbackQuery):
    if get_setting("maintenance", "0") == "1" and not is_admin_user(call.from_user.id):
        return await bot.send_message(call.message.chat.id, "Bot Update សូមរងចាំ")

    await cancel_and_delete_user_qr(call.from_user.id)
    await send_categories(call)

# ====================================================================================================
# [ ADMIN PANEL ]
# ====================================================================================================

@dp.message(F.text == "Admin Panel")
async def open_admin(msg: Message):
    if not is_admin_user(msg.from_user.id):
        return
    await cancel_and_delete_user_qr(msg.from_user.id)
    await msg.answer(ADMIN_PANEL_TEXT, reply_markup=admin_main_kb())


@dp.callback_query(F.data == "back_admin")
@auto_answer()
async def back_to_admin(call: CallbackQuery, state: FSMContext):
    await state.clear()
    await cancel_and_delete_user_qr(call.from_user.id)
    await safe_edit_or_send(call, ADMIN_PANEL_TEXT, admin_main_kb())

# ====================================================================================================
# [ ⚙️ SETUP GROUP SYSTEM ]
# ====================================================================================================

@dp.callback_query(F.data == "adm_setup_group")
@auto_answer()
async def adm_setup_group_menu(call: CallbackQuery, state: FSMContext):
    await state.clear()
    gp_id = get_setting("order_group_id")
    gp_display = f"<code>{gp_id}</code>" if gp_id else "<i>(មិនទាន់កំណត់)</i>"
    text = (
        f"<tg-emoji emoji-id=\"{ICON_SETUP_GROUP}\">⚙️</tg-emoji> <b>SETUP GROUP NOTIFICATION</b>\n"
        f"━━━━━━━━━━━━━━━━━━━\n"
        f"📌 Group ID បច្ចុប្បន្ន៖ {gp_display}\n\n"
        f"សូមជ្រើសរើសជម្រើសខាងក្រោម៖"
    )
    await safe_edit_or_send(call, text, setup_group_kb())


@dp.callback_query(F.data == "adm_add_group")
@auto_answer()
async def adm_add_group_prompt(call: CallbackQuery, state: FSMContext):
    text = (
        f"<tg-emoji emoji-id=\"{ICON_ADD_GROUP}\">➕</tg-emoji> <b>Add Group ID:</b>\n\n"
        f"👉 សូមផ្ញើ <b>Group ID</b> ឬ <b>Channel ID</b> (ឧ. <code>-1002345678901</code>)៖"
    )
    await safe_edit_or_send(call, text, cancel_inline())
    await state.set_state(AdminGroup.add_id)


@dp.message(AdminGroup.add_id)
async def adm_add_group_save(msg: Message, state: FSMContext):
    val = (msg.text or "").strip()

    if not val.startswith("-100"):
        if val.startswith("-"):
            val = f"-100{val[1:]}"
        else:
            val = f"-100{val}"

    try:
        gid = int(val)
        data_db = _load_db()
        data_db["settings"]["order_group_id"] = str(gid)
        data_db["settings"]["order_groups"] = [str(gid)]
        _save_db(data_db)
        await state.clear()
        await msg.answer(
            f"✅ បានកំណត់ Group ID: <code>{gid}</code> ដោយជោគជ័យ!\n\n"
            f"<i>រាល់ពេលមានការបញ្ជាទិញជោគជ័យ បតនឹងផ្ញើសារចូល Group នេះភ្លាមៗ។</i>"
        )
    except ValueError:
        await msg.answer("❌ Invalid Group ID! សូមបញ្ចូលលេខសម្គាល់ Group ជាលេខត្រឹមត្រូវ (ឧ. -100xxxxxxxxxx)៖", reply_markup=cancel_inline())


@dp.callback_query(F.data == "adm_del_group")
@auto_answer("✅ បានលុប Group ID រួចរាល់!", alert=True)
async def adm_del_group_handler(call: CallbackQuery):
    data_db = _load_db()
    data_db["settings"]["order_group_id"] = ""
    data_db["settings"]["order_groups"] = []
    _save_db(data_db)
    text = (
        f"<tg-emoji emoji-id=\"{ICON_SETUP_GROUP}\">⚙️</tg-emoji> <b>SETUP GROUP NOTIFICATION</b>\n"
        f"━━━━━━━━━━━━━━━━━━━\n"
        f"📌 Group ID បច្ចុប្បន្ន៖ <i>(មិនទាន់កំណត់)</i>\n\n"
        f"សូមជ្រើសរើសជម្រើសខាងក្រោម៖"
    )
    await safe_edit_or_send(call, text, setup_group_kb())


@dp.callback_query(F.data == "adm_view_group")
@auto_answer()
async def adm_view_group_handler(call: CallbackQuery):
    gp_id = get_setting("order_group_id")
    gp_display = f"<code>{gp_id}</code>" if gp_id else "<i>(មិនទាន់មាន Group ID នៅឡើយទេ)</i>"
    text = (
        f"<tg-emoji emoji-id=\"{ICON_VIEW_GROUP}\">🆔</tg-emoji> <b>CURRENT GROUP ID</b>\n"
        f"━━━━━━━━━━━━━━━━━━━\n"
        f"📢 Group ID ទទួល Order: {gp_display}\n"
    )
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [IBtn(text="Back", callback_data="adm_setup_group", style="primary",
              icon_custom_emoji_id=ICON_BACK)]
    ])
    await safe_edit_or_send(call, text, kb)

# ----- VIEW STOCK -----

@dp.callback_query(F.data == "adm_view_stock")
@auto_answer()
async def view_stock_cmd(call: CallbackQuery):
    cats = get_categories()
    if not cats:
        return await bot.send_message(call.message.chat.id, "No products yet!")

    kb_rows = []
    for cat in cats:
        for i in get_items(cat[0]):
            cnt_display = "Unlimited" if is_item_unlimited(i["id"]) else str(count_stock(i["id"]))
            p_normal = float(i.get("price", 0.0))
            p_res = float(i.get("reseller_price", p_normal))
            kb_rows.append([IBtn(
                text=f"{cat[1]} | {i['name']} (${p_normal:.2f}/R:${p_res:.2f}) : {cnt_display}",
                callback_data=f"viewkey_{i['id']}",
                style="success" if is_item_unlimited(i["id"]) else "danger",
                icon_custom_emoji_id=ICON_ADD_PLAN)])

    kb_rows.append([IBtn(text="Back", callback_data="back_admin",
                         style="primary", icon_custom_emoji_id=ICON_BACK)])

    text = "📊 <b>VIEW STOCK</b>\n━━━━━━━━━━━━━━━━━━━\n<i>Tap a plan below to see its keys</i>"
    mk = InlineKeyboardMarkup(inline_keyboard=kb_rows)
    await safe_edit_or_send(call, text, mk)

# ----- MANAGE PRODUCTS -----

@dp.callback_query(F.data == "adm_manage_products")
@auto_answer()
async def adm_products(call: CallbackQuery):
    await safe_edit_or_send(call, MANAGE_PRODUCTS_TEXT, manage_products_kb())


def extract_emoji(msg: Message):
    if msg.entities:
        for ent in msg.entities:
            if ent.type == "custom_emoji":
                return ent.custom_emoji_id
    text = (msg.text or "").strip()
    if not text:
        return None
    if text.isdigit() and len(text) >= 5:
        return text
    if len(text) <= 20:
        return text
    return None


@dp.callback_query(F.data == "adm_add_cat")
@auto_answer()
async def adm_add_cat_1(call: CallbackQuery, state: FSMContext):
    text = (
        "📝 <b>បង្កើតផលិតផលថ្មី</b>\n\n"
        "សូមផ្ញើ <b>ឈ្មោះផលិតផល</b> ដោយអាចដាក់ <b>Emoji Premium</b> ឬ <b>Emoji / ID</b> ចូលគ្នាបានភ្លាមៗ (ដាក់ប៉ុន្មានក៏បាន)៖\n"
        "<i>ឧ. ✨ VYRTX iOS 🔥 ឬ 5904258298764334001 VYRTX iOS</i>"
    )
    await safe_edit_or_send(call, text, cancel_inline())
    await state.set_state(AdminAddCat.name)


@dp.message(AdminAddCat.name)
async def adm_add_cat_2(msg: Message, state: FSMContext):
    if not msg.text or not msg.text.strip():
        return await msg.answer("❌ សូមផ្ញើឈ្មោះផលិតផលជាអក្សរ ឬ Emoji!", reply_markup=cancel_inline())
    plain_name, html_name, icon_id = parse_name_with_emojis(msg)
    add_category(plain_name, icon_id, name_html=html_name)
    await msg.answer(f"✅ <b>បង្កើតផលិតផលជោគជ័យ!</b>\n\n📌 ឈ្មោះ៖ <b>{html_name}</b>")
    await state.clear()


# ----- EDIT PRODUCT NAME (កែឈ្មោះផលិតផល) -----

@dp.callback_query(F.data == "adm_edit_cat_name")
@auto_answer()
async def adm_edit_cat_name_pick(call: CallbackQuery):
    cats = get_categories()
    if not cats:
        return await bot.send_message(call.message.chat.id, "❌ មិនទាន់មានផលិតផលនៅឡើយទេ!")
    kb = [[IBtn(text=c[1], callback_data=f"edtcat_{c[0]}", style="primary",
                icon_custom_emoji_id=c[2])] for c in cats]
    kb.append([IBtn(text=t("back"), callback_data="adm_manage_products",
                    style="primary", icon_custom_emoji_id=ICON_BACK)])
    await safe_edit_or_send(call, "✏️ <b>ជ្រើសរើសផលិតផលដែលអ្នកចង់កែឈ្មោះ៖</b>",
                             InlineKeyboardMarkup(inline_keyboard=kb))


@dp.callback_query(F.data.startswith("edtcat_"))
@auto_answer()
async def adm_edit_cat_name_prompt(call: CallbackQuery, state: FSMContext):
    try:
        cat_id = int(call.data.split("_")[1])
    except (ValueError, IndexError):
        return
    cat = get_category(cat_id)
    if not cat:
        return
    await state.update_data(cat_id=cat_id)
    text = (
        f"📌 ឈ្មោះផលិតផលបច្ចុប្បន្ន៖ <b>{format_cat_html(cat)}</b>\n\n"
        f"👉 សូមផ្ញើ <b>ឈ្មោះផលិតផលថ្មី</b> (អាចដាក់ Emoji Premium / ID ចូលគ្នាប៉ុន្មានក៏បាន)៖"
    )
    await safe_edit_or_send(call, text, cancel_inline())
    await state.set_state(AdminEditCatName.name)


@dp.message(AdminEditCatName.name)
async def adm_edit_cat_name_save(msg: Message, state: FSMContext):
    if not msg.text or not msg.text.strip():
        return await msg.answer("❌ សូមផ្ញើឈ្មោះផលិតផលថ្មីជាអក្សរ ឬ Emoji!", reply_markup=cancel_inline())
    data = await state.get_data()
    cat_id = data.get("cat_id")
    plain_name, html_name, icon_id = parse_name_with_emojis(msg)
    update_category_name(cat_id, plain_name, icon=icon_id, name_html=html_name)
    await state.clear()
    await msg.answer(f"✅ <b>កែឈ្មោះផលិតផលជោគជ័យ!</b>\n\n📌 ឈ្មោះថ្មី៖ <b>{html_name}</b>")


# ----- EDIT PLAN / DURATION NAME (កែឈ្មោះរយៈពេល) -----

@dp.callback_query(F.data == "adm_edit_item_name")
@auto_answer()
async def adm_edit_item_name_pick(call: CallbackQuery):
    items = get_all_items()
    if not items:
        return await bot.send_message(call.message.chat.id, "❌ មិនទាន់មានរយៈពេល (Plan) នៅឡើយទេ!")
    kb = []
    for i in items:
        cat = get_category(i.get("cat_id"))
        cat_label = cat["name"] if cat else "?"
        kb.append([IBtn(
            text=f"{cat_label} | {i['name']}",
            callback_data=f"edtitem_{i['id']}",
            style="primary",
            icon_custom_emoji_id=i.get("icon") or ICON_ADD_PLAN
        )])
    kb.append([IBtn(text=t("back"), callback_data="adm_manage_products",
                    style="primary", icon_custom_emoji_id=ICON_BACK)])
    await safe_edit_or_send(call, "✏️ <b>ជ្រើសរើសរយៈពេល (Plan) ដែលអ្នកចង់កែឈ្មោះ៖</b>",
                             InlineKeyboardMarkup(inline_keyboard=kb))


@dp.callback_query(F.data.startswith("edtitem_"))
@auto_answer()
async def adm_edit_item_name_prompt(call: CallbackQuery, state: FSMContext):
    try:
        item_id = int(call.data.split("_")[1])
    except (ValueError, IndexError):
        return
    item = get_item(item_id)
    if not item:
        return
    cat = get_category(item.get("cat_id"))
    await state.update_data(item_id=item_id)
    text = (
        f"📦 ផលិតផល៖ <b>{format_cat_html(cat)}</b>\n"
        f"📌 រយៈពេលបច្ចុប្បន្ន៖ <b>{format_item_html(item)}</b>\n\n"
        f"👉 សូមផ្ញើ <b>ឈ្មោះរយៈពេលថ្មី</b> (អាចដាក់ Emoji Premium / ID ចូលគ្នាប៉ុន្មានក៏បាន)៖"
    )
    await safe_edit_or_send(call, text, cancel_inline())
    await state.set_state(AdminEditItemName.name)


@dp.message(AdminEditItemName.name)
async def adm_edit_item_name_save(msg: Message, state: FSMContext):
    if not msg.text or not msg.text.strip():
        return await msg.answer("❌ សូមផ្ញើឈ្មោះរយៈពេលថ្មីជាអក្សរ ឬ Emoji!", reply_markup=cancel_inline())
    data = await state.get_data()
    item_id = data.get("item_id")
    plain_name, html_name, icon_id = parse_name_with_emojis(msg)
    update_item_name(item_id, plain_name, name_html=html_name, icon=icon_id, update_icon=bool(icon_id))
    await state.clear()
    await msg.answer(f"✅ <b>កែឈ្មោះរយៈពេលជោគជ័យ!</b>\n\n📌 រយៈពេលថ្មី៖ <b>{html_name}</b>")


@dp.callback_query(F.data == "adm_del_cat")
@auto_answer()
async def adm_del_cat(call: CallbackQuery):
    cats = get_categories()
    kb = [[IBtn(text=c[1], callback_data=f"docdelcat_{c[0]}", style="primary")] for c in cats]
    kb.append([IBtn(text="Back", callback_data="adm_manage_products",
                    style="primary", icon_custom_emoji_id=ICON_BACK)])
    await safe_edit_or_send(call, "Select product to delete:",
                             InlineKeyboardMarkup(inline_keyboard=kb))


@dp.callback_query(F.data.startswith("docdelcat_"))
@auto_answer("✅ Deleted!", alert=True)
async def doc_del_cat(call: CallbackQuery):
    try:
        del_category(int(call.data.split("_")[1]))
    except (ValueError, IndexError):
        return
    try:
        await call.message.delete()
    except Exception:
        pass
    await bot.send_message(call.message.chat.id, MANAGE_PRODUCTS_TEXT,
                           reply_markup=manage_products_kb())


@dp.callback_query(F.data == "adm_add_item")
@auto_answer()
async def adm_add_item_1(call: CallbackQuery, state: FSMContext):
    cats = get_categories()
    if not cats:
        return await bot.send_message(call.message.chat.id, "Create a Product first!")
    kb = [[IBtn(text=c[1], callback_data=f"setcat_{c[0]}", style="primary")] for c in cats]
    kb.append([IBtn(text="Back", callback_data="adm_manage_products",
                    style="primary", icon_custom_emoji_id=ICON_BACK)])
    await safe_edit_or_send(call, "📂 Select Product:",
                             InlineKeyboardMarkup(inline_keyboard=kb))


@dp.callback_query(F.data.startswith("setcat_"))
@auto_answer()
async def adm_add_item_2(call: CallbackQuery, state: FSMContext):
    try:
        await state.update_data(cat_id=int(call.data.split("_")[1]))
    except (ValueError, IndexError):
        return
    await safe_edit_or_send(call, "📝 Enter Plan Name:", cancel_inline())
    await state.set_state(AdminAddItem.name)


@dp.message(AdminAddItem.name)
async def adm_add_item_3(msg: Message, state: FSMContext):
    if not msg.text or not msg.text.strip():
        return await msg.answer("❌ Please send text name.", reply_markup=cancel_inline())
    plain_name, html_name, icon_id = parse_name_with_emojis(msg)
    await state.update_data(name=plain_name, name_html=html_name, inline_icon=icon_id)
    await msg.answer("💵 Enter regular price (e.g. 5.5):", reply_markup=cancel_inline())
    await state.set_state(AdminAddItem.price)


@dp.message(AdminAddItem.price)
async def adm_add_item_4(msg: Message, state: FSMContext):
    try:
        await state.update_data(price=float((msg.text or "").strip().replace("$", "")))
        await msg.answer("🏷 Enter Reseller price (e.g. 4.0):", reply_markup=cancel_inline())
        await state.set_state(AdminAddItem.reseller_price)
    except Exception:
        await msg.answer("❌ Invalid number! Enter a valid price (e.g. 5.5):", reply_markup=cancel_inline())


@dp.message(AdminAddItem.reseller_price)
async def adm_add_item_5(msg: Message, state: FSMContext):
    try:
        res_price = float((msg.text or "").strip().replace("$", ""))
        await state.update_data(reseller_price=res_price)
        d = await state.get_data()
        if d.get("inline_icon"):
            add_item(d['cat_id'], d['name'], d['price'], res_price,
                     d['inline_icon'], name_html=d.get('name_html'))
            await msg.answer(f"✅ Plan added successfully!\n\n📌 Plan: <b>{d.get('name_html') or d['name']}</b>")
            await state.clear()
            return
        await msg.answer("✨ Send Premium Emoji, Regular Emoji, or ID for this Plan:",
                         reply_markup=cancel_inline())
        await state.set_state(AdminAddItem.icon)
    except Exception:
        await msg.answer("❌ Invalid number! Enter a valid reseller price (e.g. 4.0):", reply_markup=cancel_inline())


@dp.message(AdminAddItem.icon)
async def adm_add_item_6(msg: Message, state: FSMContext):
    icon_id = extract_emoji(msg)
    if not icon_id:
        return await msg.answer(
            "❌ Invalid! Send a Premium Emoji, Regular Emoji, or its ID number (max 20 chars):",
            reply_markup=cancel_inline())
    d = await state.get_data()
    add_item(d['cat_id'], d['name'], d['price'], d['reseller_price'],
             icon_id, name_html=d.get('name_html'))
    await msg.answer("✅ Plan added successfully!")
    await state.clear()

# ====================================================================================================
# [ EDIT PRICE PLAN FLOW ]
# ====================================================================================================

@dp.callback_query(F.data == "adm_edit_item_price")
@auto_answer()
async def adm_edit_price_pick(call: CallbackQuery):
    items = get_all_items()
    if not items:
        return await bot.send_message(call.message.chat.id, "No plans yet!")
    kb = []
    for i in items:
        p_norm = float(i.get("price", 0.0))
        p_res = float(i.get("reseller_price", p_norm))
        kb.append([IBtn(text=f"{i['name']} (${p_norm:.2f} / R:${p_res:.2f})",
                        callback_data=f"edtp_{i['id']}", style="primary",
                        icon_custom_emoji_id=ICON_ADD_PLAN)])
    kb.append([IBtn(text="Back", callback_data="adm_manage_products",
                    style="primary", icon_custom_emoji_id=ICON_BACK)])
    await safe_edit_or_send(call, "✏️ <b>ជ្រើសរើស Plan ដែលអ្នកចង់កែប្រែតម្លៃ៖</b>",
                             InlineKeyboardMarkup(inline_keyboard=kb))


@dp.callback_query(F.data.startswith("edtp_"))
@auto_answer()
async def adm_edit_price_enter_norm(call: CallbackQuery, state: FSMContext):
    try:
        item_id = int(call.data.split("_")[1])
    except (ValueError, IndexError):
        return
    item = get_item(item_id)
    if not item:
        return
    await state.update_data(item_id=item_id)
    p_norm = float(item.get("price", 0.0))
    p_res = float(item.get("reseller_price", p_norm))
    text = (
        f"📌 Plan: <b>{format_item_html(item)}</b>\n"
        f"💵 តម្លៃធម្មតាបច្ចុប្បន្ន: <b>${p_norm:.2f}</b>\n"
        f"🏷 តម្លៃ Reseller បច្ចុប្បន្ន: <b>${p_res:.2f}</b>\n\n"
        f"👉 <b>សូមបញ្ចូលតម្លៃធម្មតាថ្មី ($) (ឧ. 5.5):</b>"
    )
    await safe_edit_or_send(call, text, cancel_inline())
    await state.set_state(AdminEditItemPrice.price)


@dp.message(AdminEditItemPrice.price)
async def adm_edit_price_enter_res(msg: Message, state: FSMContext):
    try:
        val = float((msg.text or "").strip().replace("$", ""))
        if val < 0:
            raise ValueError
        await state.update_data(price=val)
        await msg.answer("🏷 <b>សូមបញ្ចូលតម្លៃ Reseller ថ្មី ($) (ឧ. 4.0):</b>", reply_markup=cancel_inline())
        await state.set_state(AdminEditItemPrice.reseller_price)
    except Exception:
        await msg.answer("❌ សូមបញ្ចូលតម្លៃជាលេខត្រឹមត្រូវ (ឧ. 5.5):", reply_markup=cancel_inline())


@dp.message(AdminEditItemPrice.reseller_price)
async def adm_edit_price_save(msg: Message, state: FSMContext):
    try:
        res_val = float((msg.text or "").strip().replace("$", ""))
        if res_val < 0:
            raise ValueError
        data = await state.get_data()
        item_id = data["item_id"]
        norm_val = data["price"]
        update_item_prices(item_id, norm_val, res_val)
        item = get_item(item_id)
        plan_name = format_item_html(item) if item else f"ID {item_id}"
        await state.clear()
        await msg.answer(
            f"✅ <b>កែប្រែតម្លៃជោគជ័យ!</b>\n\n"
            f"📌 Plan: <b>{plan_name}</b>\n"
            f"💵 តម្លៃធម្មតាថ្មី: <b>${norm_val:.2f}</b>\n"
            f"🏷 តម្លៃ Reseller ថ្មី: <b>${res_val:.2f}</b>"
        )
    except Exception:
        await msg.answer("❌ សូមបញ្ចូលតម្លៃជាលេខត្រឹមត្រូវ (ឧ. 4.0):", reply_markup=cancel_inline())


@dp.callback_query(F.data == "adm_del_item")
@auto_answer()
async def adm_del_item(call: CallbackQuery):
    items = get_all_items()
    kb = [[IBtn(text=i["name"], callback_data=f"docdelitem_{i['id']}", style="primary")] for i in items]
    kb.append([IBtn(text="Back", callback_data="adm_manage_products",
                    style="primary", icon_custom_emoji_id=ICON_BACK)])
    await safe_edit_or_send(call, "Select plan to delete:",
                             InlineKeyboardMarkup(inline_keyboard=kb))


@dp.callback_query(F.data.startswith("docdelitem_"))
@auto_answer("✅ Deleted!", alert=True)
async def doc_del_item(call: CallbackQuery):
    try:
        del_item(int(call.data.split("_")[1]))
    except (ValueError, IndexError):
        return
    try:
        await call.message.delete()
    except Exception:
        pass
    await bot.send_message(call.message.chat.id, MANAGE_PRODUCTS_TEXT,
                           reply_markup=manage_products_kb())


@dp.callback_query(F.data == "adm_add_cat_media")
@auto_answer()
async def set_cat_media(call: CallbackQuery):
    cats = get_categories()
    kb = [[IBtn(text=c[1], callback_data=f"setcatmd_{c[0]}", style="primary")] for c in cats]
    kb.append([IBtn(text="Back", callback_data="adm_manage_products",
                    style="primary", icon_custom_emoji_id=ICON_BACK)])
    await safe_edit_or_send(call, "Select Product to add Picture/Video:",
                             InlineKeyboardMarkup(inline_keyboard=kb))


@dp.callback_query(F.data.startswith("setcatmd_"))
@auto_answer()
async def set_cat_media2(call: CallbackQuery, state: FSMContext):
    try:
        await state.update_data(cat_id=int(call.data.split("_")[1]))
    except (ValueError, IndexError):
        return
    await safe_edit_or_send(call, "Send a Picture or Video:", cancel_inline())
    await state.set_state(AdminCatMedia.media)


@dp.message(AdminCatMedia.media)
async def set_cat_media3(msg: Message, state: FSMContext):
    cat_id = (await state.get_data()).get('cat_id')
    if msg.photo:
        val = f"photo:{msg.photo[-1].file_id}"
    elif msg.video:
        val = f"video:{msg.video.file_id}"
    else:
        return await msg.answer("❌ Only Picture or Video allowed!", reply_markup=cancel_inline())
    set_category_media(cat_id, val)
    await msg.answer("✅ Saved!")
    await state.clear()


@dp.callback_query(F.data == "adm_del_cat_media")
@auto_answer()
async def del_cat_media(call: CallbackQuery):
    cats = get_categories()
    kb = [[IBtn(text=c[1], callback_data=f"delcatmd_{c[0]}", style="primary")] for c in cats]
    kb.append([IBtn(text="Back", callback_data="adm_manage_products",
                    style="primary", icon_custom_emoji_id=ICON_BACK)])
    await safe_edit_or_send(call, "Select Product to delete Picture/Video:",
                             InlineKeyboardMarkup(inline_keyboard=kb))


@dp.callback_query(F.data.startswith("delcatmd_"))
@auto_answer("✅ Deleted!", alert=True)
async def del_cat_media2(call: CallbackQuery):
    try:
        set_category_media(int(call.data.split("_")[1]), None)
    except (ValueError, IndexError):
        return
    try:
        await call.message.delete()
    except Exception:
        pass
    await bot.send_message(call.message.chat.id, MANAGE_PRODUCTS_TEXT,
                           reply_markup=manage_products_kb())


@dp.callback_query(F.data == "adm_add_post_media")
@auto_answer()
async def set_post_media(call: CallbackQuery):
    items = get_all_items()
    kb = [[IBtn(text=i["name"], callback_data=f"setpostmd_{i['id']}", style="primary")] for i in items]
    kb.append([IBtn(text="Back", callback_data="adm_manage_products",
                    style="primary", icon_custom_emoji_id=ICON_BACK)])
    await safe_edit_or_send(call, "Select Plan to add File/Link (sent after purchase):",
                             InlineKeyboardMarkup(inline_keyboard=kb))


@dp.callback_query(F.data.startswith("setpostmd_"))
@auto_answer()
async def set_post_media2(call: CallbackQuery, state: FSMContext):
    try:
        await state.update_data(item_id=int(call.data.split("_")[1]))
    except (ValueError, IndexError):
        return
    await safe_edit_or_send(call, "Send Video/Picture/File/Text/Voice:", cancel_inline())
    await state.set_state(AdminPostMedia.media)


@dp.message(AdminPostMedia.media)
async def set_post_media3(msg: Message, state: FSMContext):
    item_id = (await state.get_data()).get('item_id')
    if msg.photo:
        val = f"photo:{msg.photo[-1].file_id}"
    elif msg.video:
        val = f"video:{msg.video.file_id}"
    elif msg.document:
        val = f"document:{msg.document.file_id}"
    elif msg.audio:
        val = f"audio:{msg.audio.file_id}"
    elif msg.voice:
        val = f"voice:{msg.voice.file_id}"
    else:
        val = f"text:{msg.html_text or ''}"
    set_item_post_media(item_id, val)
    await msg.answer("✅ Saved!")
    await state.clear()


@dp.callback_query(F.data == "adm_del_post_media")
@auto_answer()
async def del_post_media(call: CallbackQuery):
    items = get_all_items()
    kb = [[IBtn(text=i["name"], callback_data=f"delpostmd_{i['id']}", style="primary")] for i in items]
    kb.append([IBtn(text="Back", callback_data="adm_manage_products",
                    style="primary", icon_custom_emoji_id=ICON_BACK)])
    await safe_edit_or_send(call, "Select Plan to delete File/Link:",
                             InlineKeyboardMarkup(inline_keyboard=kb))


@dp.callback_query(F.data.startswith("delpostmd_"))
@auto_answer("✅ Deleted!", alert=True)
async def del_post_media2(call: CallbackQuery):
    try:
        set_item_post_media(int(call.data.split("_")[1]), None)
    except (ValueError, IndexError):
        return
    try:
        await call.message.delete()
    except Exception:
        pass
    await bot.send_message(call.message.chat.id, MANAGE_PRODUCTS_TEXT,
                           reply_markup=manage_products_kb())

# ====================================================================================================
# [ STOCK SYSTEM ]
# ====================================================================================================

@dp.callback_query(F.data == "adm_manage_stock")
@auto_answer()
async def adm_manage_stock(call: CallbackQuery):
    cats = get_categories()
    if not cats:
        return await bot.send_message(call.message.chat.id, "No products yet!")

    kb = []
    for c in cats:
        items = get_items(c[0])
        plan_names = ", ".join([i["name"] for i in items]) if items else "No plans"
        kb.append([IBtn(text=f"{c[1]}: {plan_names}", callback_data=f"stkcat_{c[0]}",
                        style="primary", icon_custom_emoji_id=ICON_ADD_PLAN)])

    kb.append([IBtn(text="Back", callback_data="back_admin",
                    style="primary", icon_custom_emoji_id=ICON_BACK)])
    
    text = (
        f"<tg-emoji emoji-id=\"{ICON_STOCK_PLAN}\">📦</tg-emoji> <b>STOCK PLAN</b>\n\n"
        f"Select a product :"
    )
    await safe_edit_or_send(call, text, InlineKeyboardMarkup(inline_keyboard=kb))


@dp.callback_query(F.data.startswith("stkcat_"))
@auto_answer()
async def stk_plan_pick(call: CallbackQuery):
    try:
        cat_id = int(call.data.split("_")[1])
    except (ValueError, IndexError):
        return
    cat = get_category(cat_id)
    if not cat:
        return
    items = get_items(cat_id)
    if not items:
        return await bot.send_message(call.message.chat.id, "No plans in this product!")

    kb = [[IBtn(text=i["name"], callback_data=f"stkopt_{i['id']}",
                style="primary", icon_custom_emoji_id=ICON_ADD_PLAN)] for i in items]
    kb.append([IBtn(text="Back", callback_data="adm_manage_stock",
                    style="primary", icon_custom_emoji_id=ICON_BACK)])
    await safe_edit_or_send(call, f"📂 <b>{format_cat_html(cat)}</b>\n\nSelect a Plan:",
                             InlineKeyboardMarkup(inline_keyboard=kb))


@dp.callback_query(F.data.startswith("stkopt_"))
@auto_answer()
async def stk_options(call: CallbackQuery):
    try:
        item_id = int(call.data.split("_")[1])
    except (ValueError, IndexError):
        return
    item = get_item(item_id)
    if not item:
        return
    cat = get_category(item["cat_id"])
    cat_name = format_cat_html(cat) if cat else "?"
    is_unlim = is_item_unlimited(item_id)
    stock_display = "Unlimited" if is_unlim else str(count_stock(item_id))

    kb_rows = [
        [IBtn(text="Add Stock", callback_data=f"addstk_{item_id}", style="primary",
              icon_custom_emoji_id=ICON_ADD_FILE_LINK),
         IBtn(text="View Key", callback_data=f"viewkey_{item_id}", style="primary",
              icon_custom_emoji_id=ICON_ADD_PLAN)]
    ]
    if is_unlim:
        kb_rows.append([IBtn(text="🗑 លុបស្តុក Unlimited", callback_data=f"delunlim_{item_id}",
                             style="danger", icon_custom_emoji_id=ICON_DELETE_PRODUCT)])
    kb_rows.append([IBtn(text="Back", callback_data=f"stkcat_{item['cat_id']}",
                         style="primary", icon_custom_emoji_id=ICON_BACK)])
    kb = InlineKeyboardMarkup(inline_keyboard=kb_rows)

    p_norm = float(item.get("price", 0.0))
    p_res = float(item.get("reseller_price", p_norm))

    text = (
        f'<tg-emoji emoji-id="{ICON_STOCK_PLAN}">📦</tg-emoji><b>STOCK PLAN</b>\n'
        f'━━━━━━━━━━━━━━━━━━━\n'
        f'<tg-emoji emoji-id="{ICON_STK_PRODUCT}">🏷</tg-emoji> Product: <b>{cat_name}</b>\n'
        f'<tg-emoji emoji-id="{ICON_STK_PLAN}">📌</tg-emoji> Plan: <b>{format_item_html(item)}</b>\n'
        f'<tg-emoji emoji-id="{ICON_STK_PRICE}">💵</tg-emoji> Price: <b>${p_norm:.2f}</b> | '
        f'<tg-emoji emoji-id="{ICON_STK_RESELLER}">🏷</tg-emoji> Reseller: <b>${p_res:.2f}</b>\n'
        f'<tg-emoji emoji-id="{ICON_STK_STOCK}">📊</tg-emoji> Available Stock: <b>{stock_display}</b>\n'
        f'━━━━━━━━━━━━━━━━━━━'
    )
    await safe_edit_or_send(call, text, kb)


@dp.callback_query(F.data.startswith("delunlim_"))
@auto_answer("✅ បានលុបស្តុក Unlimited រួចរាល់!", alert=True)
async def del_unlimited_stock_handler(call: CallbackQuery):
    try:
        item_id = int(call.data.split("_")[1])
    except (ValueError, IndexError):
        return
    clear_unlimited_stock(item_id)
    call.data = f"stkopt_{item_id}"
    await stk_options(call)


@dp.callback_query(F.data.startswith("addstk_"))
@auto_answer()
async def add_stock_choose_mode(call: CallbackQuery, state: FSMContext):
    try:
        item_id = int(call.data.split("_")[1])
    except (ValueError, IndexError):
        return
    item = get_item(item_id)
    if not item:
        return
    await state.clear()
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [IBtn(text="📦 ស្តុកធម្មតា", callback_data=f"addstkmode_normal_{item_id}", style="primary"),
         IBtn(text="♾️ Unlimited", callback_data=f"addstkmode_unlimited_{item_id}", style="success")],
        [IBtn(text="Back", callback_data=f"stkopt_{item_id}", style="danger",
              icon_custom_emoji_id=ICON_BACK)]
    ])
    text = (
        f'<tg-emoji emoji-id="{ICON_STOCK_PLAN}">📦</tg-emoji> <b>ជ្រើសរើសប្រភេទស្តុក</b>\n'
        f'━━━━━━━━━━━━━━━━━━━\n'
        f'📌 Plan: <b>{format_item_html(item)}</b>\n\n'
        f'• <b>ស្តុកធម្មតា</b> : លក់មួយកាត់មួយ (តាមចំនួន Key)\n'
        f'• <b>Unlimited</b> : អេតតែ 1 ជាប់រហូត មិនចេះអស់ (លោតស្តុក Unlimited)'
    )
    await safe_edit_or_send(call, text, kb)


@dp.callback_query(F.data.startswith("addstkmode_"))
@auto_answer()
async def add_stock_start(call: CallbackQuery, state: FSMContext):
    parts = call.data.split("_")
    try:
        mode = parts[1]
        item_id = int(parts[2])
    except (ValueError, IndexError):
        return
    await state.update_data(item_id=item_id, mode=mode)
    if mode == "unlimited":
        text = (
            "♾️ <b>សូមផ្ញើស្តុក Unlimited ឥឡូវនេះ (តែ 1 ប៉ុណ្ណោះ)</b>\n"
            "(files / video / picture / link / text)\n\n"
            "<i>ស្តុកនេះនឹងជាប់តែមួយរហូត ហើយបង្ហាញជា Unlimited</i>"
        )
    else:
        text = (
            "📥 <b>សូមផ្ញើស្តុកធម្មតាឥឡូវនេះ</b>\n"
            "(as files / video / picture / link / text)\n\n"
            "<i>If text: one key per line</i>"
        )
    await safe_edit_or_send(call, text, cancel_inline())
    await state.set_state(AdminAddStock.keys)


@dp.message(AdminAddStock.keys)
async def add_stock_save(msg: Message, state: FSMContext):
    data = await state.get_data()
    item_id = data.get('item_id')
    mode = data.get('mode', 'normal')
    if not item_id:
        await state.clear()
        return
    await state.clear()

    rows: List[Tuple[str, str]] = []
    sample_keys = []

    if msg.photo:
        rows.append((f"photo:{msg.photo[-1].file_id}", 'file'))
        sample_keys.append("(photo file)")
    elif msg.video:
        rows.append((f"video:{msg.video.file_id}", 'file'))
        sample_keys.append("(video file)")
    elif msg.document:
        rows.append((f"document:{msg.document.file_id}", 'file'))
        sample_keys.append("(document file)")
    elif msg.text:
        if mode == "unlimited":
            k = msg.text.strip()
            if k:
                rows.append((k, 'text'))
                sample_keys.append(k)
        else:
            lines = [L.strip() for L in msg.text.split('\n') if L.strip()]
            for k in lines:
                rows.append((k, 'text'))
                sample_keys.append(k)
    else:
        return await msg.answer("❌ Unsupported format!", reply_markup=cancel_inline())

    if not rows:
        return await msg.answer("❌ សូមផ្ញើស្តុកត្រឹមត្រូវ!", reply_markup=cancel_inline())

    if mode == "unlimited":
        key_data, stype = rows[0]
        set_unlimited_stock(item_id, key_data, stype)
        added_label = "Unlimited"
        await msg.answer(
            f"✅ <b>DONE FOR ADD UNLIMITED STOCK!</b>\n\n"
            f"<b>NAME KEY (♾️ Unlimited)</b>\n"
            f"<code>{html.escape(sample_keys[0])}</code>"
        )
    else:
        added = add_stock_rows_bulk(item_id, rows, is_unlimited=0)
        added_label = str(added)
        key_list = "\n".join([f"<code>{html.escape(k)}</code>" for k in sample_keys[:20]])
        if len(sample_keys) > 20:
            key_list += f"\n... and {len(sample_keys)-20} more"
        await msg.answer(f"✅ <b>DONE FOR ADD STOCK {added}!</b>\n\n<b>NAME KEY</b>\n{key_list}")

    item = get_item(item_id)
    if not item:
        return

    cat = get_category(item["cat_id"])
    cat_name = format_cat_html(cat) if cat else format_item_html(item)

    alert = (
        f'<tg-emoji emoji-id="6269366244462301331">📢</tg-emoji> '
        f'<b>ស្តុកថ្មីបានមកដល់ហេីយ!</b>\n'
        f'━━━━━━━━━━━━━━━━━━━━━\n'
        f'ទំនិញ៖ <b>{cat_name}</b>\n'
        f'កញ្ចប់៖ <b>{format_item_html(item)}</b>\n'
        f'ចំនួនបន្ថែមថ្មី៖ <b>{added_label}</b>\n'
        f'━━━━━━━━━━━━━━━━━━━━━\n'
        f'<tg-emoji emoji-id="6181304696041378504">✅</tg-emoji> '
        f'<b>រួចរាល់សម្រាប់ទិញឥឡូវនេះ!</b>\n'
        f'<tg-emoji emoji-id="6071226041454564573">👉</tg-emoji> '
        f'ចុចប៊ូតុងខាងក្រោមដើម្បីទិញ៖'
    )
    kb = InlineKeyboardMarkup(inline_keyboard=[[IBtn(
        text="ទិញឥឡូវនេះ", callback_data="buy_now_direct",
        style="success", icon_custom_emoji_id="5312361253610475399")]])
    run_bg_task(broadcast_users(alert, kb))


async def _render_view_key(call: CallbackQuery, item_id: int):
    item = get_item(item_id)
    if not item:
        return await bot.send_message(call.message.chat.id, "Item not found.")
    cat = get_category(item["cat_id"])
    cat_name = format_cat_html(cat) if cat else "?"

    stocks = get_stock_list(item_id)

    if not stocks:
        text = (f"🔑 <b>VIEW KEY</b>\n"
                f"━━━━━━━━━━━━━━━━━━━\n"
                f"🏷 Product: <b>{cat_name}</b>\n"
                f"📌 Plan: <b>{format_item_html(item)}</b>\n\n"
                f"❌ <i>No keys in stock.</i>")
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [IBtn(text="Back", callback_data=f"stkopt_{item_id}",
                  style="primary", icon_custom_emoji_id=ICON_BACK)]
        ])
        await safe_edit_or_send(call, text, kb)
        return

    key_lines = [s[1] for s in stocks]
    txt_content = "\n".join(key_lines)
    file_bytes = txt_content.encode("utf-8")

    safe_fn = re.sub(r'[^\w\-]+', '_', str(item['name'])).strip('_') or f"plan_{item_id}"
    clean_filename = f"{safe_fn}_keys.txt"
    file = BufferedInputFile(file_bytes, filename=clean_filename)

    total_label = "♾️ Unlimited" if is_item_unlimited(item_id) else str(len(stocks))
    caption = (
        f"🔑 <b>VIEW ALL KEYS</b>\n"
        f"━━━━━━━━━━━━━━━━━━━\n"
        f"🏷 Product: <b>{cat_name}</b>\n"
        f"📌 Plan: <b>{format_item_html(item)}</b>\n"
        f"📊 Total Keys: <b>{total_label}</b>\n"
        f"━━━━━━━━━━━━━━━━━━━"
    )

    kb = InlineKeyboardMarkup(inline_keyboard=[
        [IBtn(text="Back", callback_data=f"stkopt_{item_id}",
              style="primary", icon_custom_emoji_id=ICON_BACK)]
    ])

    try:
        await call.message.delete()
    except Exception:
        pass

    await bot.send_document(
        chat_id=call.message.chat.id,
        document=file,
        caption=caption,
        reply_markup=kb
    )


@dp.callback_query(F.data.startswith("viewkey_"))
@auto_answer()
async def view_key_handler(call: CallbackQuery):
    try:
        item_id = int(call.data.split("_")[1])
    except (ValueError, IndexError):
        return
    await _render_view_key(call, item_id)

# ====================================================================================================
# [ BROADCAST / RESELLER / ADMINS / MAINTENANCE / START MEDIA ]
# ====================================================================================================

@dp.callback_query(F.data == "adm_broadcast")
@auto_answer()
async def adm_broadcast(call: CallbackQuery, state: FSMContext):
    await safe_edit_or_send(call,
        "✍️ Send a message to broadcast to all users:\n(Link / Video / File / Picture / Voice / Text):",
        cancel_inline())
    await state.set_state(AdminBroadcast.msg)


@dp.message(AdminBroadcast.msg)
async def execute_broadcast(msg: Message, state: FSMContext):
    await state.clear()
    await msg.answer("Sending...")
    run_bg_task(_do_broadcast(msg))


async def _do_broadcast(msg: Message):
    users = db_all_users()
    success, fail = 0, 0
    html_caption = msg.html_text or ""

    for uid_str in users:
        try:
            uid = int(uid_str)
            if msg.text:
                await bot.send_message(uid, html_caption)
            elif msg.photo:
                await bot.send_photo(uid, msg.photo[-1].file_id, caption=html_caption)
            elif msg.video:
                await bot.send_video(uid, msg.video.file_id, caption=html_caption)
            elif msg.document:
                await bot.send_document(uid, msg.document.file_id, caption=html_caption)
            elif msg.audio:
                await bot.send_audio(uid, msg.audio.file_id, caption=html_caption)
            elif msg.voice:
                await bot.send_voice(uid, msg.voice.file_id, caption=html_caption)
            success += 1
        except TelegramRetryAfter as e:
            await asyncio.sleep(e.retry_after)
            fail += 1
        except TelegramForbiddenError:
            fail += 1
        except Exception as e:
            logger.warning(f"Broadcast to {uid_str} failed: {e}")
            fail += 1
        await asyncio.sleep(0.05)

    try:
        await bot.send_message(
            msg.chat.id,
            f"📊 Sent to <b>{success+fail}</b> users \n"
            f"- ✅ Success: <b>{success}</b> \n- ❌ Failed: <b>{fail}</b>")
    except Exception:
        pass


@dp.callback_query(F.data == "adm_reseller")
@auto_answer()
async def adm_reseller(call: CallbackQuery):
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [IBtn(text="View Resellers (Total Buy)", callback_data="view_resellers",
              style="success", icon_custom_emoji_id=ICON_RES_TITLE)],
        [IBtn(text="Add Reseller", callback_data="add_reseller", style="primary",
              icon_custom_emoji_id=ICON_CREATE_PRODUCT),
         IBtn(text="Del Reseller", callback_data="del_reseller", style="danger",
              icon_custom_emoji_id=ICON_DELETE_PRODUCT)],
        [IBtn(text="Back", callback_data="back_admin", style="primary",
              icon_custom_emoji_id=ICON_BACK)]
    ])
    await safe_edit_or_send(call, "<b>Manage Reseller</b>\n\nChoose an option:", kb)


@dp.callback_query(F.data == "view_resellers")
@auto_answer()
async def view_resellers(call: CallbackQuery):
    resellers = db_get_resellers()
    if not resellers:
        return await bot.send_message(call.message.chat.id, "❌ No resellers yet.")

    lines = [
        f"<tg-emoji emoji-id=\"{ICON_RES_TITLE}\">👥</tg-emoji><b>RESELLER LIST</b>",
        "━━━━━━━━━━━━━━━━━━━━━━"
    ]
    grand_orders = 0
    grand_money = 0.0

    for idx, r in enumerate(resellers, 1):
        uname = f"@{r['username']}" if r["username"] else "—"
        lines.append(
            f"\n<b>{idx}. {r['first_name']}</b>\n"
            f"   <tg-emoji emoji-id=\"{ICON_RES_ID}\">🆔</tg-emoji> ID: <code>{r['id']}</code>\n"
            f"   <tg-emoji emoji-id=\"{ICON_RES_USER}\">📛</tg-emoji> User: {uname}\n"
            f"   <tg-emoji emoji-id=\"{ICON_RES_ORDERS}\">📦</tg-emoji> Orders: <b>{r['total_orders']}</b>\n"
            f"   <tg-emoji emoji-id=\"{ICON_RES_PRICE}\">💵</tg-emoji> Total Buy: <b>${r['total_spent']:.2f}</b>"
        )
        grand_orders += r["total_orders"]
        grand_money += r["total_spent"]

    lines.append("\n━━━━━━━━━━━━━━━━━━━━━━")
    lines.append(f"<tg-emoji emoji-id=\"{ICON_RES_TITLE}\">👥</tg-emoji> <b>Total Resellers:</b> <b>{len(resellers)}</b>")
    lines.append(f"<tg-emoji emoji-id=\"{ICON_RES_ORDERS}\">📦</tg-emoji> <b>Total Buy (Orders):</b> <b>{grand_orders}</b>")
    lines.append(f"<tg-emoji emoji-id=\"{ICON_RES_TOTAL_MONEY}\">💰</tg-emoji> <b>Total Buy (Money):</b> <b>${grand_money:.2f}</b>")

    text = "\n".join(lines)
    if len(text) > 4000:
        text = text[:3900] + "\n\n<i>... truncated</i>"

    kb = InlineKeyboardMarkup(inline_keyboard=[
        [IBtn(text="Refresh", callback_data="view_resellers", style="primary",
              icon_custom_emoji_id=ICON_REFRESH),
         IBtn(text="Back", callback_data="adm_reseller", style="primary",
              icon_custom_emoji_id=ICON_BACK)]
    ])
    await safe_edit_or_send(call, text, kb)


@dp.callback_query(F.data == "add_reseller")
@auto_answer()
async def add_reseller_st(call: CallbackQuery, state: FSMContext):
    await safe_edit_or_send(call, "Enter User ID to add as Reseller:", cancel_inline())
    await state.set_state(AdminReseller.add_id)


@dp.message(AdminReseller.add_id)
async def add_reseller_save(msg: Message, state: FSMContext):
    try:
        rid = int((msg.text or "").strip())
        db_upsert_user(rid, is_reseller=1)
        await msg.answer(f"✅ User <code>{rid}</code> is now a Reseller (ទទួលបានតម្លៃពិសេស)!")
    except ValueError:
        await msg.answer("❌ Invalid ID.")
    except Exception as e:
        await msg.answer(f"❌ Error: {e}")
    await state.clear()


@dp.callback_query(F.data == "del_reseller")
@auto_answer()
async def del_reseller_st(call: CallbackQuery, state: FSMContext):
    await safe_edit_or_send(call, "Enter User ID to remove from Reseller:", cancel_inline())
    await state.set_state(AdminReseller.del_id)


@dp.message(AdminReseller.del_id)
async def del_reseller_save(msg: Message, state: FSMContext):
    try:
        rid = int((msg.text or "").strip())
        db_upsert_user(rid, is_reseller=0)
        await msg.answer(f"✅ User <code>{rid}</code> removed from Reseller.")
    except ValueError:
        await msg.answer("❌ Invalid ID.")
    except Exception as e:
        await msg.answer(f"❌ Error: {e}")
    await state.clear()


@dp.callback_query(F.data == "adm_manage_admins")
@auto_answer()
async def adm_manage_admins(call: CallbackQuery):
    await safe_edit_or_send(call, "<b>MANAGE ADMINS</b>\n\nសូមជ្រើសរើសជម្រើសខាងក្រោម៖",
                             manage_admins_kb())


@dp.callback_query(F.data == "adm_view_admins")
@auto_answer()
async def adm_view_admins(call: CallbackQuery):
    admins = db_get_admins()
    lines = [
        f'<tg-emoji emoji-id="{ICON_VIEW_ADMINS}">👑</tg-emoji> <b>បញ្ជីរាយនាម ADMIN ទាំងអស់</b>',
        "━━━━━━━━━━━━━━━━━━━━━━"
    ]
    for idx, a in enumerate(admins, 1):
        uname = f"@{a['username']}" if a["username"] else "—"
        role = " <b>Owner</b>" if a["is_owner"] else "<b>Admin</b>"
        lines.append(
            f"<b>{idx}. {a['first_name']}</b> ({role})\n"
            f"   🆔 ID: <code>{a['id']}</code>\n"
            f"   📛 User: {uname}\n"
        )
    lines.append("━━━━━━━━━━━━━━━━━━━━━━")
    lines.append(f"👥 <b>សរុប Admin:</b> <b>{len(admins)}</b> នាក់")

    kb = InlineKeyboardMarkup(inline_keyboard=[
        [IBtn(text="🔄 Refresh", callback_data="adm_view_admins", style="primary"),
         IBtn(text="Back", callback_data="adm_manage_admins", style="primary",
              icon_custom_emoji_id=ICON_BACK)]
    ])
    await safe_edit_or_send(call, "\n".join(lines), kb)


@dp.callback_query(F.data == "adm_add_admin")
@auto_answer()
async def adm_add_admin_st(call: CallbackQuery, state: FSMContext):
    if call.from_user.id != OWNER_ID:
        return await quick_answer(call, "⚠️ មានតែ Owner ប៉ុណ្ណោះដែលអាចតែងតាំង Admin បាន!", show_alert=True)
    text = (f"<tg-emoji emoji-id=\"{ICON_ADD_ADMIN}\">➕</tg-emoji> "
            f"<b>Add Admin:</b>\n\nសូមផ្ញើ <b>User ID</b> របស់បុគ្គលដែលអ្នកចង់តែងតាំងជា Admin:")
    await safe_edit_or_send(call, text, cancel_inline())
    await state.set_state(AdminAdmin.add_id)


@dp.message(AdminAdmin.add_id)
async def adm_add_admin_save(msg: Message, state: FSMContext):
    try:
        target_id = int((msg.text or "").strip())
        db_upsert_user(target_id, is_admin=1)
        await msg.answer(f"✅ User ID <code>{target_id}</code> ត្រូវបានតែងតាំងជា <b>Admin</b> ដោយជោគជ័យ!")
    except ValueError:
        await msg.answer("❌ Invalid ID! សូមបញ្ចូល User ID ជាលេខត្រឹមត្រូវ។")
    except Exception as e:
        await msg.answer(f"❌ Error: {e}")
    await state.clear()


@dp.callback_query(F.data == "adm_del_admin")
@auto_answer()
async def adm_del_admin_st(call: CallbackQuery, state: FSMContext):
    if call.from_user.id != OWNER_ID:
        return await quick_answer(call, "មានតែ Owner ប៉ុណ្ណោះដែលអាចដកសិទ្ធិ Admin បាន!", show_alert=True)
    text = (f"<tg-emoji emoji-id=\"{ICON_DEL_ADMIN}\">🗑️</tg-emoji> "
            f"<b>Del Admin:</b>\n\nសូមផ្ញើ <b>User ID</b> របស់ Admin ដែលអ្នកចង់ដកសិទ្ធិចេញ (មិនអាចដក Owner បានទេ):")
    await safe_edit_or_send(call, text, cancel_inline())
    await state.set_state(AdminAdmin.del_id)


@dp.message(AdminAdmin.del_id)
async def adm_del_admin_save(msg: Message, state: FSMContext):
    try:
        target_id = int((msg.text or "").strip())
        if target_id == OWNER_ID:
            await state.clear()
            return await msg.answer("❌ <b>មិនអាចដកសិទ្ធិ Owner បានទេ!</b>")
        db_upsert_user(target_id, is_admin=0)
        await msg.answer(f"✅ User ID <code>{target_id}</code> ត្រូវបានដកសិទ្ធិពី Admin រួចរាល់។")
    except ValueError:
        await msg.answer("❌ Invalid ID! សូមបញ្ចូល User ID ជាលេខត្រឹមត្រូវ។")
    except Exception as e:
        await msg.answer(f"❌ Error: {e}")
    await state.clear()


@dp.callback_query(F.data == "adm_maintenance")
@auto_answer()
async def adm_maintenance_menu(call: CallbackQuery):
    text, kb = maintenance_kb()
    await safe_edit_or_send(call, text, kb)


@dp.callback_query(F.data == "adm_maint_open")
@auto_answer("✅ Bot ត្រូវបានបើកដំណើរការធម្មតាវិញ!", alert=True)
async def adm_maint_open_handler(call: CallbackQuery):
    db_set_setting("maintenance", "0")
    text, kb = maintenance_kb()
    await safe_edit_or_send(call, text, kb)


@dp.callback_query(F.data == "adm_maint_close")
@auto_answer("🔴 Bot ត្រូវបានបិទ (Maintenance Mode)!", alert=True)
async def adm_maint_close_handler(call: CallbackQuery):
    db_set_setting("maintenance", "1")
    text, kb = maintenance_kb()
    await safe_edit_or_send(call, text, kb)


@dp.callback_query(F.data == "adm_start_media")
@auto_answer()
async def adm_start_media(call: CallbackQuery, state: FSMContext):
    await safe_edit_or_send(call,
        "Send Video or Picture for /start (or type 'del' to remove):",
        cancel_inline())
    await state.set_state(AdminStartMedia.media)


@dp.message(AdminStartMedia.media)
async def save_start_media(msg: Message, state: FSMContext):
    if msg.text and msg.text.lower() == 'del':
        data = _load_db()
        data["settings"].pop("start_media", None)
        _save_db(data)
    elif msg.photo:
        db_set_setting('start_media', f"photo:{msg.photo[-1].file_id}")
    elif msg.video:
        db_set_setting('start_media', f"video:{msg.video.file_id}")
    await msg.answer("✅ Saved!")
    await state.clear()


@dp.callback_query(F.data == "adm_change_lang")
@auto_answer()
async def adm_change_lang_handler(call: CallbackQuery):
    current = get_admin_lang()
    new_lang = "km" if current == "en" else "en"
    db_set_setting("admin_lang", new_lang)
    msg = t("lang_switched_km") if new_lang == "km" else t("lang_switched_en")
    await quick_answer(call, msg, show_alert=True)
    await safe_edit_or_send(call, f"<b>{t('admin_panel')}</b>", admin_main_kb())


@dp.callback_query(F.data == "ignore")
async def ignore_cb(call: CallbackQuery):
    await quick_answer(call)

# ====================================================================================================
# [ 🌐 MINI APP URL ADMIN HANDLER ]
# ====================================================================================================

async def sync_telegram_menu_button():
    mini_url = get_mini_app_url()
    try:
        if mini_url:
            await bot.set_chat_menu_button(
                menu_button=MenuButtonWebApp(
                    text="🛍️ បើកហាង",
                    web_app=WebAppInfo(url=mini_url)
                )
            )
            logger.info(f"🌐 MenuButtonWebApp set to: {mini_url}")
        else:
            await bot.set_chat_menu_button(menu_button=MenuButtonDefault())
    except Exception as e:
        logger.warning(f"set_chat_menu_button failed: {e}")


@dp.callback_query(F.data == "adm_mini_app_url")
@auto_answer()
async def adm_mini_app_url_prompt(call: CallbackQuery, state: FSMContext):
    cur = get_mini_app_url()
    cur_display = f"<code>{html.escape(cur)}</code>" if cur else "<i>(មិនទាន់កំណត់ — នឹងស្គាល់ស្វ័យប្រវត្តិលើ Render.com)</i>"
    text = (
        f"🌐 <b>កំណត់លីង Telegram Mini App (HTTPS)</b>\n"
        f"━━━━━━━━━━━━━━━━━━━\n"
        f"📌 លីងបច្ចុប្បន្ន៖ {cur_display}\n\n"
        f"👉 សូមផ្ញើលីង HTTPS របស់អ្នក (ឧ. <code>https://your-app.onrender.com</code>)\n"
        f"ឬវាយ <code>del</code> ដើម្បីលុបលីងចេញ៖"
    )
    await safe_edit_or_send(call, text, cancel_inline())
    await state.set_state(AdminMiniAppUrl.url)


@dp.message(AdminMiniAppUrl.url)
async def adm_mini_app_url_save(msg: Message, state: FSMContext):
    raw = (msg.text or "").strip().rstrip("/")
    if raw.lower() == "del":
        db_set_setting("mini_app_url", "")
        await sync_telegram_menu_button()
        await state.clear()
        return await msg.answer("✅ បានលុបលីង Mini App រួចរាល់!")
    if not raw.startswith("https://"):
        return await msg.answer(
            "❌ Telegram Mini App តម្រូវឱ្យប្រើលីង <b>https://</b> ប៉ុណ្ណោះ!\n"
            "សូមផ្ញើម្ដងទៀត (ឧ. <code>https://sina-store.onrender.com</code>)៖",
            reply_markup=cancel_inline()
        )
    db_set_setting("mini_app_url", raw)
    await sync_telegram_menu_button()
    await state.clear()
    await msg.answer(
        f"✅ <b>បានរក្សាទុកលីង Mini App ដោយជោគជ័យ!</b>\n"
        f"🌐 URL: <code>{html.escape(raw)}</code>\n\n"
        f"ឥឡូវប៊ូតុង <b>🛍️ បើកហាង (Mini App)</b> នឹងបង្ហាញលើ /start និង Menu Button ដោយស្វ័យប្រវត្តិ!"
    )


# ====================================================================================================
# [ 🌐 TELEGRAM MINI APP WEB SERVER & LIVE SYNC API (reach.json) ]
# ====================================================================================================

_miniapp_pending_orders: Dict[str, Dict[str, Any]] = {}
_miniapp_pending_topups: Dict[str, Dict[str, Any]] = {}


def verify_telegram_init_data(init_data: str) -> Optional[Dict[str, Any]]:
    """Verify Telegram WebApp initData using official HMAC-SHA256 algorithm."""
    if not init_data:
        return None
    try:
        parsed = dict(parse_qsl(init_data, keep_blank_values=True))
        received_hash = parsed.pop("hash", None)
        if not received_hash:
            return None
        data_check_string = "\n".join(f"{k}={v}" for k, v in sorted(parsed.items()))
        secret_key = hmac.new(b"WebAppData", BOT_TOKEN.encode("utf-8"), hashlib.sha256).digest()
        expected_hash = hmac.new(secret_key, data_check_string.encode("utf-8"), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(expected_hash, received_hash):
            return None
        user_json = parsed.get("user")
        if user_json:
            return json.loads(user_json)
        return None
    except Exception:
        return None


def resolve_web_user(request: web.Request) -> Tuple[int, Dict[str, Any], bool]:
    """Return (uid, tg_user_dict, is_verified_telegram)."""
    init_data = request.headers.get("X-Telegram-Init-Data") or request.query.get("initData", "")
    tg_user = verify_telegram_init_data(init_data)
    if tg_user and tg_user.get("id"):
        uid = int(tg_user["id"])
        db_upsert_user(
            uid,
            first_name=tg_user.get("first_name", "User"),
            username=tg_user.get("username", "")
        )
        return uid, tg_user, True

    uid_str = request.headers.get("X-Telegram-User-Id") or request.query.get("uid", "0")
    try:
        uid = int(uid_str)
    except (ValueError, TypeError):
        uid = 0
    return uid, {"id": uid, "first_name": "Guest", "username": ""}, False


def is_web_admin_authorized(request: web.Request) -> bool:
    uid, _, verified = resolve_web_user(request)
    if verified and uid and is_admin_user(uid):
        return True
    pwd = (request.headers.get("X-Admin-Password") or "").strip()
    if pwd and hmac.compare_digest(pwd, ADMIN_WEB_PASSWORD):
        return True
    return False


def _extract_item_delivery_link(item: dict) -> str:
    direct = str(item.get("after_buy_link") or "").strip()
    if direct:
        return direct
    pm = str(item.get("post_media") or "")
    if pm.startswith("text:"):
        urls = re.findall(r'https?://[^\s<>"]+|t\.me/[^\s<>"]+', pm[5:])
        if urls:
            u = urls[0]
            return u if u.startswith("http") else f"https://{u}"
    return ""


def _resolve_cat_top_media(cat: dict) -> Optional[Dict[str, str]]:
    tm = cat.get("top_media")
    if isinstance(tm, dict) and tm.get("src"):
        return tm
    md = cat.get("media_data")
    if md and ":" in str(md):
        m_type, m_id = str(md).split(":", 1)
        if m_type in ("photo", "video"):
            return {
                "type": "video" if m_type == "video" else "image",
                "src": f"/api/media/{m_id}"
            }
    return None


def build_store_payload(uid: int, tg_user: Dict[str, Any], verified: bool) -> Dict[str, Any]:
    data = _load_db()
    u_db = db_get_user(uid) if uid else {}
    is_res = is_user_reseller(uid) if uid else False
    is_adm = (is_admin_user(uid) if (uid and verified) else False)
    balance = db_get_balance(uid) if uid else 0.0

    products_out = []
    for cat in data.get("categories", []):
        cid = cat["id"]
        durations_out = []
        for item in get_items(cid):
            iid = item["id"]
            unlim = is_item_unlimited(iid)
            scount = count_stock(iid)
            eff_price = get_item_price(item, is_res)
            durations_out.append({
                "id": f"item_{iid}",
                "item_id": iid,
                "label": item["name"],
                "price": round(float(eff_price), 2),
                "normal_price": round(float(item.get("price", 0.0)), 2),
                "reseller_price": round(float(item.get("reseller_price", item.get("price", 0.0))), 2),
                "afterBuyLink": _extract_item_delivery_link(item),
                "stock_count": 9999 if unlim else scount,
                "is_unlimited": unlim,
                "stocks": ["UNLIMITED"] if unlim else [f"#{idx+1}" for idx in range(scount)],
            })
        products_out.append({
            "id": f"cat_{cid}",
            "cat_id": cid,
            "name": cat["name"],
            "icon": "fas fa-box-open",
            "iconBg": "#1d63ff",
            "image": cat.get("image") or "",
            "cardBg": cat.get("card_bg") or "linear-gradient(180deg, #dbeafe 0%, #ffffff 65%)",
            "topMedia": _resolve_cat_top_media(cat),
            "durations": durations_out,
        })

    invoices_out = []
    if uid:
        for o in get_user_orders(uid, limit=40):
            invoices_out.append({
                "id": f"INV-{o['id']}",
                "product": o.get("product_name") or "SINA STORE",
                "duration": f"{o.get('item_name', '')} (x{o.get('qty', 1)})",
                "price": float(o.get("total", 0.0)),
                "stockData": o.get("keys_delivered") or f"Order #{o['id']} (Delivered in Telegram)",
                "link": o.get("delivery_link") or "",
                "date": o.get("created_at") or "",
            })

    settings = data.get("settings", {})
    return {
        "ok": True,
        "maintenance": get_setting("maintenance", "0") == "1",
        "user": {
            "id": uid,
            "first_name": tg_user.get("first_name") or u_db.get("first_name") or "Guest",
            "username": tg_user.get("username") or u_db.get("username") or "",
            "photo_url": tg_user.get("photo_url") or "",
            "balance": balance,
            "is_reseller": is_res,
            "is_admin": is_adm,
            "total_orders": int(u_db.get("total_orders", 0)),
            "total_spent": float(u_db.get("total_spent", 0.0)),
        },
        "store": {
            "botName": settings.get("bot_name", "SINA STORE"),
            "contactAdmin": settings.get("contact_admin", "@kingSina169"),
            "profileImg": settings.get("profile_img") or "",
            "bannerImg": settings.get("banner_img") or "",
            "defaultProductMedia": settings.get("default_product_media") or None,
            "products": products_out,
        },
        "invoices": invoices_out,
    }


async def _finalize_miniapp_order(payment_id: str) -> Dict[str, Any]:
    sess = _miniapp_pending_orders.get(payment_id)
    if not sess:
        return {"ok": False, "status": "not_found"}
    if sess.get("status") == "paid" and sess.get("delivery"):
        return {"ok": True, "status": "paid", "delivery": sess["delivery"]}
    if not _mark_processed(payment_id):
        return {"ok": True, "status": sess.get("status", "paid"), "delivery": sess.get("delivery")}

    uid = sess["uid"]
    item_id = sess["item_id"]
    qty = sess["qty"]
    total = sess["total"]
    user_snap = sess["user_snapshot"]

    item = get_item(item_id)
    cat = get_category(item["cat_id"]) if item else None
    prod_name = cat["name"] if cat else "SINA STORE"
    plan_name = item["name"] if item else f"Item #{item_id}"

    stocks = reserve_stock(item_id, qty)
    if not stocks:
        sess["status"] = "out_of_stock"
        return {"ok": False, "status": "out_of_stock", "error": "Stock out! Please contact Admin."}

    key_lines_plain = []
    key_lines_html = []
    extracted_urls: List[str] = []
    file_items = []

    for s in stocks:
        if s[2] == "text":
            k_val = str(s[1]).strip()
            key_lines_plain.append(k_val)
            key_lines_html.append(f"- <code>{html.escape(k_val)}</code>")
            for u in re.findall(r'https?://[^\s<>"]+|t\.me/[^\s<>"]+', k_val):
                u_full = u if u.startswith("http") else f"https://{u}"
                if u_full not in extracted_urls:
                    extracted_urls.append(u_full)
        else:
            file_items.append(s[1])
            key_lines_plain.append("[File sent in Telegram chat]")

    item_link = _extract_item_delivery_link(item) if item else ""
    if item_link and item_link not in extracted_urls:
        extracted_urls.insert(0, item_link)

    keys_text = "\n".join(key_lines_plain) if key_lines_plain else "[Delivered in Telegram chat]"
    primary_link = extracted_urls[0] if extracted_urls else ""

    oid = record_order(
        uid=uid, item_id=item_id, item_name=plan_name, qty=qty, total=total,
        payment_id=payment_id, keys_delivered=keys_text,
        delivery_link=primary_link, product_name=prod_name
    )

    delivery_obj = {
        "invoice_id": f"INV-{oid}",
        "product_name": prod_name,
        "plan_name": plan_name,
        "qty": qty,
        "total": total,
        "keys_text": keys_text,
        "link": primary_link,
        "date": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    }
    sess["status"] = "paid"
    sess["delivery"] = delivery_obj

    if uid and uid > 0:
        async def _send_dm_and_group():
            try:
                for f_ref in file_items:
                    if ":" in f_ref:
                        m_type, m_id = f_ref.split(":", 1)
                        if m_type == "photo":
                            await bot.send_photo(uid, m_id, caption="នេះគឺជាឯកសាររបស់អ្នក!")
                        elif m_type == "video":
                            await bot.send_video(uid, m_id, caption="នេះគឺជាឯកសាររបស់អ្នក!")
                        elif m_type == "document":
                            await bot.send_document(uid, m_id, caption="នេះគឺជាឯកសាររបស់អ្នក!")

                if item and item.get("post_media") and ":" in str(item["post_media"]):
                    pm_type, pm_val = str(item["post_media"]).split(":", 1)
                    senders = {
                        "photo": bot.send_photo, "video": bot.send_video,
                        "document": bot.send_document, "audio": bot.send_audio, "voice": bot.send_voice,
                    }
                    if pm_type in senders:
                        await senders[pm_type](uid, pm_val)

                keys_formatted = "\n".join(key_lines_html) if key_lines_html else "- <code>[ឯកសារ File ត្រូវបានផ្ញើជូន]</code>"
                link_display = (
                    "\n".join([f'- 👉 <a href="{u}">{u}</a>' for u in extracted_urls])
                    if extracted_urls else "- <i>(គ្មានលីងបន្ថែមទេ)</i>"
                )
                dm_msg = (
                    f'<tg-emoji emoji-id="{ICON_BUY_SUCCESS}">✅</tg-emoji> <b>ទំនិញបានជោគជ័យ (Mini App)</b>\n'
                    f'📦 <b>ទំនិញ៖</b> {format_cat_html(cat)} ({format_item_html(item)})\n\n'
                    f'<tg-emoji emoji-id="{ICON_KEY_LIST}">🔑</tg-emoji> <b>បញ្ជី Key របស់អ្នក [ សរុប {len(stocks)} Key ]</b>\n'
                    f'{keys_formatted}\n\n'
                    f'<tg-emoji emoji-id="{ICON_THANK_YOU}">🙏</tg-emoji> <b>អរគុណសម្រាប់ការទិញទំនិញ</b>\n\n'
                    f'<tg-emoji emoji-id="{ICON_INSTALL_LINK}">📲</tg-emoji> <b>ចុចលីងខាងក្រោមដើម្បីដំឡើង</b>\n'
                    f'{link_display}'
                )
                link_btns = []
                if extracted_urls:
                    for idx_u, u in enumerate(extracted_urls, 1):
                        lbl = "ចុចទីនេះដើម្បីដំឡើង" if len(extracted_urls) == 1 else f"ចុចទីនេះដើម្បីដំឡើង {idx_u}"
                        link_btns.append([IBtn(text=lbl, url=u, icon_custom_emoji_id=ICON_INSTALL_BTN)])
                await bot.send_message(
                    uid, dm_msg,
                    reply_markup=InlineKeyboardMarkup(inline_keyboard=link_btns) if link_btns else None,
                    link_preview_options=LinkPreviewOptions(is_disabled=False)
                )
            except Exception as e:
                logger.warning(f"Mini App DM delivery failed for uid={uid}: {e}")

            await _send_order_notifications(uid, user_snap, plan_name, total, qty, item_id)

        run_bg_task(_send_dm_and_group())

    return {"ok": True, "status": "paid", "delivery": delivery_obj}


async def _poll_miniapp_order_bg(payment_id: str):
    deadline = time.time() + 560
    while time.time() < deadline:
        sess = _miniapp_pending_orders.get(payment_id)
        if not sess or sess.get("status") in ("paid", "expired", "failed", "cancelled"):
            return
        st = await khqr_check_payment(payment_id)
        if st in PAID_STATUSES:
            await _finalize_miniapp_order(payment_id)
            return
        if st in FAILED_STATUSES:
            sess["status"] = st
            return
        await asyncio.sleep(2.0)
    sess = _miniapp_pending_orders.get(payment_id)
    if sess and sess.get("status") == "pending":
        sess["status"] = "expired"


async def _finalize_miniapp_topup(payment_id: str) -> Dict[str, Any]:
    sess = _miniapp_pending_topups.get(payment_id)
    if not sess:
        return {"ok": False, "status": "not_found"}
    if sess.get("status") == "paid":
        return {"ok": True, "status": "paid", "new_balance": sess.get("new_balance", 0.0)}
    if not _mark_processed(f"topup_{payment_id}"):
        return {"ok": True, "status": "paid", "new_balance": sess.get("new_balance", 0.0)}

    uid = sess["uid"]
    amt = sess["amount"]
    new_bal = db_add_balance(uid, amt) if uid else amt
    sess["status"] = "paid"
    sess["new_balance"] = new_bal

    if uid and uid > 0:
        async def _notify_topup():
            try:
                await bot.send_message(
                    uid,
                    f"✅ <b>បញ្ចូលទឹកប្រាក់ជោគជ័យ!</b>\n"
                    f"💵 ចំនួនទឹកប្រាក់៖ <b>+${amt:.2f}</b>\n"
                    f"💰 សមតុល្យថ្មី៖ <b>${new_bal:.2f}</b>"
                )
            except Exception:
                pass
        run_bg_task(_notify_topup())
    return {"ok": True, "status": "paid", "new_balance": new_bal}


async def _poll_miniapp_topup_bg(payment_id: str):
    deadline = time.time() + 560
    while time.time() < deadline:
        sess = _miniapp_pending_topups.get(payment_id)
        if not sess or sess.get("status") in ("paid", "expired", "failed"):
            return
        st = await khqr_check_payment(payment_id)
        if st in PAID_STATUSES:
            await _finalize_miniapp_topup(payment_id)
            return
        if st in FAILED_STATUSES:
            sess["status"] = st
            return
        await asyncio.sleep(2.0)
    sess = _miniapp_pending_topups.get(payment_id)
    if sess and sess.get("status") == "pending":
        sess["status"] = "expired"


# ----- WEB ROUTES -----

@web.middleware
async def cors_middleware(request: web.Request, handler):
    if request.method == "OPTIONS":
        resp = web.Response(status=200)
    else:
        try:
            resp = await handler(request)
        except web.HTTPException as ex:
            resp = ex
    resp.headers["Access-Control-Allow-Origin"] = "*"
    resp.headers["Access-Control-Allow-Methods"] = "GET, POST, PUT, DELETE, OPTIONS"
    resp.headers["Access-Control-Allow-Headers"] = "Content-Type, Authorization, X-Telegram-Init-Data, X-Telegram-User-Id, X-Admin-Password, X-API-Key, X-TopUp-Key"
    return resp


async def handle_index(request: web.Request):
    if not os.path.exists(WEB_APP_HTML):
        return web.Response(text="index.html not found!", status=404)
    return web.FileResponse(
        WEB_APP_HTML,
        headers={"Cache-Control": "no-cache, no-store, must-revalidate"}
    )


async def handle_health(request: web.Request):
    return web.json_response({
        "ok": True,
        "status": "running",
        "mini_app_url": get_mini_app_url(),
        "products_count": len(_load_db().get("categories", [])),
    })


async def handle_tg_media_proxy(request: web.Request):
    file_id = request.match_info.get("file_id", "")
    if not file_id:
        return web.Response(status=404)
    try:
        tg_file = await bot.get_file(file_id)
        file_url = f"https://api.telegram.org/file/bot{BOT_TOKEN}/{tg_file.file_path}"
        async with get_http().get(file_url) as resp:
            if resp.status != 200:
                return web.Response(status=404)
            body = await resp.read()
            ctype = resp.headers.get("Content-Type") or mimetypes.guess_type(tg_file.file_path or "")[0] or "application/octet-stream"
            return web.Response(body=body, content_type=ctype, headers={"Cache-Control": "public, max-age=86400"})
    except Exception as e:
        logger.warning(f"Media proxy failed for {file_id}: {e}")
        return web.Response(status=404)


async def handle_api_store(request: web.Request):
    uid, tg_user, verified = resolve_web_user(request)
    return web.json_response(build_store_payload(uid, tg_user, verified))


async def handle_api_order_create_khqr(request: web.Request):
    uid, tg_user, verified = resolve_web_user(request)
    if get_setting("maintenance", "0") == "1" and not (verified and is_admin_user(uid)):
        return web.json_response({"ok": False, "error": "Bot Update សូមរងចាំ (Maintenance Mode)"}, status=503)

    body = await request.json()
    try:
        item_id = int(body.get("item_id"))
        qty = int(body.get("qty", 1))
    except (TypeError, ValueError):
        return web.json_response({"ok": False, "error": "Invalid item_id or qty"}, status=400)

    if qty <= 0:
        return web.json_response({"ok": False, "error": "Quantity must be >= 1"}, status=400)

    item = get_item(item_id)
    if not item:
        return web.json_response({"ok": False, "error": "Package not found"}, status=404)

    if not has_stock(item_id, qty):
        return web.json_response({"ok": False, "error": "Not enough stock available!"}, status=400)

    is_res = is_user_reseller(uid) if uid else False
    unit_price = get_item_price(item, is_res)
    total = round(unit_price * qty, 2)

    res = await khqr_create_payment(total)
    if not res or not res.get("ok"):
        err = (res or {}).get("msg") or (res or {}).get("error_text") or (res or {}).get("error") or "KHQR creation failed"
        return web.json_response({"ok": False, "error": str(err)}, status=502)

    payment_id = str(res.get("id"))
    qr_string = str(res.get("qr") or "")
    aba_deep = res.get("aba_deeplink") or res.get("checkout_url") or ""

    png_buf = await asyncio.to_thread(render_khqr_png, qr_string)
    if png_buf:
        qr_img = "data:image/png;base64," + base64.b64encode(png_buf.getvalue()).decode("ascii")
    else:
        qr_img = f"https://api.qrserver.com/v1/create-qr-code/?size=220x220&margin=6&data={qr_string}"

    _miniapp_pending_orders[payment_id] = {
        "uid": uid,
        "user_snapshot": tg_user,
        "item_id": item_id,
        "qty": qty,
        "total": total,
        "status": "pending",
        "created_at": time.time(),
        "delivery": None,
    }
    run_bg_task(_poll_miniapp_order_bg(payment_id))

    return web.json_response({
        "ok": True,
        "payment_id": payment_id,
        "qr_img": qr_img,
        "aba_deeplink": aba_deep,
        "amount": total,
    })


async def handle_api_order_status(request: web.Request):
    payment_id = (request.query.get("payment_id") or "").strip()
    if not payment_id:
        return web.json_response({"ok": False, "error": "Missing payment_id"}, status=400)
    sess = _miniapp_pending_orders.get(payment_id)
    if not sess:
        return web.json_response({"ok": False, "status": "not_found"}, status=404)

    if sess.get("status") == "paid":
        return web.json_response({"ok": True, "status": "paid", "delivery": sess.get("delivery")})

    st = await khqr_check_payment(payment_id)
    if st in PAID_STATUSES:
        result = await _finalize_miniapp_order(payment_id)
        return web.json_response(result)
    if st in FAILED_STATUSES:
        sess["status"] = st
        return web.json_response({"ok": True, "status": st})
    return web.json_response({"ok": True, "status": sess.get("status", "pending")})


async def handle_api_order_pay_balance(request: web.Request):
    uid, tg_user, verified = resolve_web_user(request)
    if not uid:
        return web.json_response({"ok": False, "error": "Please open inside Telegram to pay with Balance!"}, status=401)
    if get_setting("maintenance", "0") == "1" and not (verified and is_admin_user(uid)):
        return web.json_response({"ok": False, "error": "Bot Update សូមរងចាំ (Maintenance Mode)"}, status=503)

    body = await request.json()
    try:
        item_id = int(body.get("item_id"))
        qty = int(body.get("qty", 1))
    except (TypeError, ValueError):
        return web.json_response({"ok": False, "error": "Invalid parameters"}, status=400)

    item = get_item(item_id)
    if not item:
        return web.json_response({"ok": False, "error": "Package not found"}, status=404)
    if not has_stock(item_id, qty):
        return web.json_response({"ok": False, "error": "Not enough stock!"}, status=400)

    is_res = is_user_reseller(uid)
    total = round(get_item_price(item, is_res) * qty, 2)
    ok_deduct, new_bal = db_deduct_balance(uid, total)
    if not ok_deduct:
        return web.json_response({"ok": False, "error": f"Insufficient balance (${new_bal:.2f})!"}, status=400)

    pay_id = f"BAL-{uid}-{int(time.time()*1000)}"
    _miniapp_pending_orders[pay_id] = {
        "uid": uid,
        "user_snapshot": tg_user,
        "item_id": item_id,
        "qty": qty,
        "total": total,
        "status": "pending",
        "created_at": time.time(),
        "delivery": None,
    }
    result = await _finalize_miniapp_order(pay_id)
    result["new_balance"] = db_get_balance(uid)
    return web.json_response(result)


async def handle_api_topup_create_khqr(request: web.Request):
    uid, tg_user, _ = resolve_web_user(request)
    body = await request.json()
    try:
        amount = round(float(body.get("amount", 0)), 2)
    except (TypeError, ValueError):
        return web.json_response({"ok": False, "error": "Invalid amount"}, status=400)
    if amount < 0.01:
        return web.json_response({"ok": False, "error": "Amount must be >= $0.01"}, status=400)

    res = await khqr_create_payment(amount)
    if not res or not res.get("ok"):
        err = (res or {}).get("msg") or (res or {}).get("error_text") or "KHQR creation failed"
        return web.json_response({"ok": False, "error": str(err)}, status=502)

    payment_id = str(res.get("id"))
    qr_string = str(res.get("qr") or "")
    png_buf = await asyncio.to_thread(render_khqr_png, qr_string)
    qr_img = (
        "data:image/png;base64," + base64.b64encode(png_buf.getvalue()).decode("ascii")
        if png_buf else f"https://api.qrserver.com/v1/create-qr-code/?size=220x220&margin=6&data={qr_string}"
    )

    _miniapp_pending_topups[payment_id] = {
        "uid": uid,
        "amount": amount,
        "status": "pending",
        "created_at": time.time(),
    }
    run_bg_task(_poll_miniapp_topup_bg(payment_id))
    return web.json_response({"ok": True, "payment_id": payment_id, "qr_img": qr_img, "amount": amount})


async def handle_api_topup_status(request: web.Request):
    payment_id = (request.query.get("payment_id") or "").strip()
    sess = _miniapp_pending_topups.get(payment_id)
    if not sess:
        return web.json_response({"ok": False, "status": "not_found"}, status=404)
    if sess.get("status") == "paid":
        return web.json_response({"ok": True, "status": "paid", "new_balance": sess.get("new_balance", 0.0)})
    st = await khqr_check_payment(payment_id)
    if st in PAID_STATUSES:
        return web.json_response(await _finalize_miniapp_topup(payment_id))
    if st in FAILED_STATUSES:
        sess["status"] = st
        return web.json_response({"ok": True, "status": st})
    return web.json_response({"ok": True, "status": sess.get("status", "pending")})


# ----- ADMIN SYNC ENDPOINTS (Mini App <-> reach.json <-> Bot) -----

async def handle_admin_login(request: web.Request):
    if is_web_admin_authorized(request):
        return web.json_response({"ok": True})
    return web.json_response({"ok": False, "error": "Unauthorized"}, status=401)


async def handle_admin_upload(request: web.Request):
    if not is_web_admin_authorized(request):
        return web.json_response({"ok": False, "error": "Unauthorized"}, status=401)
    reader = await request.multipart()
    field = await reader.next()
    if not field or field.name != "file":
        return web.json_response({"ok": False, "error": "Missing file field"}, status=400)
    orig_name = field.filename or "upload.bin"
    ext = os.path.splitext(orig_name)[1].lower()
    if ext not in (".jpg", ".jpeg", ".png", ".gif", ".webp", ".mp4", ".mov", ".webm", ".mkv"):
        ext = ".bin"
    fname = f"{uuid.uuid4().hex}{ext}"
    fpath = os.path.join(UPLOADS_DIR, fname)
    total_size = 0
    with open(fpath, "wb") as out:
        while True:
            chunk = await field.read_chunk(65536)
            if not chunk:
                break
            total_size += len(chunk)
            if total_size > 55 * 1024 * 1024:
                out.close()
                os.remove(fpath)
                return web.json_response({"ok": False, "error": "File too large (max 50MB)"}, status=413)
            out.write(chunk)
    return web.json_response({"ok": True, "url": f"/uploads/{fname}"})


async def handle_admin_cat_create(request: web.Request):
    if not is_web_admin_authorized(request):
        return web.json_response({"ok": False, "error": "Unauthorized"}, status=401)
    body = await request.json()
    name = str(body.get("name") or "").strip()
    if not name:
        return web.json_response({"ok": False, "error": "Missing name"}, status=400)
    cid = add_category(name)
    data = _load_db()
    for c in data["categories"]:
        if c["id"] == cid:
            c["image"] = str(body.get("image") or "")
            c["card_bg"] = str(body.get("cardBg") or "linear-gradient(180deg, #dbeafe 0%, #ffffff 65%)")
            break
    _save_db(data)
    return web.json_response({"ok": True, "cat_id": cid})


async def handle_admin_cat_delete(request: web.Request):
    if not is_web_admin_authorized(request):
        return web.json_response({"ok": False, "error": "Unauthorized"}, status=401)
    body = await request.json()
    del_category(int(body["cat_id"]))
    return web.json_response({"ok": True})


async def handle_admin_cat_image(request: web.Request):
    if not is_web_admin_authorized(request):
        return web.json_response({"ok": False, "error": "Unauthorized"}, status=401)
    body = await request.json()
    cid = int(body["cat_id"])
    data = _load_db()
    for c in data["categories"]:
        if c["id"] == cid:
            c["image"] = str(body.get("image") or "")
            break
    _save_db(data)
    return web.json_response({"ok": True})


async def handle_admin_cat_top_media(request: web.Request):
    if not is_web_admin_authorized(request):
        return web.json_response({"ok": False, "error": "Unauthorized"}, status=401)
    body = await request.json()
    target = str(body.get("target") or "__ALL__")
    media = body.get("media")
    data = _load_db()
    if target == "__ALL__":
        data["settings"]["default_product_media"] = media
    else:
        cid = int(str(target).replace("cat_", ""))
        for c in data["categories"]:
            if c["id"] == cid:
                c["top_media"] = media
                if media is None:
                    c["media_data"] = None
                break
    _save_db(data)
    return web.json_response({"ok": True})


async def handle_admin_item_create(request: web.Request):
    if not is_web_admin_authorized(request):
        return web.json_response({"ok": False, "error": "Unauthorized"}, status=401)
    body = await request.json()
    cid = int(body["cat_id"])
    label = str(body.get("label") or "").strip()
    price = float(body.get("price", 0))
    res_price = float(body.get("reseller_price", price))
    after_link = str(body.get("afterBuyLink") or "").strip()
    if not label or price <= 0:
        return web.json_response({"ok": False, "error": "Invalid package details"}, status=400)
    iid = add_item(cid, label, price, res_price, None)
    if after_link:
        data = _load_db()
        for it in data["items"]:
            if it["id"] == iid:
                it["after_buy_link"] = after_link
                it["post_media"] = f"text:{after_link}"
                break
        _save_db(data)
    return web.json_response({"ok": True, "item_id": iid})


async def handle_admin_item_edit(request: web.Request):
    if not is_web_admin_authorized(request):
        return web.json_response({"ok": False, "error": "Unauthorized"}, status=401)
    body = await request.json()
    iid = int(body["item_id"])
    data = _load_db()
    for it in data["items"]:
        if it["id"] == iid:
            if "price" in body and body["price"] is not None:
                it["price"] = float(body["price"])
            if "reseller_price" in body and body["reseller_price"] is not None:
                it["reseller_price"] = float(body["reseller_price"])
            elif "price" in body and body["price"] is not None:
                it["reseller_price"] = float(body["price"])
            if "afterBuyLink" in body:
                link_val = str(body["afterBuyLink"] or "").strip()
                it["after_buy_link"] = link_val
                if link_val:
                    it["post_media"] = f"text:{link_val}"
            break
    _save_db(data)
    return web.json_response({"ok": True})


async def handle_admin_item_delete(request: web.Request):
    if not is_web_admin_authorized(request):
        return web.json_response({"ok": False, "error": "Unauthorized"}, status=401)
    body = await request.json()
    del_item(int(body["item_id"]))
    return web.json_response({"ok": True})


async def handle_admin_stock_list(request: web.Request):
    if not is_web_admin_authorized(request):
        return web.json_response({"ok": False, "error": "Unauthorized"}, status=401)
    iid = int(request.query.get("item_id", "0"))
    rows = [{"id": s[0], "key": s[1], "type": s[2]} for s in get_stock_list(iid)]
    return web.json_response({"ok": True, "stocks": rows, "is_unlimited": is_item_unlimited(iid)})


async def handle_admin_stock_add(request: web.Request):
    if not is_web_admin_authorized(request):
        return web.json_response({"ok": False, "error": "Unauthorized"}, status=401)
    body = await request.json()
    iid = int(body["item_id"])
    lines = [str(x).strip() for x in (body.get("lines") or []) if str(x).strip()]
    if not lines:
        return web.json_response({"ok": False, "error": "No stock items provided"}, status=400)
    added = add_stock_rows_bulk(iid, [(ln, "text") for ln in lines], is_unlimited=0)
    return web.json_response({"ok": True, "added": added})


async def handle_admin_stock_delete(request: web.Request):
    if not is_web_admin_authorized(request):
        return web.json_response({"ok": False, "error": "Unauthorized"}, status=401)
    body = await request.json()
    del_stock_row(int(body["stock_id"]))
    return web.json_response({"ok": True})


async def handle_admin_settings(request: web.Request):
    if not is_web_admin_authorized(request):
        return web.json_response({"ok": False, "error": "Unauthorized"}, status=401)
    body = await request.json()
    data = _load_db()
    for field_in, key_db in [
        ("profileImg", "profile_img"),
        ("bannerImg", "banner_img"),
        ("khqrApiKey", "khqr_api_key"),
        ("miniAppUrl", "mini_app_url"),
    ]:
        if field_in in body:
            data["settings"][key_db] = body[field_in]
    _save_db(data)
    if "miniAppUrl" in body:
        run_bg_task(sync_telegram_menu_button())
    return web.json_response({"ok": True})


# ----- PROXIES (KHQR & KHMER TOPUP GAME API) -----

async def handle_proxy_khqr_create(request: web.Request):
    body = await request.json()
    auth = request.headers.get("Authorization") or f"Bearer {get_effective_khqr_key()}"
    headers = {"Authorization": auth, "Content-Type": "application/json", "Accept": "application/json"}
    try:
        async with get_http().post(KHQR_CREATE_URL, json=body, headers=headers) as resp:
            txt = await resp.text()
            return web.Response(text=txt, status=resp.status, content_type="application/json")
    except Exception as e:
        return web.json_response({"ok": False, "error": str(e)}, status=502)


async def handle_proxy_khqr_check(request: web.Request):
    pid = request.query.get("id", "")
    auth = request.headers.get("Authorization") or f"Bearer {get_effective_khqr_key()}"
    headers = {"Authorization": auth, "Accept": "application/json"}
    try:
        async with get_http().get(KHQR_CHECK_URL, params={"id": pid}, headers=headers) as resp:
            txt = await resp.text()
            return web.Response(text=txt, status=resp.status, content_type="application/json")
    except Exception as e:
        return web.json_response({"ok": False, "error": str(e)}, status=502)


async def handle_proxy_khmer_topup(request: web.Request):
    subpath = request.match_info.get("path", "")
    target_url = f"https://khmer-topup.com/api/v1/{subpath}"
    if request.query_string:
        target_url += f"?{request.query_string}"
    headers = {"Accept": "application/json", "Content-Type": "application/json"}
    if request.headers.get("Authorization"):
        headers["Authorization"] = request.headers["Authorization"]
    elif request.headers.get("X-TopUp-Key"):
        headers["Authorization"] = f"Bearer {request.headers['X-TopUp-Key']}"
    raw_body = await request.read() if request.method in ("POST", "PUT", "PATCH") else None
    try:
        async with get_http().request(request.method, target_url, headers=headers, data=raw_body) as resp:
            txt = await resp.text()
            return web.Response(text=txt, status=resp.status, content_type="application/json")
    except Exception as e:
        return web.json_response({"ok": False, "message": str(e)}, status=502)


def create_web_app() -> web.Application:
    app = web.Application(middlewares=[cors_middleware], client_max_size=60 * 1024 * 1024)
    app.router.add_get("/", handle_index)
    app.router.add_get("/health", handle_health)
    app.router.add_static("/uploads", UPLOADS_DIR, show_index=False)
    app.router.add_get("/api/media/{file_id}", handle_tg_media_proxy)
    app.router.add_get("/api/store", handle_api_store)
    app.router.add_post("/api/order/create-khqr", handle_api_order_create_khqr)
    app.router.add_get("/api/order/status", handle_api_order_status)
    app.router.add_post("/api/order/pay-balance", handle_api_order_pay_balance)
    app.router.add_post("/api/topup/create-khqr", handle_api_topup_create_khqr)
    app.router.add_get("/api/topup/status", handle_api_topup_status)

    # Admin sync routes
    app.router.add_post("/api/admin/login", handle_admin_login)
    app.router.add_post("/api/admin/upload", handle_admin_upload)
    app.router.add_post("/api/admin/category/create", handle_admin_cat_create)
    app.router.add_post("/api/admin/category/delete", handle_admin_cat_delete)
    app.router.add_post("/api/admin/category/image", handle_admin_cat_image)
    app.router.add_post("/api/admin/category/top-media", handle_admin_cat_top_media)
    app.router.add_post("/api/admin/item/create", handle_admin_item_create)
    app.router.add_post("/api/admin/item/edit", handle_admin_item_edit)
    app.router.add_post("/api/admin/item/delete", handle_admin_item_delete)
    app.router.add_get("/api/admin/stock", handle_admin_stock_list)
    app.router.add_post("/api/admin/stock/add", handle_admin_stock_add)
    app.router.add_post("/api/admin/stock/delete", handle_admin_stock_delete)
    app.router.add_post("/api/admin/settings", handle_admin_settings)

    # Compatibility proxies
    app.router.add_post("/api/v1/aba/create", handle_proxy_khqr_create)
    app.router.add_get("/api/v1/payment", handle_proxy_khqr_check)
    app.router.add_route("*", "/api/topup/{path:.*}", handle_proxy_khmer_topup)
    return app


# ====================================================================================================
# [ MAIN ]
# ====================================================================================================

async def main():
    logger.info("🚀 BOT + MINI APP SERVER STARTING...")

    web_app = create_web_app()
    runner = web.AppRunner(web_app)
    await runner.setup()
    site = web.TCPSite(runner, host="0.0.0.0", port=PORT)
    await site.start()
    logger.info(f"🌐 Mini App Web Server listening on http://0.0.0.0:{PORT}")

    try:
        await bot.delete_webhook(drop_pending_updates=True)
    except Exception as e:
        deficiency = str(e)
        logger.warning(f"delete_webhook failed: {deficiency}")

    try:
        await bot.set_my_commands([
            BotCommand(command="start", description="ចាប់ផ្ដើម bot ឥឡូវនេះ / Start"),
            BotCommand(command="buy", description="មើលទំនិញ / View Products"),
            BotCommand(command="app", description="🛍️ បើកហាង (Mini App)"),
        ])
        logger.info("Bot commands registered")
    except Exception as e:
        logger.warning(f"set_my_commands failed: {e}")

    await sync_telegram_menu_button()

    try:
        await dp.start_polling(
            bot,
            polling_timeout=30,
            backoff=0.02,
            allowed_updates=dp.resolve_used_update_types(),
        )
    finally:
        await runner.cleanup()
        await close_http()
        await bot.session.close()


if __name__ == "__main__":
    asyncio.run(main())


# -*- coding: utf-8 -*-
import telebot
import subprocess
import os
import zipfile
import tempfile
import shutil
from telebot import types
import time
from datetime import datetime, timedelta
import psutil
import sqlite3
import json
import logging
import signal
import threading
import re
import sys
import atexit
import requests
import random
import hashlib
# --- Flask Dashboard & Keep Alive ---
from flask import Flask, jsonify, Response
from threading import Thread

app = Flask(__name__)

_status_lock = threading.Lock()
_bot_status = "Starting"
_web_server_status = "Starting"

def set_bot_status(new_status):
    """Safely update Telegram bot runtime state."""
    global _bot_status
    with _status_lock:
        _bot_status = new_status

def get_bot_status():
    """Safely read Telegram bot runtime state."""
    with _status_lock:
        return _bot_status

def _get_safe_uptime():
    """Return uptime string safely even during early startup."""
    start_dt = globals().get("bot_start_time")
    if not isinstance(start_dt, datetime):
        return "0d 0h 0m 0s"
    delta = datetime.now() - start_dt
    days = delta.days
    hours, remainder = divmod(delta.seconds, 3600)
    minutes, seconds = divmod(remainder, 60)
    return f"{days}d {hours}h {minutes}m {seconds}s"

def _get_uptime_seconds():
    """Return total uptime in seconds."""
    start_dt = globals().get("bot_start_time")
    if not isinstance(start_dt, datetime):
        return 0
    return max(0, int((datetime.now() - start_dt).total_seconds()))

def _get_active_hosted_bots_count():
    """Count currently active child scripts without exposing user/script details."""
    scripts = globals().get("bot_scripts")
    checker = globals().get("is_bot_running_check")
    if not isinstance(scripts, dict) or not callable(checker):
        return 0
    count = 0
    for key in list(scripts.keys()):
        try:
            if checker(key):
                count += 1
        except Exception:
            pass
    return count

def _build_status_payload():
    """Build non-sensitive status dictionary for API and dashboard."""
    with _status_lock:
        current_bot_status = _bot_status
        current_web_status = _web_server_status
    return {
        "bot_status": current_bot_status,
        "web_server_status": current_web_status,
        "uptime": _get_safe_uptime(),
        "uptime_seconds": _get_uptime_seconds(),
        "active_hosted_bots": _get_active_hosted_bots_count(),
        "timestamp": datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    }

DASHBOARD_HTML = """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>Bot Service Dashboard</title>
  <style>
    :root {
      --bg: #0f172a;
      --card: #1e293b;
      --border: #334155;
      --text: #f8fafc;
      --muted: #94a3b8;
      --green: #22c55e;
      --green-bg: rgba(34, 197, 94, 0.14);
      --amber: #f59e0b;
      --amber-bg: rgba(245, 158, 11, 0.14);
      --red: #ef4444;
      --red-bg: rgba(239, 68, 68, 0.14);
      --accent: #38bdf8;
      --accent-hover: #0284c7;
    }
    * { box-sizing: border-box; }
    body {
      margin: 0;
      padding: 20px;
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
      background: var(--bg);
      color: var(--text);
      min-height: 100vh;
      display: flex;
      justify-content: center;
      align-items: center;
    }
    .container {
      width: 100%;
      max-width: 640px;
      background: var(--card);
      border: 1px solid var(--border);
      border-radius: 16px;
      padding: 24px;
      box-shadow: 0 12px 32px rgba(0, 0, 0, 0.35);
    }
    .header {
      display: flex;
      flex-wrap: wrap;
      justify-content: space-between;
      align-items: center;
      gap: 12px;
      margin-bottom: 20px;
      padding-bottom: 16px;
      border-bottom: 1px solid var(--border);
    }
    .title {
      margin: 0;
      font-size: 1.35rem;
      font-weight: 700;
    }
    .subtitle {
      margin: 4px 0 0;
      font-size: 0.875rem;
      color: var(--muted);
    }
    .btn {
      background: var(--accent);
      color: #082f49;
      border: none;
      border-radius: 10px;
      padding: 10px 16px;
      font-size: 0.9rem;
      font-weight: 600;
      cursor: pointer;
      transition: background 0.15s ease, transform 0.1s ease;
    }
    .btn:hover { background: var(--accent-hover); color: #ffffff; }
    .btn:active { transform: scale(0.98); }
    .grid {
      display: grid;
      grid-template-columns: repeat(2, minmax(0, 1fr));
      gap: 14px;
    }
    @media (max-width: 520px) {
      body { padding: 14px; }
      .container { padding: 18px; }
      .grid { grid-template-columns: 1fr; }
    }
    .metric {
      background: rgba(15, 23, 42, 0.55);
      border: 1px solid var(--border);
      border-radius: 12px;
      padding: 16px;
    }
    .label {
      font-size: 0.8rem;
      color: var(--muted);
      text-transform: uppercase;
      letter-spacing: 0.04em;
      margin-bottom: 8px;
    }
    .value {
      font-size: 1.15rem;
      font-weight: 700;
    }
    .badge {
      display: inline-flex;
      align-items: center;
      gap: 7px;
      padding: 5px 11px;
      border-radius: 999px;
      font-size: 0.9rem;
      font-weight: 700;
    }
    .badge.running, .badge.online, .badge.healthy {
      color: var(--green);
      background: var(--green-bg);
    }
    .badge.starting {
      color: var(--amber);
      background: var(--amber-bg);
    }
    .badge.stopped {
      color: var(--red);
      background: var(--red-bg);
    }
    .dot {
      width: 8px;
      height: 8px;
      border-radius: 50%;
      background: currentColor;
    }
    .footer {
      margin-top: 18px;
      display: flex;
      flex-wrap: wrap;
      justify-content: space-between;
      gap: 8px;
      font-size: 0.8rem;
      color: var(--muted);
    }
  </style>
</head>
<body>
  <main class="container">
    <div class="header">
      <div>
        <h1 class="title">Telegram Bot Dashboard</h1>
        <p class="subtitle">Live service health &amp; runtime overview</p>
      </div>
      <button id="refreshBtn" class="btn" type="button" onclick="fetchStatus(true)">Refresh Status</button>
    </div>

    <section class="grid" aria-label="Service status">
      <div class="metric">
        <div class="label">Telegram Bot Status</div>
        <div id="botBadge" class="badge starting"><span class="dot"></span><span id="botStatusText">Starting</span></div>
      </div>

      <div class="metric">
        <div class="label">Web Server Status</div>
        <div id="webBadge" class="badge online"><span class="dot"></span><span id="webStatusText">Running</span></div>
      </div>

      <div class="metric">
        <div class="label">Uptime</div>
        <div id="uptimeText" class="value">0d 0h 0m 0s</div>
      </div>

      <div class="metric">
        <div class="label">Hosted Scripts Active</div>
        <div id="hostedBotsText" class="value">0</div>
      </div>
    </section>

    <div class="footer">
      <span id="lastUpdated">Last updated: --</span>
      <span>Auto-refresh every 20s</span>
    </div>
  </main>

  <script>
    function applyBadgeStyle(el, state) {
      el.className = "badge";
      const normalized = (state || "").toLowerCase();
      if (normalized === "running" || normalized === "online" || normalized === "healthy") {
        el.classList.add("running");
      } else if (normalized === "starting") {
        el.classList.add("starting");
      } else {
        el.classList.add("stopped");
      }
    }

    async function fetchStatus(manual = false) {
      const btn = document.getElementById("refreshBtn");
      if (manual) btn.textContent = "Refreshing...";
      try {
        const res = await fetch("/api/status", { cache: "no-store" });
        if (!res.ok) throw new Error("HTTP " + res.status);
        const data = await res.json();

        const botStatus = data.bot_status || "Unknown";
        const webStatus = data.web_server_status || "Online";

        document.getElementById("botStatusText").textContent = botStatus;
        applyBadgeStyle(document.getElementById("botBadge"), botStatus);

        document.getElementById("webStatusText").textContent = webStatus;
        applyBadgeStyle(document.getElementById("webBadge"), webStatus);

        document.getElementById("uptimeText").textContent = data.uptime || "0d 0h 0m 0s";
        document.getElementById("hostedBotsText").textContent =
          typeof data.active_hosted_bots === "number" ? data.active_hosted_bots : 0;
        document.getElementById("lastUpdated").textContent =
          "Last updated: " + (data.timestamp || new Date().toLocaleTimeString());
      } catch (err) {
        document.getElementById("lastUpdated").textContent = "Last refresh failed (retrying automatically)";
      } finally {
        if (manual) btn.textContent = "Refresh Status";
      }
    }

    fetchStatus(false);
    setInterval(() => fetchStatus(false), 20000);
  </script>
</body>
</html>
"""

@app.route('/')
def home():
    return Response(DASHBOARD_HTML, mimetype="text/html")

@app.route('/health')
def health():
    payload = _build_status_payload()
    return jsonify({
        "status": "healthy",
        "bot_status": payload["bot_status"],
        "web_server_status": payload["web_server_status"],
        "uptime": payload["uptime"]
    }), 200

@app.route('/api/status')
def api_status():
    return jsonify(_build_status_payload()), 200

def run_flask():
    global _web_server_status
    port = int(os.environ.get("PORT", 8080))
    with _status_lock:
        _web_server_status = "Online"
    app.run(host='0.0.0.0', port=port, use_reloader=False)

def keep_alive():
    t = Thread(target=run_flask)
    t.daemon = True
    t.start()
    print("✅ Flask Keep-Alive server started.")
# --- End Flask Dashboard & Keep Alive ---
# --- Configuration ---
TOKEN = '8976120484:AAH-oqt3uI4ZUOdPAYXXSvD_V25xl_hp4jY'
OWNER_ID = 8843781551
ADMIN_ID = 8843781551
YOUR_USERNAME = '@Terminatorxpapa3'
UPDATE_CHANNEL = 'https://t.me/chinarmaket'
# Folder setup
BASE_DIR = os.path.abspath(os.path.dirname(__file__))
UPLOAD_BOTS_DIR = os.path.join(BASE_DIR, 'upload_bots')
IROTECH_DIR = os.path.join(BASE_DIR, 'inf')
DATABASE_PATH = os.path.join(IROTECH_DIR, 'bot_data.db')
LOGS_DIR = os.path.join(BASE_DIR, 'logs')
# File upload limits
FREE_USER_LIMIT = 10
SUBSCRIBED_USER_LIMIT = 15
ADMIN_LIMIT = 999
OWNER_LIMIT = float('inf')
# Create necessary directories
os.makedirs(UPLOAD_BOTS_DIR, exist_ok=True)
os.makedirs(IROTECH_DIR, exist_ok=True)
os.makedirs(LOGS_DIR, exist_ok=True)
# Initialize bot
bot = telebot.TeleBot(TOKEN, parse_mode='HTML')
# --- Data structures ---
bot_scripts = {}
user_subscriptions = {}
user_files = {}
active_users = set()
admin_ids = {ADMIN_ID, OWNER_ID}
bot_locked = False
bot_start_time = datetime.now()
# Animation States
user_operations = {}  # Track ongoing operations per user
# --- Logging Setup ---
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    handlers=[
        logging.FileHandler(os.path.join(LOGS_DIR, 'bot.log')),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)
# --- Animation Classes ---
class ProgressAnimation:
    """Handles progress bar animations"""
    @staticmethod
    def create_progress_bar(current, total, length=4, style='blocks'):
        """Create a progress bar string using 🟩 and ⬜ (fixed 4-length, no % in bar)"""
        progress = int((current / total) * length)
        bar = "🟩" * progress + "⬜" * (length - progress)
        return f"[{bar}]"

class TerminalAnimation:
    """Creates terminal-style animations and outputs"""
    @staticmethod
    def create_terminal_box(title, content, status="running"):
        """Create a terminal-style box"""
        status_icons = {
            "running": "🟢",
            "stopped": "🔴",
            "error": "⚠️",
            "success": "✅",
            "loading": "⏳"
        }
        icon = status_icons.get(status, "📦")
        box = f"""
╔═══════════════════════════════════╗
║ {icon} {title[:30]:<30} ║
╠═══════════════════════════════════╣
║ {content[:32]:<32} ║
╚═══════════════════════════════════╝
"""
        return box

    @staticmethod
    def create_log_entry(action, details, timestamp=None):
        """Create a log-style entry"""
        if timestamp is None:
            timestamp = datetime.now().strftime("%H:%M:%S")
        return f"[{timestamp}] {action}: {details}"

    @staticmethod
    def create_ascii_header(text):
        """Create a simple ASCII header"""
        border = "═" * (len(text) + 4)
        return f"╔{border}╗\n║  {text}  ║\n╚{border}╝"

# --- Animated Message Functions ---
def send_animated_message(chat_id, final_text, animation_type="loading", duration=2, steps=4):
    """Send animated message using the new ⚙️ 𝐋ᴏᴀᴅɪɴɢ... style"""
    try:
        # Map animation types to action texts
        action_map = {
            "loading": "Authenticating session",
            "upload": "Uploading file",
            "download": "Downloading file",
            "delete": "Deleting file",
            "run": "Starting script",
            "stop": "Stopping script",
            "install": "Installing dependencies",
            "terminal": "Initializing terminal"
        }
        action_text = action_map.get(animation_type, "Processing")

        msg = None
        for i in range(steps + 1):
            percent = int((i / steps) * 100)
            bar = "🟩" * i + "⬜" * (steps - i)
            display = f"⚙️ 𝐋ᴏᴀᴅɪɴɢ... ({percent}%)\n[{bar}] {action_text}..."
            if i == 0:
                msg = bot.send_message(chat_id, display)
            else:
                try:
                    bot.edit_message_text(display, chat_id, msg.message_id)
                except:
                    pass
            time.sleep(duration / steps)

        # Final message
        try:
            bot.edit_message_text(final_text, chat_id, msg.message_id, parse_mode='HTML')
        except:
            bot.send_message(chat_id, final_text, parse_mode='HTML')
        return msg
    except Exception as e:
        logger.error(f"Animation error: {e}")
        return bot.send_message(chat_id, final_text, parse_mode='HTML')

def send_progress_animation(chat_id, action_text, total_steps=4, callback=None):
    """Send progress using new style: ⚙️ 𝐋ᴏᴀᴅɪɴɢ... + [🟩...]"""
    try:
        msg = None
        for step in range(total_steps + 1):
            percent = int((step / total_steps) * 100)
            bar = "🟩" * step + "⬜" * (total_steps - step)
            display = f"⚙️ 𝐋ᴏᴀᴅɪɴɢ... ({percent}%)\n[{bar}] {action_text}..."
            if step == 0:
                msg = bot.send_message(chat_id, display)
            else:
                try:
                    bot.edit_message_text(display, chat_id, msg.message_id)
                except:
                    pass
            time.sleep(0.4)
            if callback:
                callback(step, total_steps)
        return msg
    except Exception as e:
        logger.error(f"Progress animation error: {e}")
        return None

def send_spinner_animation(chat_id, text, duration=3):
    """Fallback: use loading animation if spinner is called"""
    return send_animated_message(chat_id, text, animation_type="loading", duration=duration)

def send_terminal_animation(chat_id, commands, final_output):
    """Use standard loading animation for terminal too"""
    return send_animated_message(chat_id, final_output, animation_type="terminal", duration=2)

# --- Utility Functions ---
def get_uptime():
    """Get bot uptime as string"""
    uptime = datetime.now() - bot_start_time
    days = uptime.days
    hours, remainder = divmod(uptime.seconds, 3600)
    minutes, seconds = divmod(remainder, 60)
    return f"{days}d {hours}h {minutes}m {seconds}s"

def format_size(size_bytes):
    """Format bytes to human readable size"""
    for unit in ['B', 'KB', 'MB', 'GB', 'TB']:
        if size_bytes < 1024:
            return f"{size_bytes:.2f} {unit}"
        size_bytes /= 1024
    return f"{size_bytes:.2f} PB"

def get_system_stats():
    """Get system statistics"""
    cpu = psutil.cpu_percent(interval=1)
    memory = psutil.virtual_memory()
    disk = psutil.disk_usage('/')
    return {
        'cpu': cpu,
        'memory_used': memory.percent,
        'memory_total': format_size(memory.total),
        'disk_used': disk.percent,
        'disk_total': format_size(disk.total),
        'uptime': get_uptime()
    }

def create_system_stats_message():
    """Create formatted system stats message"""
    stats = get_system_stats()
    running_bots = len([k for k, v in bot_scripts.items() if v.get('process') and is_bot_running_check(k)])
    msg = f"""
╔══════════════════════════════════════╗
║       📊 <b>𝐄𝐗𝐔 𝐂𝐎𝐃𝐄𝐑 𝐒𝐓𝐀𝐓𝐒</b> 📊         ║
╠══════════════════════════════════════╣
║ 🖥️ <b>𝐂𝐏𝐔 𝐔𝐬𝐚𝐠𝐞:</b> {stats['cpu']}%
║ {create_mini_bar(stats['cpu'])}
║
║ 🧠 <b>𝐌𝐞𝐦𝐨𝐫𝐲:</b> {stats['memory_used']}% / {stats['memory_total']}
║ {create_mini_bar(stats['memory_used'])}
║
║ 💾 <b>𝐃𝐢𝐬𝐤:</b> {stats['disk_used']}% / {stats['disk_total']}
║ {create_mini_bar(stats['disk_used'])}
║
║ ⏱️ <b>𝐔𝐩𝐭𝐢𝐦𝐞:</b> {stats['uptime']}
║ 🤖 <b>𝐑𝐮𝐧𝐧𝐢𝐧𝐠 𝐁𝐨𝐭𝐬:</b> {running_bots}
║ 👥 <b>𝐓𝐨𝐭𝐚𝐥 𝐔𝐬𝐞𝐫𝐬:</b> {len(active_users)}
╚══════════════════════════════════════╝
"""
    return msg

def create_mini_bar(percentage, length=20):
    """Create a mini progress bar for stats"""
    filled = int((percentage / 100) * length)
    bar = '█' * filled + '░' * (length - filled)
    return f"║ [{bar}]"

def is_bot_running_check(script_key):
    """Quick check if bot is running"""
    script_info = bot_scripts.get(script_key)
    if script_info and script_info.get('process'):
        try:
            proc = psutil.Process(script_info['process'].pid)
            return proc.is_running() and proc.status() != psutil.STATUS_ZOMBIE
        except:
            return False
    return False

# --- Database Functions ---
def init_db():
    """Initialize the database with required tables"""
    logger.info(f"Initializing database at: {DATABASE_PATH}")
    try:
        conn = sqlite3.connect(DATABASE_PATH, check_same_thread=False)
        c = conn.cursor()
        c.execute('''CREATE TABLE IF NOT EXISTS subscriptions
(user_id INTEGER PRIMARY KEY, expiry TEXT)''')
        c.execute('''CREATE TABLE IF NOT EXISTS user_files
(user_id INTEGER, file_name TEXT, file_type TEXT, upload_time TEXT,
file_size INTEGER, PRIMARY KEY (user_id, file_name))''')
        c.execute('''CREATE TABLE IF NOT EXISTS active_users
(user_id INTEGER PRIMARY KEY, username TEXT, first_seen TEXT, last_seen TEXT)''')
        c.execute('''CREATE TABLE IF NOT EXISTS admins
(user_id INTEGER PRIMARY KEY)''')
        c.execute('''CREATE TABLE IF NOT EXISTS bot_logs
(id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER, action TEXT,
details TEXT, timestamp TEXT)''')
        c.execute('''CREATE TABLE IF NOT EXISTS running_scripts
(script_key TEXT PRIMARY KEY, user_id INTEGER, file_name TEXT,
start_time TEXT, pid INTEGER)''')
        c.execute('INSERT OR IGNORE INTO admins (user_id) VALUES (?)', (OWNER_ID,))
        if ADMIN_ID != OWNER_ID:
            c.execute('INSERT OR IGNORE INTO admins (user_id) VALUES (?)', (ADMIN_ID,))
        conn.commit()
        conn.close()
        logger.info("Database initialized successfully.")
    except Exception as e:
        logger.error(f"❌ Database initialization error: {e}", exc_info=True)

def load_data():
    """Load data from database into memory"""
    logger.info("Loading data from database...")
    try:
        conn = sqlite3.connect(DATABASE_PATH, check_same_thread=False)
        c = conn.cursor()
        c.execute('SELECT user_id, expiry FROM subscriptions')
        for user_id, expiry in c.fetchall():
            try:
                user_subscriptions[user_id] = {'expiry': datetime.fromisoformat(expiry)}
            except ValueError:
                logger.warning(f"Invalid expiry format for user {user_id}")
        c.execute('SELECT user_id, file_name, file_type FROM user_files')
        for user_id, file_name, file_type in c.fetchall():
            if user_id not in user_files:
                user_files[user_id] = []
            user_files[user_id].append((file_name, file_type))
        c.execute('SELECT user_id FROM active_users')
        active_users.update(user_id for (user_id,) in c.fetchall())
        c.execute('SELECT user_id FROM admins')
        admin_ids.update(user_id for (user_id,) in c.fetchall())
        conn.close()
        logger.info(f"Data loaded: {len(active_users)} users, {len(user_subscriptions)} subs, {len(admin_ids)} admins")
    except Exception as e:
        logger.error(f"❌ Error loading  {e}", exc_info=True)

def save_user_file_db(user_id, file_name, file_type, file_size=0):
    """Save file info to database"""
    try:
        conn = sqlite3.connect(DATABASE_PATH, check_same_thread=False)
        c = conn.cursor()
        c.execute('''INSERT OR REPLACE INTO user_files
(user_id, file_name, file_type, upload_time, file_size)
VALUES (?, ?, ?, ?, ?)''',
                  (user_id, file_name, file_type, datetime.now().isoformat(), file_size))
        conn.commit()
        conn.close()
        log_action(user_id, "FILE_UPLOAD", f"Uploaded {file_name}")
    except Exception as e:
        logger.error(f"Error saving file to DB: {e}")

def remove_user_file_db(user_id, file_name):
    """Remove file from database"""
    try:
        conn = sqlite3.connect(DATABASE_PATH, check_same_thread=False)
        c = conn.cursor()
        c.execute('DELETE FROM user_files WHERE user_id = ? AND file_name = ?', (user_id, file_name))
        conn.commit()
        conn.close()
        log_action(user_id, "FILE_DELETE", f"Deleted {file_name}")
    except Exception as e:
        logger.error(f"Error removing file from DB: {e}")

def save_active_user(user_id, username=None):
    """Save or update active user"""
    try:
        conn = sqlite3.connect(DATABASE_PATH, check_same_thread=False)
        c = conn.cursor()
        now = datetime.now().isoformat()
        c.execute('''INSERT INTO active_users (user_id, username, first_seen, last_seen)
VALUES (?, ?, ?, ?)
ON CONFLICT(user_id) DO UPDATE SET last_seen = ?, username = ?''',
                  (user_id, username, now, now, now, username))
        conn.commit()
        conn.close()
    except Exception as e:
        logger.error(f"Error saving active user: {e}")

def log_action(user_id, action, details):
    """Log user action to database"""
    try:
        conn = sqlite3.connect(DATABASE_PATH, check_same_thread=False)
        c = conn.cursor()
        c.execute('''INSERT INTO bot_logs (user_id, action, details, timestamp)
VALUES (?, ?, ?, ?)''',
                  (user_id, action, details, datetime.now().isoformat()))
        conn.commit()
        conn.close()
    except Exception as e:
        logger.error(f"Error logging action: {e}")

def save_subscription(user_id, expiry):
    """Save subscription to database"""
    try:
        conn = sqlite3.connect(DATABASE_PATH, check_same_thread=False)
        c = conn.cursor()
        c.execute('INSERT OR REPLACE INTO subscriptions (user_id, expiry) VALUES (?, ?)',
                  (user_id, expiry.isoformat()))
        conn.commit()
        conn.close()
    except Exception as e:
        logger.error(f"Error saving subscription: {e}")

# Initialize DB and Load Data
init_db()
load_data()

# --- Helper Functions ---
def get_user_folder(user_id):
    """Get or create user's folder"""
    user_folder = os.path.join(UPLOAD_BOTS_DIR, str(user_id))
    os.makedirs(user_folder, exist_ok=True)
    return user_folder

def get_user_file_limit(user_id):
    """Get file upload limit for user"""
    if user_id == OWNER_ID:
        return OWNER_LIMIT
    if user_id in admin_ids:
        return ADMIN_LIMIT
    if user_id in user_subscriptions and user_subscriptions[user_id]['expiry'] > datetime.now():
        return SUBSCRIBED_USER_LIMIT
    return FREE_USER_LIMIT

def get_user_file_count(user_id):
    """Get number of files uploaded by user"""
    return len(user_files.get(user_id, []))

def is_bot_running(script_owner_id, file_name):
    """Check if a bot script is running"""
    script_key = f"{script_owner_id}_{file_name}"
    script_info = bot_scripts.get(script_key)
    if script_info and script_info.get('process'):
        try:
            proc = psutil.Process(script_info['process'].pid)
            is_running = proc.is_running() and proc.status() != psutil.STATUS_ZOMBIE
            if not is_running:
                cleanup_script(script_key)
            return is_running
        except psutil.NoSuchProcess:
            cleanup_script(script_key)
            return False
        except Exception as e:
            logger.error(f"Error checking process: {e}")
            return False
    return False

def cleanup_script(script_key):
    """Clean up script resources"""
    if script_key in bot_scripts:
        script_info = bot_scripts[script_key]
        if 'log_file' in script_info and hasattr(script_info['log_file'], 'close'):
            try:
                if not script_info['log_file'].closed:
                    script_info['log_file'].close()
            except:
                pass
        del bot_scripts[script_key]
        logger.info(f"Cleaned up script: {script_key}")

def kill_process_tree(process_info):
    """Kill a process and all its children"""
    script_key = process_info.get('script_key', 'N/A')
    pid = None
    try:
        if 'log_file' in process_info and hasattr(process_info['log_file'], 'close'):
            try:
                if not process_info['log_file'].closed:
                    process_info['log_file'].close()
            except:
                pass
        process = process_info.get('process')
        if process and hasattr(process, 'pid'):
            pid = process.pid
            try:
                parent = psutil.Process(pid)
                children = parent.children(recursive=True)
                for child in children:
                    try:
                        child.terminate()
                    except psutil.NoSuchProcess:
                        pass
                gone, alive = psutil.wait_procs(children, timeout=2)
                for p in alive:
                    try:
                        p.kill()
                    except:
                        pass
                try:
                    parent.terminate()
                    parent.wait(timeout=2)
                except psutil.TimeoutExpired:
                    parent.kill()
                except psutil.NoSuchProcess:
                    pass
            except psutil.NoSuchProcess:
                logger.warning(f"Process {pid} already gone")
            except Exception as e:
                logger.error(f"Error killing process: {e}")
    except Exception as e:
        logger.error(f"Error in kill_process_tree: {e}")

# --- Package Installation ---
TELEGRAM_MODULES = {
    'telebot': 'pytelegrambotapi',
    'telegram': 'python-telegram-bot',
    'pyrogram': 'pyrogram',
    'telethon': 'telethon',
    'aiogram': 'aiogram',
    'PIL': 'Pillow',
    'cv2': 'opencv-python',
    'sklearn': 'scikit-learn',
    'bs4': 'beautifulsoup4',
    'dotenv': 'python-dotenv',
    'yaml': 'pyyaml',
    'aiohttp': 'aiohttp',
    'numpy': 'numpy',
    'pandas': 'pandas',
    'requests': 'requests',
    'flask': 'flask',
    'django': 'django',
    'fastapi': 'fastapi',
}

def attempt_install_pip(module_name, message):
    """Attempt to install a Python package with animation"""
    package_name = TELEGRAM_MODULES.get(module_name.lower(), module_name)
    if package_name is None:
        return False
    try:
        msg = send_spinner_animation(message.chat.id, f"Installing {package_name}...", duration=2)
        command = [sys.executable, '-m', 'pip', 'install', package_name]
        result = subprocess.run(command, capture_output=True, text=True, check=False,
                                encoding='utf-8', errors='ignore', timeout=120)
        if result.returncode == 0:
            try:
                bot.edit_message_text(
                    f"✅ <b>Package Installed!</b>\n📦 <code>{package_name}</code> installed successfully!",
                    message.chat.id, msg.message_id, parse_mode='HTML'
                )
            except:
                bot.send_message(message.chat.id, f"✅ Package {package_name} installed!", parse_mode='HTML')
            return True
        else:
            error_msg = result.stderr[:500] if result.stderr else result.stdout[:500]
            try:
                bot.edit_message_text(
                    f"❌ <b>Installation Failed</b>\n<code>{error_msg}</code>",
                    message.chat.id, msg.message_id, parse_mode='HTML'
                )
            except:
                pass
            return False
    except subprocess.TimeoutExpired:
        bot.send_message(message.chat.id, f"⏱️ Installation timed out for {package_name}")
        return False
    except Exception as e:
        logger.error(f"Install error: {e}")
        return False

def attempt_install_npm(module_name, user_folder, message):
    """Attempt to install an npm package with animation"""
    try:
        msg = send_spinner_animation(message.chat.id, f"Installing npm: {module_name}...", duration=2)
        command = ['npm', 'install', module_name]
        result = subprocess.run(command, capture_output=True, text=True, check=False,
                                cwd=user_folder, encoding='utf-8', errors='ignore', timeout=120)
        if result.returncode == 0:
            try:
                bot.edit_message_text(
                    f"✅ <b>NPM Package Installed!</b>\n📦 <code>{module_name}</code>",
                    message.chat.id, msg.message_id, parse_mode='HTML'
                )
            except:
                pass
            return True
        else:
            return False
    except FileNotFoundError:
        bot.send_message(message.chat.id, "❌ NPM not found! Install Node.js first.")
        return False
    except Exception as e:
        logger.error(f"NPM install error: {e}")
        return False

# --- Script Running Functions ---
def run_script(script_path, script_owner_id, user_folder, file_name, message_obj, attempt=1):
    """Run Python script with animation"""
    max_attempts = 3
    if attempt > max_attempts:
        bot.send_message(message_obj.chat.id, f"❌ Failed to run '{file_name}' after {max_attempts} attempts.")
        return
    script_key = f"{script_owner_id}_{file_name}"
    logger.info(f"Running script: {script_path} (Attempt {attempt})")
    try:
        if not os.path.exists(script_path):
            bot.send_message(message_obj.chat.id, f"❌ Script '{file_name}' not found!")
            return
        check_result = subprocess.run(
            [sys.executable, '-c', f'import ast; ast.parse(open("{script_path}").read())'],
            capture_output=True, text=True, timeout=10
        )
        if check_result.returncode != 0:
            bot.send_message(message_obj.chat.id,
                             f"⚠️ <b>Syntax Error in Script</b>\n<code>{check_result.stderr[:500]}</code>",
                             parse_mode='HTML')
            return
        terminal_msg = f"""
╔══════════════════════════════════════╗
║      🚀 <b>𝐄𝐗𝐔 𝐂𝐎𝐃𝐄𝐑: STARTING SCRIPT</b> 🚀 ║
╠══════════════════════════════════════╣
║ 📄 File: <code>{file_name[:25]}</code>
║ 👤 User: {script_owner_id}
║ 🔄 Attempt: {attempt}/{max_attempts}
╚══════════════════════════════════════╝
"""
        msg = send_animated_message(message_obj.chat.id, terminal_msg, "run", duration=2)
        log_file_path = os.path.join(LOGS_DIR, f"{script_key}.log")
        log_file = open(log_file_path, 'w', encoding='utf-8', errors='ignore')
        process = subprocess.Popen(
            [sys.executable, script_path],
            cwd=user_folder,
            stdout=log_file,
            stderr=subprocess.STDOUT,
            text=True,
            encoding='utf-8',
            errors='ignore'
        )
        bot_scripts[script_key] = {
            'process': process,
            'file_name': file_name,
            'user_id': script_owner_id,
            'start_time': datetime.now(),
            'log_file': log_file,
            'log_path': log_file_path,
            'script_key': script_key,
            'script_path': script_path
        }
        time.sleep(2)
        if process.poll() is None:
            success_msg = f"""
╔══════════════════════════════════════╗
║     ✅ <b>𝐄𝐗𝐔 𝐂𝐎𝐃𝐄𝐑: SCRIPT RUNNING</b> ✅   ║
╠══════════════════════════════════════╣
║ 📄 <b>File:</b> <code>{file_name[:25]}</code>
║ 🆔 <b>PID:</b> {process.pid}
║ ⏱️ <b>Started:</b> {datetime.now().strftime('%H:%M:%S')}
╚══════════════════════════════════════╝
"""
            try:
                bot.edit_message_text(success_msg, message_obj.chat.id, msg.message_id, parse_mode='HTML')
            except:
                bot.send_message(message_obj.chat.id, success_msg, parse_mode='HTML')
            log_action(script_owner_id, "SCRIPT_START", f"Started {file_name} (PID: {process.pid})")
        else:
            log_file.close()
            with open(log_file_path, 'r', encoding='utf-8', errors='ignore') as f:
                error_output = f.read()[-1000:]
            match = re.search(r"ModuleNotFoundError: No module named '(.+?)'", error_output)
            if match:
                module_name = match.group(1).strip()
                if attempt_install_pip(module_name, message_obj):
                    time.sleep(1)
                    run_script(script_path, script_owner_id, user_folder, file_name, message_obj, attempt + 1)
                    return
            error_msg = f"""
╔══════════════════════════════════════╗
║     ❌ <b>𝐄𝐗𝐔 𝐂𝐎𝐃𝐄𝐑: SCRIPT FAILED</b> ❌     ║
╠══════════════════════════════════════╣
║ 📄 <b>File:</b> <code>{file_name[:25]}</code>
║ ❗ <b>Exit Code:</b> {process.returncode}
╠══════════════════════════════════════╣
<code>{error_output[:400]}</code>
╚══════════════════════════════════════╝
"""
            try:
                bot.edit_message_text(error_msg, message_obj.chat.id, msg.message_id, parse_mode='HTML')
            except:
                bot.send_message(message_obj.chat.id, error_msg, parse_mode='HTML')
            cleanup_script(script_key)
    except Exception as e:
        logger.error(f"Error running script: {e}", exc_info=True)
        bot.send_message(message_obj.chat.id, f"❌ Error: {str(e)[:200]}")

def run_js_script(script_path, script_owner_id, user_folder, file_name, message_obj, attempt=1):
    """Run JavaScript/Node.js script with animation"""
    max_attempts = 3
    if attempt > max_attempts:
        bot.send_message(message_obj.chat.id, f"❌ Failed to run '{file_name}' after {max_attempts} attempts.")
        return
    script_key = f"{script_owner_id}_{file_name}"
    logger.info(f"Running JS script: {script_path} (Attempt {attempt})")
    try:
        if not os.path.exists(script_path):
            bot.send_message(message_obj.chat.id, f"❌ Script '{file_name}' not found!")
            return
        terminal_msg = f"""
╔══════════════════════════════════════╗
║      🟢 <b>𝐄𝐗𝐔 𝐂𝐎𝐃𝐄𝐑: STARTING NODE.JS</b> 🟢║
╠══════════════════════════════════════╣
║ 📄 File: <code>{file_name[:25]}</code>
║ 👤 User: {script_owner_id}
║ 🔄 Attempt: {attempt}/{max_attempts}
╚══════════════════════════════════════╝
"""
        msg = send_animated_message(message_obj.chat.id, terminal_msg, "run", duration=2)
        log_file_path = os.path.join(LOGS_DIR, f"{script_key}.log")
        log_file = open(log_file_path, 'w', encoding='utf-8', errors='ignore')
        process = subprocess.Popen(
            ['node', script_path],
            cwd=user_folder,
            stdout=log_file,
            stderr=subprocess.STDOUT,
            text=True,
            encoding='utf-8',
            errors='ignore'
        )
        bot_scripts[script_key] = {
            'process': process,
            'file_name': file_name,
            'user_id': script_owner_id,
            'start_time': datetime.now(),
            'log_file': log_file,
            'log_path': log_file_path,
            'script_key': script_key,
            'script_path': script_path,
            'type': 'js'
        }
        time.sleep(2)
        if process.poll() is None:
            success_msg = f"""
╔══════════════════════════════════════╗
║     ✅ <b>𝐄𝐗𝐔 𝐂𝐎𝐃𝐄𝐑: NODE.JS RUNNING</b> ✅  ║
╠══════════════════════════════════════╣
║ 📄 <b>File:</b> <code>{file_name[:25]}</code>
║ 🆔 <b>PID:</b> {process.pid}
║ ⏱️ <b>Started:</b> {datetime.now().strftime('%H:%M:%S')}
╚══════════════════════════════════════╝
"""
            try:
                bot.edit_message_text(success_msg, message_obj.chat.id, msg.message_id, parse_mode='HTML')
            except:
                bot.send_message(message_obj.chat.id, success_msg, parse_mode='HTML')
        else:
            log_file.close()
            with open(log_file_path, 'r', encoding='utf-8', errors='ignore') as f:
                error_output = f.read()[-1000:]
            match = re.search(r"Cannot find module '(.+?)'", error_output)
            if match:
                module_name = match.group(1).strip()
                if attempt_install_npm(module_name, user_folder, message_obj):
                    time.sleep(1)
                    run_js_script(script_path, script_owner_id, user_folder, file_name, message_obj, attempt + 1)
                    return
            error_msg = f"""
╔══════════════════════════════════════╗
║     ❌ <b>𝐄𝐗𝐔 𝐂𝐎𝐃𝐄𝐑: NODE.JS FAILED</b> ❌    ║
╠══════════════════════════════════════╣
║ 📄 <b>File:</b> <code>{file_name[:25]}</code>
║ ❗ <b>Exit Code:</b> {process.returncode}
╠══════════════════════════════════════╣
<code>{error_output[:400]}</code>
╚══════════════════════════════════════╝
"""
            try:
                bot.edit_message_text(error_msg, message_obj.chat.id, msg.message_id, parse_mode='HTML')
            except:
                bot.send_message(message_obj.chat.id, error_msg, parse_mode='HTML')
            cleanup_script(script_key)
    except FileNotFoundError:
        bot.send_message(message_obj.chat.id, "❌ Node.js not found! Install Node.js first.")
    except Exception as e:
        logger.error(f"Error running JS script: {e}", exc_info=True)
        bot.send_message(message_obj.chat.id, f"❌ Error: {str(e)[:200]}")

# --- Keyboard Layouts ---
def get_main_keyboard(user_id):
    """Get main keyboard based on user type"""
    markup = types.ReplyKeyboardMarkup(resize_keyboard=True, row_width=2)
    if user_id == OWNER_ID or user_id in admin_ids:
        markup.row("📢 Updates Channel", "📤 Upload File")
        markup.row("📂 Check Files", "🟢 Running Bots")
        markup.row("⚡ Bot Speed", "📊 Statistics")
        markup.row("💳 Subscriptions", "📢 Broadcast")
        markup.row("🔒 Lock Bot", "👑 Admin Panel")
        markup.row("📞 Contact Owner")
    else:
        markup.row("📢 Updates Channel", "📤 Upload File")
        markup.row("📂 Check Files", "🟢 My Running Bots")
        markup.row("⚡ Bot Speed", "📊 My Stats")
        markup.row("📞 Contact Owner")
    return markup

def get_file_actions_keyboard(file_name, is_running=False):
    """Get inline keyboard for file actions"""
    markup = types.InlineKeyboardMarkup(row_width=2)
    if is_running:
        markup.add(
            types.InlineKeyboardButton("🛑 Stop", callback_data=f"stop_{file_name}"),
            types.InlineKeyboardButton("📋 Logs", callback_data=f"logs_{file_name}")
        )
        markup.add(
            types.InlineKeyboardButton("🔄 Restart", callback_data=f"restart_{file_name}")
        )
    else:
        markup.add(
            types.InlineKeyboardButton("▶️ Run", callback_data=f"run_{file_name}"),
            types.InlineKeyboardButton("🗑️ Delete", callback_data=f"delete_{file_name}")
        )
        markup.add(
            types.InlineKeyboardButton("📥 Download", callback_data=f"download_{file_name}"),
            types.InlineKeyboardButton("📝 Edit", callback_data=f"edit_{file_name}")
        )
        markup.add(types.InlineKeyboardButton("🔙 Back", callback_data="back_to_files"))
    return markup

# --- Command Handlers ---
@bot.message_handler(commands=['start'])
def start_command(message):
    """Handle /start command"""
    user_id = message.from_user.id
    username = message.from_user.username or "Unknown"
    active_users.add(user_id)
    save_active_user(user_id, username)
    log_action(user_id, "START", "Started the bot")
    if bot_locked and user_id not in admin_ids and user_id != OWNER_ID:
        bot.reply_to(message, "🔒 𝐁𝐨𝐭 𝐢𝐬 𝐜𝐮𝐫𝐫𝐞𝐧𝐭𝐥𝐲 𝐥𝐨𝐜𝐤𝐞𝐝.")
        return
    welcome_text = f"""
╔══════════════════════════════════════╗
║    🤖 <b>𝐄𝐗𝐔 𝐂𝐎𝐃𝐄𝐑 🦁</b>                 ║
╠══════════════════════════════════════╣
║
║  👋 𝐖𝐞𝐥𝐜𝐨𝐦𝐞, <b>{message.from_user.first_name}</b>!
║
║  📤 𝐔𝐩𝐥𝐨𝐚𝐝 & 𝐇𝐨𝐬𝐭 𝐲𝐨𝐮𝐫 𝐛𝐨𝐭 𝐟𝐢𝐥𝐞𝐬
║  🚀 𝐑𝐮𝐧 𝐏𝐲𝐭𝐡𝐨𝐧 & 𝐍𝐨𝐝𝐞.𝐣𝐬 𝐬𝐜𝐫𝐢𝐩𝐭𝐬
║  📊 𝐌𝐨𝐧𝐢𝐭𝐨𝐫 𝐲𝐨𝐮𝐫 𝐫𝐮𝐧𝐧𝐢𝐧𝐠 𝐛𝐨𝐭𝐬
║  💾 𝐌𝐚𝐧𝐚𝐠𝐞 𝐲𝐨𝐮𝐫 𝐟𝐢𝐥𝐞𝐬 𝐞𝐚𝐬𝐢𝐥𝐲
║
╠══════════════════════════════════════╣
║  📌 <b>𝐘𝐨𝐮𝐫 𝐋𝐢𝐦𝐢𝐭𝐬:</b>
║  📁 𝐅𝐢𝐥𝐞𝐬: {get_user_file_count(user_id)}/{int(get_user_file_limit(user_id)) if get_user_file_limit(user_id) != float('inf') else '∞'}
║  💳 𝐒𝐭𝐚𝐭𝐮𝐬: {'👑 𝐎𝐰𝐧𝐞𝐫' if user_id == OWNER_ID else '⭐ 𝐀𝐝𝐦𝐢𝐧' if user_id in admin_ids else '🌟 𝐏𝐫𝐞𝐦𝐢𝐮𝐦' if user_id in user_subscriptions else '👤 𝐅𝐫𝐞𝐞'}
║
╚══════════════════════════════════════╝
𝐔𝐬𝐞 𝐭𝐡𝐞 𝐛𝐮𝐭𝐭𝐨𝐧𝐬 𝐛𝐞𝐥𝐨𝐰 𝐭𝐨 𝐧𝐚𝐯𝐢𝐠𝐚𝐭𝐞! ⬇️
"""
    send_animated_message(message.chat.id, welcome_text, "loading", duration=2)
    bot.send_message(message.chat.id, "𝐂𝐡𝐨𝐨𝐬𝐞 𝐚𝐧 𝐨𝐩𝐭𝐢𝐨𝐧:", reply_markup=get_main_keyboard(user_id))

@bot.message_handler(commands=['help'])
def help_command(message):
    """Handle /help command"""
    help_text = """
╔══════════════════════════════════════╗
║       📚 <b>𝐄𝐗𝐔 𝐂𝐎𝐃𝐄𝐑 HELP</b> 📚          ║
╠══════════════════════════════════════╣
║
║ <b>📤 𝐅𝐢𝐥𝐞 𝐌𝐚𝐧𝐚𝐠𝐞𝐦𝐞𝐧𝐭:</b>
║ • /upload - 𝐔𝐩𝐥𝐨𝐚𝐝 𝐚 𝐟𝐢𝐥𝐞
║ • /files - 𝐕𝐢𝐞𝐰 𝐲𝐨𝐮𝐫 𝐟𝐢𝐥𝐞𝐬
║ • /delete - 𝐃𝐞𝐥𝐞𝐭𝐞 𝐚 𝐟𝐢𝐥𝐞
║
║ <b>🤖 𝐁𝐨𝐭 𝐂𝐨𝐧𝐭𝐫𝐨𝐥:</b>
║ • /run - 𝐑𝐮𝐧 𝐚 𝐬𝐜𝐫𝐢𝐩𝐭
║ • /stop - 𝐒𝐭𝐨𝐩 𝐚 𝐫𝐮𝐧𝐧𝐢𝐧𝐠 𝐬𝐜𝐫𝐢𝐩𝐭
║ • /logs - 𝐕𝐢𝐞𝐰 𝐬𝐜𝐫𝐢𝐩𝐭 𝐥𝐨𝐠𝐬
║ • /running - 𝐒𝐞𝐞 𝐫𝐮𝐧𝐧𝐢𝐧𝐠 𝐬𝐜𝐫𝐢𝐩𝐭𝐬
║
║ <b>📊 𝐈𝐧𝐟𝐨𝐫𝐦𝐚𝐭𝐢𝐨𝐧:</b>
║ • /stats - 𝐁𝐨𝐭 𝐬𝐭𝐚𝐭𝐢𝐬𝐭𝐢𝐜𝐬
║ • /speed - 𝐂𝐡𝐞𝐜𝐤 𝐛𝐨𝐭 𝐬𝐩𝐞𝐞𝐝
║ • /status - 𝐘𝐨𝐮𝐫 𝐚𝐜𝐜𝐨𝐮𝐧𝐭 𝐬𝐭𝐚𝐭𝐮𝐬
║
║ <b>🔧 𝐎𝐭𝐡𝐞𝐫:</b>
║ • /start - 𝐑𝐞𝐬𝐭𝐚𝐫𝐭 𝐛𝐨𝐭
║ • /help - 𝐓𝐡𝐢𝐬 𝐦𝐞𝐬𝐬𝐚𝐠𝐞
║
╚══════════════════════════════════════╝
"""
    bot.send_message(message.chat.id, help_text, parse_mode='HTML')

@bot.message_handler(commands=['stats', 'statistics'])
def stats_command(message):
    """Handle /stats command"""
    user_id = message.from_user.id
    msg = send_spinner_animation(message.chat.id, "𝐆𝐚𝐭𝐡𝐞𝐫𝐢𝐧𝐠 HARSHU CODEX 𝐬𝐭𝐚𝐭𝐬...", duration=2)
    stats_text = create_system_stats_

#!/usr/bin/env python3
"""
Telegram Credit-Based Bot - FULLY FIXED with ALL FEATURES
Owner: @TEAMRAX0
UPI: 15chadra@fam
"""

import logging
import sqlite3
import requests
import re
import asyncio
import os
import json
import time
from datetime import datetime
from typing import Optional, Dict, List, Tuple
from contextlib import contextmanager

from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import (
    Application,
    CommandHandler,
    CallbackQueryHandler,
    MessageHandler,
    filters,
    ContextTypes,
)

# ==================== CONFIGURATION ====================

BOT_TOKEN = os.getenv("BOT_TOKEN")
ADMIN_ID = int(os.getenv("ADMIN_ID"))

# PRICES (UPDATED)
PRICES = {
    2: 60,
    5: 150,
    10: 300,
    100000000: 1299
}

REFERRAL_CREDIT_THRESHOLD = 10
REFERRAL_CREDIT_AMOUNT = 1

UPI_ID = "15chadra@fam"
UPI_NAME = "TEAM RAX"
OWNER_USERNAME = "@TEAMRAX0"
OWNER_LINK = "https://t.me/TEAMRAX0"
BOT_USERNAME = "rax_lookup_bot"

# Database path for Termux
DB_DIR = os.path.dirname(os.path.abspath(__file__))
DATABASE_FILE = os.path.join(DB_DIR, "bot_database.db")

logging.basicConfig(
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    level=logging.INFO,
    handlers=[
        logging.FileHandler(os.path.join(DB_DIR, "bot.log")),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)

# ==================== DATABASE CLASS ====================

class Database:
    def __init__(self, db_path=DATABASE_FILE):
        self.db_path = db_path
        self.init_database()
    
    @contextmanager
    def get_connection(self):
        conn = sqlite3.connect(self.db_path, timeout=30)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        try:
            yield conn
            conn.commit()
        except Exception as e:
            conn.rollback()
            logger.error(f"Database error: {e}")
            raise
        finally:
            conn.close()
    
    def init_database(self):
        with self.get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute('''
                CREATE TABLE IF NOT EXISTS users (
                    user_id INTEGER PRIMARY KEY,
                    username TEXT,
                    credits INTEGER DEFAULT 0,
                    referral_count INTEGER DEFAULT 0,
                    referred_by INTEGER,
                    is_blocked BOOLEAN DEFAULT 0,
                    total_searches INTEGER DEFAULT 0,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    last_active TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            ''')
            cursor.execute('''
                CREATE TABLE IF NOT EXISTS transactions (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER,
                    type TEXT,
                    amount INTEGER,
                    description TEXT,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            ''')
            cursor.execute('''
                CREATE TABLE IF NOT EXISTS payment_requests (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER,
                    username TEXT,
                    credits INTEGER,
                    amount INTEGER,
                    status TEXT DEFAULT 'pending',
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            ''')
            logger.info("Database initialized")
    
    def add_user(self, user_id: int, username: str = None, referred_by: int = None) -> bool:
        try:
            with self.get_connection() as conn:
                cursor = conn.cursor()
                cursor.execute("SELECT user_id FROM users WHERE user_id = ?", (user_id,))
                if cursor.fetchone():
                    cursor.execute('UPDATE users SET last_active = CURRENT_TIMESTAMP, username = ? WHERE user_id = ?',
                                 (username, user_id))
                    return True
                cursor.execute('INSERT INTO users (user_id, username, referred_by) VALUES (?, ?, ?)',
                             (user_id, username, referred_by))
                if referred_by and referred_by != user_id:
                    self.handle_referral(referred_by, user_id)
                return True
        except Exception as e:
            logger.error(f"Error adding user: {e}")
            return False
    
    def get_user(self, user_id: int) -> Optional[Dict]:
        try:
            with self.get_connection() as conn:
                cursor = conn.cursor()
                cursor.execute("SELECT * FROM users WHERE user_id = ?", (user_id,))
                row = cursor.fetchone()
                return dict(row) if row else None
        except Exception as e:
            logger.error(f"Error getting user: {e}")
            return None
    
    def update_credits(self, user_id: int, amount: int, transaction_type: str, description: str = "") -> bool:
        try:
            with self.get_connection() as conn:
                cursor = conn.cursor()
                cursor.execute("SELECT credits FROM users WHERE user_id = ?", (user_id,))
                result = cursor.fetchone()
                if not result:
                    return False
                new_credits = result['credits'] + amount
                if new_credits < 0:
                    return False
                cursor.execute('UPDATE users SET credits = ?, last_active = CURRENT_TIMESTAMP WHERE user_id = ?',
                             (new_credits, user_id))
                cursor.execute('INSERT INTO transactions (user_id, type, amount, description) VALUES (?, ?, ?, ?)',
                             (user_id, transaction_type, amount, description))
                return True
        except Exception as e:
            logger.error(f"Error updating credits: {e}")
            return False
    
    def increment_search(self, user_id: int) -> bool:
        try:
            with self.get_connection() as conn:
                cursor = conn.cursor()
                cursor.execute('UPDATE users SET total_searches = total_searches + 1, last_active = CURRENT_TIMESTAMP WHERE user_id = ?', 
                             (user_id,))
                return True
        except Exception as e:
            logger.error(f"Error incrementing searches: {e}")
            return False
    
    def handle_referral(self, referrer_id: int, referred_id: int):
        try:
            with self.get_connection() as conn:
                cursor = conn.cursor()
                cursor.execute('UPDATE users SET referral_count = referral_count + 1 WHERE user_id = ?', (referrer_id,))
                cursor.execute("SELECT referral_count FROM users WHERE user_id = ?", (referrer_id,))
                result = cursor.fetchone()
                if result and result['referral_count'] % REFERRAL_CREDIT_THRESHOLD == 0:
                    self.update_credits(referrer_id, REFERRAL_CREDIT_AMOUNT, 'referral_bonus',
                                       f"Bonus for {result['referral_count']} referrals")
        except Exception as e:
            logger.error(f"Error handling referral: {e}")
    
    def add_payment_request(self, user_id: int, username: str, credits: int, amount: int) -> int:
        with self.get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute('''
                INSERT INTO payment_requests (user_id, username, credits, amount) 
                VALUES (?, ?, ?, ?)
            ''', (user_id, username, credits, amount))
            return cursor.lastrowid
    
    def get_pending_requests(self) -> List[Dict]:
        with self.get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute('''
                SELECT * FROM payment_requests 
                WHERE status = 'pending' 
                ORDER BY created_at DESC
            ''')
            return [dict(row) for row in cursor.fetchall()]
    
    def update_request_status(self, request_id: int, status: str) -> bool:
        with self.get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute('UPDATE payment_requests SET status = ? WHERE id = ?', (status, request_id))
            return cursor.rowcount > 0
    
    def get_all_users(self) -> List[Dict]:
        with self.get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT user_id, username, credits, is_blocked FROM users ORDER BY user_id")
            return [dict(row) for row in cursor.fetchall()]
    
    def get_all_user_ids(self) -> List[int]:
        with self.get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT user_id FROM users WHERE is_blocked = 0")
            return [row['user_id'] for row in cursor.fetchall()]
    
    def block_user(self, user_id: int) -> bool:
        with self.get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("UPDATE users SET is_blocked = 1 WHERE user_id = ?", (user_id,))
            return cursor.rowcount > 0
    
    def unblock_user(self, user_id: int) -> bool:
        with self.get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("UPDATE users SET is_blocked = 0 WHERE user_id = ?", (user_id,))
            return cursor.rowcount > 0
    
    def get_user_count(self) -> int:
        with self.get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT COUNT(*) as count FROM users")
            result = cursor.fetchone()
            return result['count'] if result else 0

db = Database()

# ==================== FIXED API FUNCTION ====================

async def lookup_username(username: str) -> Dict:
    """Fixed API function with proper error handling"""
    
    if not username or len(username) < 3:
        return {"error": "❌ Username must be at least 3 characters long!"}
    
    if not re.match(r'^[a-zA-Z0-9_.]+$', username):
        return {"error": "❌ Invalid username! Use only letters, numbers, underscore(_) and dot(.)"}
    
    api_url = f"https://rax-insta-number-api.vercel.app/lookup?username={username}"
    
    try:
        logger.info(f"Searching for username: {username}")
        response = requests.get(api_url, timeout=15)
        logger.info(f"API Response Status: {response.status_code}")
        
        if response.status_code == 200:
            try:
                data = response.json()
                logger.info(f"API Response Data: {data}")
                
                if "error" in data:
                    return {"error": f"❌ {data['error']}"}
                
                if "data" in data and data["data"]:
                    user_data = data["data"]
                    return {
                        "success": True,
                        "data": {
                            "username": user_data.get("username", username),
                            "email": user_data.get("email", "Not available"),
                            "phone": user_data.get("phone", "Not available"),
                            "verified": user_data.get("verified", False),
                            "full_name": user_data.get("full_name", user_data.get("username", username))
                        },
                        "owner": data.get("owner", "@TEAMRAX0")
                    }
                else:
                    return {"error": "❌ No data found for this username!"}
                    
            except json.JSONDecodeError as e:
                logger.error(f"JSON Parse Error: {e}")
                return {"error": "❌ Invalid response from API!"}
        else:
            return {"error": f"❌ API Error (Status: {response.status_code})"}
            
    except requests.exceptions.Timeout:
        return {"error": "❌ Connection timeout! Please try again."}
    except requests.exceptions.ConnectionError:
        return {"error": "❌ Network error! Please check your connection."}
    except Exception as e:
        logger.error(f"Unexpected error: {e}")
        return {"error": f"❌ Error: {str(e)}"}

# ==================== KEYBOARDS ====================

def get_main_keyboard():
    keyboard = [
        [InlineKeyboardButton("🔍 SEARCH USERNAME", callback_data="search_start")],
        [InlineKeyboardButton("💰 BUY CREDITS", callback_data="buy")],
        [InlineKeyboardButton("👤 MY ACCOUNT", callback_data="account")],
        [InlineKeyboardButton("📊 REFERRAL SYSTEM", callback_data="referral")],
        [InlineKeyboardButton("ℹ️ HELP & SUPPORT", callback_data="help")],
        [InlineKeyboardButton("📢 JOIN CHANNELS", callback_data="channels")]
    ]
    return InlineKeyboardMarkup(keyboard)

def get_buy_keyboard():
    keyboard = [
        [InlineKeyboardButton(f"✨ 2 CREDITS = ₹{PRICES[2]}", callback_data="select_package_2")],
        [InlineKeyboardButton(f"✨ 5 CREDITS = ₹{PRICES[5]}", callback_data="select_package_5")],
        [InlineKeyboardButton(f"✨ 10 CREDITS = ₹{PRICES[10]}", callback_data="select_package_10")],
        [InlineKeyboardButton(f"💎 UNLIMITED (100M) = ₹{PRICES[100000000]}", callback_data="select_package_100000000")],
        [InlineKeyboardButton("🔙 BACK", callback_data="back")]
    ]
    return InlineKeyboardMarkup(keyboard)

def get_payment_options_keyboard(credits: int, price: int):
    keyboard = [
        [InlineKeyboardButton("📞 CONTACT ADMIN", url=OWNER_LINK)],
        [InlineKeyboardButton("📤 SEND REQUEST", callback_data=f"send_request_{credits}")],
        [InlineKeyboardButton("🔙 BACK", callback_data="buy")]
    ]
    return InlineKeyboardMarkup(keyboard)

def get_after_search_keyboard():
    keyboard = [
        [InlineKeyboardButton("🔍 SEARCH AGAIN", callback_data="search_start")],
        [InlineKeyboardButton("💰 BUY CREDITS", callback_data="buy")],
        [InlineKeyboardButton("🏠 MAIN MENU", callback_data="back")]
    ]
    return InlineKeyboardMarkup(keyboard)

def get_back_keyboard():
    keyboard = [[InlineKeyboardButton("🏠 MAIN MENU", callback_data="back")]]
    return InlineKeyboardMarkup(keyboard)

def get_referral_keyboard(link: str):
    keyboard = [
        [InlineKeyboardButton("📋 COPY LINK", callback_data=f"copy_{link}")],
        [InlineKeyboardButton("🏠 MAIN MENU", callback_data="back")]
    ]
    return InlineKeyboardMarkup(keyboard)

def get_admin_keyboard():
    keyboard = [
        [InlineKeyboardButton("💰 PENDING REQUESTS", callback_data="admin_requests")],
        [InlineKeyboardButton("✅ APPROVE PAYMENT", callback_data="admin_approve")],
        [InlineKeyboardButton("❌ REJECT PAYMENT", callback_data="admin_reject")],
        [InlineKeyboardButton("🚫 BLOCK USER", callback_data="admin_block")],
        [InlineKeyboardButton("✅ UNBLOCK USER", callback_data="admin_unblock")],
        [InlineKeyboardButton("➕ ADD CREDITS", callback_data="admin_add")],
        [InlineKeyboardButton("📊 USER INFO", callback_data="admin_info")],
        [InlineKeyboardButton("👥 ALL USERS", callback_data="admin_allusers")],
        [InlineKeyboardButton("📢 BROADCAST", callback_data="admin_broadcast")],
        [InlineKeyboardButton("📈 STATISTICS", callback_data="admin_stats")],
        [InlineKeyboardButton("🏠 MAIN MENU", callback_data="back")]
    ]
    return InlineKeyboardMarkup(keyboard)

def get_approve_reject_keyboard(request_id: int, user_id: int, credits: int):
    keyboard = [
        [
            InlineKeyboardButton("✅ APPROVE", callback_data=f"approve_req_{request_id}_{user_id}_{credits}"),
            InlineKeyboardButton("❌ REJECT", callback_data=f"reject_req_{request_id}_{user_id}")
        ],
        [InlineKeyboardButton("🔙 BACK", callback_data="admin_requests")]
    ]
    return InlineKeyboardMarkup(keyboard)

# ==================== USER HANDLERS ====================

async def start_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    referred_by = None
    
    if context.args and len(context.args) > 0 and context.args[0].startswith('ref_'):
        try:
            referred_by = int(context.args[0].replace('ref_', ''))
            if referred_by == user.id:
                referred_by = None
        except ValueError:
            pass
    
    db.add_user(user.id, user.username, referred_by)
    user_data = db.get_user(user.id)
    
    text = (
        f"✨ **WELCOME TO RAX LOOKUP BOT** ✨\n"
        f"{'='*35}\n\n"
        f"👤 **USER:** @{user.username or user.id}\n"
        f"💰 **CREDITS:** {user_data['credits'] if user_data else 0}\n\n"
        f"🔍 **FEATURES:**\n"
        f"• Instagram Username Lookup\n"
        f"• Get Email & Phone Number\n"
        f"• Fast & Accurate Results\n\n"
        f"💡 **HOW TO USE:**\n"
        f"• Click SEARCH USERNAME\n"
        f"• Enter the username\n"
        f"• Get instant results!\n\n"
        f"📢 **CHANNELS:** @raxforpvt | @allaboutrax\n"
        f"👑 **OWNER:** {OWNER_USERNAME}\n"
        f"{'='*35}"
    )
    
    await update.message.reply_text(text, parse_mode='Markdown', reply_markup=get_main_keyboard())

async def handle_button_click(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    data = query.data
    
    user_id = query.from_user.id
    username = query.from_user.username or "No username"
    user = db.get_user(user_id)
    
    if not user:
        await query.edit_message_text("❌ Please use /start first", reply_markup=get_main_keyboard())
        return
    
    if user['is_blocked']:
        await query.edit_message_text("🚫 You are blocked! Contact @TEAMRAX0", reply_markup=get_main_keyboard())
        return
    
    # SEARCH
    if data == "search_start":
        context.user_data['waiting_for_search'] = True
        await query.edit_message_text(
            "🔍 **SEARCH USERNAME**\n\n"
            "Please send me the Instagram username.\n\n"
            "📝 **Example:** `teamrax0`\n\n"
            "⚠️ **Cost:** 1 Credit per search\n\n"
            "Type /cancel to cancel.",
            parse_mode='Markdown',
            reply_markup=get_back_keyboard()
        )
    
    # BUY CREDITS
    elif data == "buy":
        text = (
            f"💰 **BUY CREDITS** 💰\n\n"
            f"Select your package:\n\n"
            f"✨ 2 Credits = ₹{PRICES[2]}\n"
            f"✨ 5 Credits = ₹{PRICES[5]}\n"
            f"✨ 10 Credits = ₹{PRICES[10]}\n"
            f"💎 100,000,000 Credits = ₹{PRICES[100000000]} (UNLIMITED PACK!)\n\n"
            f"💳 **UPI ID:** `{UPI_ID}`\n"
            f"👤 **NAME:** {UPI_NAME}\n\n"
            f"📝 Select a package to proceed."
        )
        await query.edit_message_text(text, parse_mode='Markdown', reply_markup=get_buy_keyboard())
    
    # SELECT PACKAGE
    elif data.startswith("select_package_"):
        credits = int(data.split("_")[2])
        price = PRICES[credits]
        
        if credits == 100000000:
            package_text = "UNLIMITED PACKAGE (100M Credits)"
        else:
            package_text = f"{credits} Credits"
        
        text = (
            f"💳 **PACKAGE SELECTED**\n"
            f"{'='*35}\n\n"
            f"💰 **Package:** {package_text}\n"
            f"💵 **Price:** ₹{price}\n\n"
            f"📝 **CHOOSE OPTION:**\n\n"
            f"1️⃣ Contact Admin - Direct message @TEAMRAX0\n"
            f"2️⃣ Send Request - Auto-notify admin\n\n"
            f"💳 **UPI ID:** `{UPI_ID}`\n"
            f"👤 **Name:** {UPI_NAME}\n\n"
            f"⚠️ Include your User ID: `{user_id}` when paying"
        )
        
        await query.edit_message_text(text, parse_mode='Markdown', reply_markup=get_payment_options_keyboard(credits, price))
    
    # SEND PAYMENT REQUEST
    elif data.startswith("send_request_"):
        credits = int(data.split("_")[2])
        price = PRICES[credits]
        
        request_id = db.add_payment_request(user_id, username, credits, price)
        
        if credits == 100000000:
            package_text = "UNLIMITED (100M Credits)"
        else:
            package_text = f"{credits} Credits"
        
        admin_text = (
            f"💳 **NEW PAYMENT REQUEST**\n"
            f"{'='*35}\n\n"
            f"👤 **Username:** @{username}\n"
            f"🆔 **User ID:** `{user_id}`\n"
            f"💰 **Package:** {package_text}\n"
            f"💵 **Amount:** ₹{price}\n"
            f"📅 **Request ID:** #{request_id}\n"
            f"💳 **UPI:** {UPI_ID}\n\n"
            f"📝 **Actions:**"
        )
        
        admin_keyboard = [
            [
                InlineKeyboardButton("✅ APPROVE", callback_data=f"approve_req_{request_id}_{user_id}_{credits}"),
                InlineKeyboardButton("❌ REJECT", callback_data=f"reject_req_{request_id}_{user_id}")
            ]
        ]
        
        await context.bot.send_message(
            ADMIN_ID, 
            admin_text, 
            parse_mode='Markdown',
            reply_markup=InlineKeyboardMarkup(admin_keyboard)
        )
        
        user_text = (
            f"✅ **PAYMENT REQUEST SENT!**\n\n"
            f"💰 **Package:** {package_text}\n"
            f"💵 **Amount:** ₹{price}\n\n"
            f"📝 **NEXT STEPS:**\n\n"
            f"1️⃣ **Make Payment:**\n"
            f"   UPI ID: `{UPI_ID}`\n"
            f"   Name: {UPI_NAME}\n"
            f"   Amount: ₹{price}\n\n"
            f"2️⃣ **Send Screenshot:**\n"
            f"   Forward to @TEAMRAX0\n\n"
            f"3️⃣ **Include Your ID:**\n"
            f"   User ID: `{user_id}`\n\n"
            f"⏳ Credits will be added after verification\n\n"
            f"Thank you! 🎉"
        )
        
        await query.edit_message_text(user_text, parse_mode='Markdown', reply_markup=get_back_keyboard())
    
    # ACCOUNT
    elif data == "account":
        text = (
            f"👤 **MY ACCOUNT**\n"
            f"{'='*35}\n\n"
            f"🆔 **ID:** `{user_id}`\n"
            f"👤 **Username:** @{query.from_user.username or 'N/A'}\n"
            f"💰 **Credits:** {user['credits']}\n"
            f"🔍 **Searches:** {user['total_searches']}\n"
            f"👥 **Referrals:** {user['referral_count']}\n"
            f"📅 **Joined:** {user['created_at']}\n\n"
            f"{'='*35}"
        )
        await query.edit_message_text(text, parse_mode='Markdown', reply_markup=get_back_keyboard())
    
    # REFERRAL
    elif data == "referral":
        link = f"https://t.me/{BOT_USERNAME}?start=ref_{user_id}"
        if REFERRAL_CREDIT_THRESHOLD > 0:
            needed = REFERRAL_CREDIT_THRESHOLD - (user['referral_count'] % REFERRAL_CREDIT_THRESHOLD)
            if needed == 0:
                needed = REFERRAL_CREDIT_THRESHOLD
        else:
            needed = 0
        
        text = (
            f"📊 **REFERRAL PROGRAM**\n"
            f"{'='*35}\n\n"
            f"👥 **Your Referrals:** {user['referral_count']}\n"
            f"🎁 **Bonus:** {REFERRAL_CREDIT_AMOUNT} credit/{REFERRAL_CREDIT_THRESHOLD} referrals\n"
            f"⚡ **Next reward in:** {needed} referrals\n\n"
            f"🔗 **Your Referral Link:**\n"
            f"`{link}`\n\n"
            f"💡 Share link → Friends join → You earn credits!\n"
            f"🚀 Every {REFERRAL_CREDIT_THRESHOLD} referrals = {REFERRAL_CREDIT_AMOUNT} free credit!"
        )
        await query.edit_message_text(text, parse_mode='Markdown', reply_markup=get_referral_keyboard(link))
    
    # HELP
    elif data == "help":
        text = (
            f"📖 **HELP & SUPPORT**\n"
            f"{'='*35}\n\n"
            f"🔍 **SEARCH**\n"
            f"• Click SEARCH USERNAME\n"
            f"• Enter Instagram username\n"
            f"• Cost: 1 credit\n\n"
            f"💰 **BUY CREDITS**\n"
            f"• Click BUY CREDITS\n"
            f"• Select package:\n"
            f"  - 2 Credits = ₹60\n"
            f"  - 5 Credits = ₹150\n"
            f"  - 10 Credits = ₹300\n"
            f"  - UNLIMITED (100M) = ₹1299\n"
            f"• Choose option:\n"
            f"  - Contact Admin\n"
            f"  - Send Request\n"
            f"• Pay via UPI: `{UPI_ID}`\n\n"
            f"👥 **REFERRALS**\n"
            f"• Share your referral link\n"
            f"• Earn free credits!\n\n"
            f"📢 **SUPPORT:**\n"
            f"• Owner: {OWNER_USERNAME}\n"
            f"• Channel: @raxforpvt\n"
            f"• Updates: @allaboutrax\n"
            f"{'='*35}"
        )
        await query.edit_message_text(text, parse_mode='Markdown', reply_markup=get_back_keyboard())
    
    # CHANNELS
    elif data == "channels":
        text = (
            f"📢 **JOIN OUR CHANNELS**\n"
            f"{'='*35}\n\n"
            f"Stay updated with latest features!\n\n"
            f"📌 @raxforpvt - Main Channel\n"
            f"📌 @allaboutrax - Updates\n\n"
            f"Click buttons below to join:"
        )
        keyboard = [
            [InlineKeyboardButton("📢 JOIN @raxforpvt", url="https://t.me/raxforpvt")],
            [InlineKeyboardButton("📢 JOIN @allaboutrax", url="https://t.me/allaboutrax")],
            [InlineKeyboardButton("🏠 MAIN MENU", callback_data="back")]
        ]
        await query.edit_message_text(text, parse_mode='Markdown', reply_markup=InlineKeyboardMarkup(keyboard))
    
    # COPY LINK
    elif data.startswith("copy_"):
        link = data.replace("copy_", "")
        await query.answer("Link copied! Share with friends.", show_alert=True)
        await query.message.reply_text(
            f"🔗 **YOUR REFERRAL LINK:**\n`{link}`\n\n📋 Press and hold to copy",
            parse_mode='Markdown'
        )
    
    # BACK TO MAIN
    elif data == "back":
        user_data = db.get_user(user_id)
        text = (
            f"✨ **RAX LOOKUP BOT** ✨\n"
            f"{'='*35}\n\n"
            f"👤 **User:** @{query.from_user.username or user_id}\n"
            f"💰 **Credits:** {user_data['credits'] if user_data else '0'}\n\n"
            f"🔍 Click SEARCH USERNAME to start\n"
            f"💰 Click BUY CREDITS to purchase\n\n"
            f"📢 @raxforpvt | @allaboutrax\n"
            f"👑 {OWNER_USERNAME}"
        )
        await query.edit_message_text(text, parse_mode='Markdown', reply_markup=get_main_keyboard())

async def handle_search_input(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not context.user_data.get('waiting_for_search'):
        return
    
    username = update.message.text.strip()
    user_id = update.effective_user.id
    
    if username.lower() == '/cancel':
        context.user_data['waiting_for_search'] = False
        await update.message.reply_text("❌ Search cancelled!", reply_markup=get_main_keyboard())
        return
    
    if not username or len(username) < 3:
        await update.message.reply_text(
            "❌ **Invalid Username!**\n\nUsername must be at least 3 characters long.\n\nPlease try again:",
            parse_mode='Markdown', reply_markup=get_back_keyboard()
        )
        return
    
    if len(username) > 30:
        await update.message.reply_text(
            "❌ **Username too long!**\n\nMaximum 30 characters allowed.\n\nPlease try again:",
            parse_mode='Markdown', reply_markup=get_back_keyboard()
        )
        return
    
    user = db.get_user(user_id)
    if not user:
        await update.message.reply_text("❌ Please use /start first", reply_markup=get_main_keyboard())
        context.user_data['waiting_for_search'] = False
        return
    
    if user['credits'] < 1:
        await update.message.reply_text(
            f"❌ **Insufficient Credits!**\n\n💰 Your credits: {user['credits']}\n\nBuy more credits to continue searching!",
            parse_mode='Markdown', reply_markup=get_buy_keyboard()
        )
        context.user_data['waiting_for_search'] = False
        return
    
    if not db.update_credits(user_id, -1, 'search', f"Searched @{username}"):
        await update.message.reply_text("❌ Transaction failed! Please try again.", reply_markup=get_main_keyboard())
        context.user_data['waiting_for_search'] = False
        return
    
    msg = await update.message.reply_text(
        f"🔍 **Searching** `@{username}` **...**\n\n⏳ Please wait, fetching data from Instagram...",
        parse_mode='Markdown'
    )
    
    result = await lookup_username(username)
    db.increment_search(user_id)
    
    if "error" in result:
        db.update_credits(user_id, 1, 'refund', f"Refund for failed search @{username}")
        user_data = db.get_user(user_id)
        await msg.edit_text(
            f"{result['error']}\n\n💰 **1 credit refunded!**\n💳 **Your balance:** {user_data['credits'] if user_data else '0'} credits\n\n💡 **Tips:**\n• Check if username is correct\n• Try a different username\n• Contact {OWNER_USERNAME} for support",
            parse_mode='Markdown', reply_markup=get_after_search_keyboard()
        )
        context.user_data['waiting_for_search'] = False
        return
    
    if result.get("success") and "data" in result:
        data = result["data"]
        user_data = db.get_user(user_id)
        phone = data.get('phone', 'N/A')
        email = data.get('email', 'N/A')
        if email == 'None' or email == 'null':
            email = 'Not available'
        
        text = (
            f"✅ **LOOKUP SUCCESSFUL!**\n{'='*35}\n\n"
            f"🔹 **Username:** `@{data.get('username', username)}`\n"
            f"👤 **Full Name:** {data.get('full_name', 'N/A')}\n"
            f"📧 **Email:** `{email}`\n"
            f"📱 **Phone:** `{phone}`\n"
            f"✓ **Verified:** {'✅ Yes' if data.get('verified') else '❌ No'}\n\n{'='*35}\n"
            f"💰 **Credits Left:** {user_data['credits'] if user_data else '0'}\n\n"
            f"© {result.get('owner', '@TEAMRAX0')}"
        )
        await msg.edit_text(text, parse_mode='Markdown', reply_markup=get_after_search_keyboard())
    else:
        await msg.edit_text(
            f"❌ **Unexpected Response from API!**\n\nPlease try again later or contact {OWNER_USERNAME}\n\n💰 **1 credit refunded!**",
            parse_mode='Markdown', reply_markup=get_after_search_keyboard()
        )
        db.update_credits(user_id, 1, 'refund', f"Refund - API error @{username}")
    
    context.user_data['waiting_for_search'] = False

async def cancel_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if context.user_data.get('waiting_for_search'):
        context.user_data['waiting_for_search'] = False
        await update.message.reply_text("❌ Search cancelled!", reply_markup=get_main_keyboard())
    elif context.user_data.get('waiting_for_broadcast'):
        context.user_data['waiting_for_broadcast'] = False
        context.user_data['broadcast_data'] = None
        await update.message.reply_text("❌ Broadcast cancelled!", reply_markup=get_main_keyboard())
    elif context.user_data.get('admin_action'):
        context.user_data['admin_action'] = None
        await update.message.reply_text("❌ Action cancelled!", reply_markup=get_main_keyboard())
    else:
        await update.message.reply_text("Nothing to cancel!", reply_markup=get_main_keyboard())

# ==================== ADMIN HANDLERS ====================

async def admin_panel(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id != ADMIN_ID:
        await update.message.reply_text("🚫 Admin only!")
        return
    
    stats = db.get_user_count()
    pending = len(db.get_pending_requests())
    
    await update.message.reply_text(
        f"🔧 **ADMIN PANEL**\n\n📊 Users: {stats}\n⏳ Pending: {pending}\n\nSelect action:",
        parse_mode='Markdown', reply_markup=get_admin_keyboard()
    )

async def handle_admin_buttons(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    data = query.data
    
    if query.from_user.id != ADMIN_ID:
        await query.edit_message_text("🚫 Admin only!", reply_markup=get_back_keyboard())
        return
    
    if data == "admin_broadcast":
        await query.edit_message_text(
            "📢 **BROADCAST MESSAGE**\n\nPlease send me the message you want to broadcast to all users.\n\nType /cancel to cancel.",
            parse_mode='Markdown', reply_markup=get_back_keyboard()
        )
        context.user_data['waiting_for_broadcast'] = True
    
    elif data.startswith("approve_req_"):
        parts = data.split("_")
        request_id = int(parts[2])
        user_id = int(parts[3])
        credits = int(parts[4])
        user = db.get_user(user_id)
        
        if user and db.update_credits(user_id, credits, 'admin_approve', f"Approved {credits} credits"):
            db.update_request_status(request_id, 'approved')
            package_text = "UNLIMITED (100M Credits)" if credits == 100000000 else f"{credits} credits"
            await query.edit_message_text(f"✅ **APPROVED!**\n\nAdded {package_text} to user {user_id}\nNew balance: {user['credits'] + credits}",
                parse_mode='Markdown', reply_markup=get_back_keyboard())
            try:
                await context.bot.send_message(user_id, f"✅ **PAYMENT APPROVED!**\n\nAdded {package_text} to your account.\n💰 New balance: {user['credits'] + credits} credits\n\nThank you for your purchase! 🎉", parse_mode='Markdown')
            except: pass
            await context.bot.send_message(ADMIN_ID, f"✅ **PAYMENT APPROVED**\n\nUser: {user_id}\nCredits added: {credits}\nNew balance: {user['credits'] + credits}", parse_mode='Markdown')
    
    elif data.startswith("reject_req_"):
        parts = data.split("_")
        request_id = int(parts[2])
        user_id = int(parts[3])
        db.update_request_status(request_id, 'rejected')
        await query.edit_message_text(f"❌ **REJECTED!**\n\nPayment request for user {user_id} has been rejected.", parse_mode='Markdown', reply_markup=get_back_keyboard())
        try:
            await context.bot.send_message(user_id, f"❌ **PAYMENT REJECTED**\n\nYour payment request has been rejected.\nPlease contact {OWNER_USERNAME}", parse_mode='Markdown')
        except: pass
        await context.bot.send_message(ADMIN_ID, f"❌ **PAYMENT REJECTED**\n\nUser: {user_id}\nRequest ID: #{request_id}", parse_mode='Markdown')
    
    elif data == "admin_requests":
        requests = db.get_pending_requests()
        if not requests:
            await query.edit_message_text("📊 No pending requests!", reply_markup=get_back_keyboard())
            return
        for r in requests:
            package_text = "UNLIMITED (100M Credits)" if r['credits'] == 100000000 else f"{r['credits']} Credits"
            text = f"💳 **PAYMENT REQUEST #{r['id']}**\n{'='*35}\n\n👤 **User:** @{r['username']}\n🆔 **ID:** `{r['user_id']}`\n💰 **Package:** {package_text}\n💵 **Amount:** ₹{r['amount']}\n📅 **Time:** {r['created_at']}\n\n📝 **Actions:**"
            await query.message.reply_text(text, parse_mode='Markdown', reply_markup=get_approve_reject_keyboard(r['id'], r['user_id'], r['credits']))
        await query.delete()
    
    elif data == "admin_approve":
        await query.edit_message_text("✅ **APPROVE PAYMENT**\n\nSend: `approve user_id credits`\nExample: `approve 8020363454 10`\nFor unlimited: `approve user_id 100000000`\n\nType /cancel to cancel", parse_mode='Markdown')
        context.user_data['admin_action'] = 'approve'
    elif data == "admin_reject":
        await query.edit_message_text("❌ **REJECT PAYMENT**\n\nSend: `reject user_id`\nExample: `reject 8020363454`\n\nType /cancel to cancel", parse_mode='Markdown')
        context.user_data['admin_action'] = 'reject'
    elif data == "admin_block":
        await query.edit_message_text("🚫 **BLOCK USER**\n\nSend: `block user_id`\nExample: `block 8020363454`\n\nType /cancel to cancel", parse_mode='Markdown')
        context.user_data['admin_action'] = 'block'
    elif data == "admin_unblock":
        await query.edit_message_text("✅ **UNBLOCK USER**\n\nSend: `unblock user_id`\nExample: `unblock 8020363454`\n\nType /cancel to cancel", parse_mode='Markdown')
        context.user_data['admin_action'] = 'unblock'
    elif data == "admin_add":
        await query.edit_message_text("➕ **ADD CREDITS**\n\nSend: `add user_id credits`\nExample: `add 8020363454 50`\n\nType /cancel to cancel", parse_mode='Markdown')
        context.user_data['admin_action'] = 'addcredits'
    elif data == "admin_info":
        await query.edit_message_text("📊 **USER INFO**\n\nSend: `info user_id`\nExample: `info 8020363454`\n\nType /cancel to cancel", parse_mode='Markdown')
        context.user_data['admin_action'] = 'userinfo'
    elif data == "admin_allusers":
        users = db.get_all_users()
        if not users:
            await query.edit_message_text("📊 No users!", reply_markup=get_back_keyboard())
            return
        text = "👥 **ALL USERS**\n{'='*35}\n\n"
        for u in users:
            status = "🚫" if u['is_blocked'] else "✅"
            text += f"{status} `{u['user_id']}` - @{u['username'] or 'N/A'} - 💰 {u['credits']}\n"
        await query.edit_message_text(text, parse_mode='Markdown', reply_markup=get_back_keyboard())
    elif data == "admin_stats":
        total = db.get_user_count()
        users = db.get_all_users()
        total_credits = sum(u['credits'] for u in users)
        blocked = sum(1 for u in users if u['is_blocked'])
        pending = len(db.get_pending_requests())
        text = f"📈 **STATISTICS**\n{'='*35}\n\n👥 **Total Users:** {total}\n💰 **Total Credits:** {total_credits}\n🚫 **Blocked Users:** {blocked}\n✅ **Active Users:** {total - blocked}\n⏳ **Pending Requests:** {pending}\n💵 **Prices:** 2Cr=₹60 | 5Cr=₹150 | 10Cr=₹300 | UNLIMITED=₹1299\n\n💳 **UPI ID:** {UPI_ID}\n👑 **Owner:** {OWNER_USERNAME}"
        await query.edit_message_text(text, parse_mode='Markdown', reply_markup=get_back_keyboard())

async def handle_admin_input(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not context.user_data.get('admin_action'):
        return
    if update.effective_user.id != ADMIN_ID:
        return
    
    text = update.message.text.strip()
    action = context.user_data['admin_action']
    
    if text.lower() == '/cancel':
        context.user_data['admin_action'] = None
        await update.message.reply_text("❌ Cancelled!", reply_markup=get_main_keyboard())
        return
    
    try:
        if action == 'approve':
            parts = text.split()
            if len(parts) != 2:
                await update.message.reply_text("❌ Format: `approve user_id credits`", parse_mode='Markdown')
                return
            user_id, credits = int(parts[0]), int(parts[1])
            user = db.get_user(user_id)
            if not user:
                await update.message.reply_text(f"❌ User {user_id} not found!")
                return
            if db.update_credits(user_id, credits, 'admin_approve', f"Approved {credits} credits"):
                package_text = "UNLIMITED (100M Credits)" if credits == 100000000 else f"{credits} credits"
                await update.message.reply_text(f"✅ Added {package_text} to user {user_id}\nNew balance: {user['credits'] + credits}")
                try:
                    await context.bot.send_message(user_id, f"✅ **PAYMENT APPROVED!**\n\nAdded {package_text} to your account.\n💰 New balance: {user['credits'] + credits} credits\n\nThank you!", parse_mode='Markdown')
                except: pass
                await context.bot.send_message(ADMIN_ID, f"✅ **APPROVED**\n\nUser: {user_id}\nCredits: {credits}\nNew balance: {user['credits'] + credits}", parse_mode='Markdown')
        elif action == 'reject':
            user_id = int(text)
            await update.message.reply_text(f"✅ Rejected payment for user {user_id}")
            try:
                await context.bot.send_message(user_id, f"❌ **PAYMENT REJECTED**\n\nYour payment request has been rejected.\nPlease contact {OWNER_USERNAME}", parse_mode='Markdown')
            except: pass
            await context.bot.send_message(ADMIN_ID, f"❌ **REJECTED**\n\nUser: {user_id}", parse_mode='Markdown')
        elif action == 'block':
            user_id = int(text)
            if db.block_user(user_id):
                await update.message.reply_text(f"✅ Blocked user {user_id}")
                try:
                    await context.bot.send_message(user_id, "🚫 You have been blocked from using this bot!")
                except: pass
            else:
                await update.message.reply_text(f"❌ User {user_id} not found!")
        elif action == 'unblock':
            user_id = int(text)
            if db.unblock_user(user_id):
                await update.message.reply_text(f"✅ Unblocked user {user_id}")
                try:
                    await context.bot.send_message(user_id, "✅ You have been unblocked!")
                except: pass
            else:
                await update.message.reply_text(f"❌ User {user_id} not found!")
        elif action == 'addcredits':
            parts = text.split()
            if len(parts) != 2:
                await update.message.reply_text("❌ Format: `add user_id credits`", parse_mode='Markdown')
                return
            user_id, amount = int(parts[0]), int(parts[1])
            user = db.get_user(user_id)
            if not user:
                await update.message.reply_text(f"❌ User {user_id} not found!")
                return
            if db.update_credits(user_id, amount, 'admin_add', f"Added {amount} credits"):
                await update.message.reply_text(f"✅ Added {amount} credits to user {user_id}\nNew balance: {user['credits'] + amount}")
                try:
                    await context.bot.send_message(user_id, f"➕ **CREDITS ADDED!**\n\nAdmin added {amount} credits to your account.\n💰 New balance: {user['credits'] + amount} credits", parse_mode='Markdown')
                except: pass
                await context.bot.send_message(ADMIN_ID, f"➕ **CREDITS ADDED**\n\nUser: {user_id}\nAmount: {amount}\nNew balance: {user['credits'] + amount}", parse_mode='Markdown')
        elif action == 'userinfo':
            user_id = int(text)
            user = db.get_user(user_id)
            if not user:
                await update.message.reply_text(f"❌ User {user_id} not found!")
                return
            text = f"📊 **USER INFO**\n{'='*35}\n\n🆔 **ID:** `{user['user_id']}`\n👤 **Username:** @{user['username'] or 'N/A'}\n💰 **Credits:** {user['credits']}\n🔍 **Searches:** {user['total_searches']}\n👥 **Referrals:** {user['referral_count']}\n🚫 **Blocked:** {'Yes' if user['is_blocked'] else 'No'}\n📅 **Joined:** {user['created_at']}"
            await update.message.reply_text(text, parse_mode='Markdown')
    except ValueError:
        await update.message.reply_text("❌ Invalid input!")
    
    context.user_data['admin_action'] = None

async def handle_broadcast_input(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not context.user_data.get('waiting_for_broadcast'):
        return
    if update.effective_user.id != ADMIN_ID:
        return
    
    message = update.message
    user_ids = db.get_all_user_ids()
    if not user_ids:
        await update.message.reply_text("❌ No users found to broadcast!")
        context.user_data['waiting_for_broadcast'] = False
        return
    
    broadcast_data = {'type': None, 'content': None, 'caption': None}
    if message.text:
        broadcast_data['type'] = 'text'
        broadcast_data['content'] = message.text
    elif message.photo:
        broadcast_data['type'] = 'photo'
        broadcast_data['content'] = message.photo[-1].file_id
        broadcast_data['caption'] = message.caption
    elif message.document:
        broadcast_data['type'] = 'document'
        broadcast_data['content'] = message.document.file_id
        broadcast_data['caption'] = message.caption
    elif message.video:
        broadcast_data['type'] = 'video'
        broadcast_data['content'] = message.video.file_id
        broadcast_data['caption'] = message.caption
    
    context.user_data['broadcast_data'] = broadcast_data
    context.user_data['broadcast_user_count'] = len(user_ids)
    
    confirm_keyboard = [[InlineKeyboardButton("✅ YES, SEND", callback_data="confirm_broadcast"), InlineKeyboardButton("❌ NO, CANCEL", callback_data="back")]]
    await update.message.reply_text(f"📢 **BROADCAST CONFIRMATION**\n\n📊 **Total Users:** {len(user_ids)}\n\n⚠️ Are you sure you want to send this message to all users?\n\nSelect an option below:", parse_mode='Markdown', reply_markup=InlineKeyboardMarkup(confirm_keyboard))

async def confirm_broadcast(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    if query.from_user.id != ADMIN_ID:
        return
    
    broadcast_data = context.user_data.get('broadcast_data')
    user_ids = db.get_all_user_ids()
    if not broadcast_data:
        await query.edit_message_text("❌ No broadcast message found!", reply_markup=get_back_keyboard())
        return
    
    success_count = fail_count = 0
    status_msg = await query.edit_message_text(f"📢 **BROADCAST STARTED**\n\nTotal users: {len(user_ids)}\nSending... ⏳", parse_mode='Markdown')
    
    for user_id in user_ids:
        try:
            if broadcast_data['type'] == 'text':
                await context.bot.send_message(user_id, broadcast_data['content'], parse_mode='Markdown')
            elif broadcast_data['type'] == 'photo':
                await context.bot.send_photo(user_id, broadcast_data['content'], caption=broadcast_data['caption'], parse_mode='Markdown')
            elif broadcast_data['type'] == 'document':
                await context.bot.send_document(user_id, broadcast_data['content'], caption=broadcast_data['caption'], parse_mode='Markdown')
            elif broadcast_data['type'] == 'video':
                await context.bot.send_video(user_id, broadcast_data['content'], caption=broadcast_data['caption'], parse_mode='Markdown')
            success_count += 1
        except Exception as e:
            fail_count += 1
            logger.error(f"Failed to send to {user_id}: {e}")
        await asyncio.sleep(0.05)
    
    await status_msg.edit_text(f"✅ **BROADCAST COMPLETED**\n\n📊 **STATISTICS:**\n├ Total Users: {len(user_ids)}\n├ Sent Successfully: {success_count}\n└ Failed: {fail_count}\n\nBroadcast message has been sent!", parse_mode='Markdown', reply_markup=get_back_keyboard())
    context.user_data['waiting_for_broadcast'] = False
    context.user_data['broadcast_data'] = None

async def error_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    logger.error(f"Error: {context.error}")
    if update and update.effective_message:
        await update.effective_message.reply_text("❌ An error occurred! Please try again.\n\nIf problem persists, contact @TEAMRAX0", reply_markup=get_main_keyboard())

# ==================== MAIN ====================

def main():
    app = Application.builder().token(BOT_TOKEN).build()
    
    app.add_handler(CommandHandler("start", start_command))
    app.add_handler(CommandHandler("cancel", cancel_command))
    app.add_handler(CommandHandler("admin", admin_panel))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_search_input))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_admin_input))
    app.add_handler(MessageHandler(filters.PHOTO | filters.Document.ALL | filters.VIDEO, handle_broadcast_input))
    app.add_handler(CallbackQueryHandler(handle_button_click, pattern="^(search_start|buy|account|referral|help|channels|back|select_package_|send_request_|copy_)"))
    app.add_handler(CallbackQueryHandler(handle_admin_buttons, pattern="^(admin_|approve_req_|reject_req_|confirm_broadcast)"))
    app.add_error_handler(error_handler)
    
    logger.info("✅ Bot started successfully with ALL FEATURES!")
    logger.info(f"📁 Database: {DATABASE_FILE}")
    logger.info(f"💰 Prices: 2/₹60, 5/₹150, 10/₹300, Unlimited/₹1299")
    
    app.run_polling(allowed_updates=Update.ALL_TYPES)

if __name__ == "__main__":
    main()

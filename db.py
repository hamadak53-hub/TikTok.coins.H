import aiosqlite
from config import DB_PATH

async def init_db():
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("PRAGMA journal_mode=WAL")
        await db.execute("""
        CREATE TABLE IF NOT EXISTS product_prices (
            product_code TEXT PRIMARY KEY,
            price INTEGER NOT NULL
        )""")
        await db.execute("""
        CREATE TABLE IF NOT EXISTS custom_products (
            product_code TEXT PRIMARY KEY,
            category TEXT NOT NULL,
            coins INTEGER NOT NULL,
            price INTEGER NOT NULL
        )""")
        await db.execute("""
        CREATE TABLE IF NOT EXISTS product_quantities (
            product_code TEXT PRIMARY KEY,
            coins INTEGER NOT NULL
        )""")
        await db.execute("""
        CREATE TABLE IF NOT EXISTS product_status (
            product_code TEXT PRIMARY KEY,
            enabled INTEGER NOT NULL DEFAULT 1
        )""")
        await db.execute("""
        CREATE TABLE IF NOT EXISTS customers (
            user_id INTEGER PRIMARY KEY,
            username TEXT,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP
        )""")
        await db.execute("""
        CREATE TABLE IF NOT EXISTS orders (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            username TEXT,
            tiktok_id TEXT NOT NULL,
            product_code TEXT NOT NULL,
            coins INTEGER NOT NULL,
            price INTEGER NOT NULL,
            payment_method TEXT NOT NULL,
            receipt_file_id TEXT,
            status TEXT NOT NULL DEFAULT 'pending',
            created_at TEXT DEFAULT CURRENT_TIMESTAMP
        )""")
        columns = await db.execute("PRAGMA table_info(orders)")
        order_columns = {row[1] for row in await columns.fetchall()}
        if "cost_egp" not in order_columns:
            await db.execute("ALTER TABLE orders ADD COLUMN cost_egp REAL")
        if "shipped_by" not in order_columns:
            await db.execute("ALTER TABLE orders ADD COLUMN shipped_by INTEGER")
        if "shipped_at" not in order_columns:
            await db.execute("ALTER TABLE orders ADD COLUMN shipped_at TEXT")
        if "fulfillment_method" not in order_columns:
            await db.execute("ALTER TABLE orders ADD COLUMN fulfillment_method TEXT")
        if "verification_method" not in order_columns:
            await db.execute("ALTER TABLE orders ADD COLUMN verification_method TEXT")
        await db.execute("""
        CREATE TABLE IF NOT EXISTS accounts (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            category TEXT NOT NULL,
            title TEXT NOT NULL,
            description TEXT,
            price INTEGER NOT NULL,
            photo_file_id TEXT,
            status TEXT NOT NULL DEFAULT 'available',
            created_at TEXT DEFAULT CURRENT_TIMESTAMP
        )""")
        await db.execute("""
        CREATE TABLE IF NOT EXISTS account_submissions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            username TEXT,
            category TEXT NOT NULL,
            title TEXT NOT NULL,
            description TEXT,
            price INTEGER NOT NULL,
            photo_file_id TEXT,
            status TEXT NOT NULL DEFAULT 'pending',
            created_at TEXT DEFAULT CURRENT_TIMESTAMP
        )""")
        await db.execute("""
        CREATE TABLE IF NOT EXISTS account_requests (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            account_id INTEGER NOT NULL,
            user_id INTEGER NOT NULL,
            username TEXT,
            status TEXT NOT NULL DEFAULT 'pending',
            created_at TEXT DEFAULT CURRENT_TIMESTAMP
        )""")
        await db.execute("""
        CREATE TABLE IF NOT EXISTS support_messages (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            admin_id INTEGER,
            message TEXT NOT NULL,
            direction TEXT NOT NULL,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP
        )""")
        await db.commit()

async def register_customer(user_id, username):
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("""
        INSERT INTO customers(user_id, username) VALUES(?, ?)
        ON CONFLICT(user_id) DO UPDATE SET username=excluded.username
        """, (user_id, username))
        await db.commit()

async def get_customer_count():
    """Return the number of unique Telegram users registered with the bot."""
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute("SELECT COUNT(*) FROM customers")
        row = await cur.fetchone()
        return int(row[0] or 0)

async def add_order(user_id, username, tiktok_id, product, payment_method, receipt_id, fulfillment_method=None):
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute("""
            SELECT c.cost_usdt,
                   COALESCE(
                       (SELECT SUM(quantity_usdt * price_egp) /
                               NULLIF(SUM(quantity_usdt), 0)
                        FROM usdt_purchase_history),
                       s.p2p_rate
                   )
            FROM product_supplier_costs c
            LEFT JOIN binance_pricing_settings s ON s.id=1
            WHERE c.product_code=?
        """, (product["code"],))
        cost_row = await cur.fetchone()
        cost_egp = None
        if cost_row and cost_row[0] is not None and cost_row[1] is not None:
            cost_egp = float(cost_row[0]) * float(cost_row[1])
        cur = await db.execute("""
        INSERT INTO orders(user_id, username, tiktok_id, product_code, coins,
        price, payment_method, receipt_file_id, cost_egp, fulfillment_method)
        VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (user_id, username, tiktok_id, product["code"], product["coins"],
              product["price"], payment_method, receipt_id, cost_egp, fulfillment_method))
        await db.commit()
        return cur.lastrowid

async def get_customer_orders(user_id, limit=10):
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            "SELECT * FROM orders WHERE user_id=? ORDER BY id DESC LIMIT ?",
            (user_id, limit))
        return await cur.fetchall()

async def get_financial_stats():
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute("""
            SELECT
                COALESCE(SUM(CASE WHEN status IN ('paid','processing','completed')
                                  THEN price ELSE 0 END), 0),
                COALESCE(SUM(CASE WHEN status IN ('paid','processing','completed')
                                  AND cost_egp IS NOT NULL THEN cost_egp ELSE 0 END), 0),
                SUM(CASE WHEN status IN ('paid','processing','completed')
                         AND cost_egp IS NULL THEN 1 ELSE 0 END),
                COUNT(CASE WHEN status IN ('paid','processing','completed') THEN 1 END)
            FROM orders
        """)
        revenue, known_cost, unknown_cost_orders, paid_orders = await cur.fetchone()
        return {
            "revenue": float(revenue or 0),
            "known_cost": float(known_cost or 0),
            "known_profit": float((revenue or 0) - (known_cost or 0)),
            "unknown_cost_orders": int(unknown_cost_orders or 0),
            "paid_orders": int(paid_orders or 0),
        }

async def get_order(order_id):
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute("SELECT * FROM orders WHERE id=?", (order_id,))
        return await cur.fetchone()

async def set_order_status(order_id, status):
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("UPDATE orders SET status=? WHERE id=?", (status, order_id))
        await db.commit()

async def set_order_fulfillment(order_id, fulfillment_method, verification_method):
    allowed = {
        "qr": ("QR Code", "QR"),
        "phone_code": ("رقم الهاتف", "كود تحقق"),
        "username_login": ("اسم المستخدم", "تسجيل دخول آمن"),
    }
    if fulfillment_method not in allowed:
        raise ValueError("Invalid fulfillment method")
    method_label, verification_label = allowed[fulfillment_method]
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            "UPDATE orders SET fulfillment_method=?, verification_method=? "
            "WHERE id=? AND status IN ('paid','processing')",
            (method_label, verification_label, int(order_id)))
        await db.commit()
        return cur.rowcount == 1

async def complete_order_shipment(order_id, admin_id):
    """Atomically mark a paid/in-progress order as shipped exactly once."""
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("BEGIN IMMEDIATE")
        cur = await db.execute(
            """UPDATE orders
               SET status='completed', shipped_by=?, shipped_at=CURRENT_TIMESTAMP
               WHERE id=? AND status IN ('paid','processing')""",
            (int(admin_id), int(order_id)))
        if cur.rowcount != 1:
            await db.rollback()
            return None
        cur = await db.execute("SELECT * FROM orders WHERE id=?", (int(order_id),))
        order = await cur.fetchone()
        await db.commit()
        return order

async def get_orders(limit=50, status=None):
    async with aiosqlite.connect(DB_PATH) as db:
        if status:
            cur = await db.execute(
                "SELECT * FROM orders WHERE status=? ORDER BY id DESC LIMIT ?",
                (status, limit))
        else:
            cur = await db.execute(
                "SELECT * FROM orders ORDER BY id DESC LIMIT ?", (limit,))
        return await cur.fetchall()

async def latest_orders(limit=10):
    return await get_orders(limit)

async def confirm_payment(order_id):
    await set_order_status(order_id, "paid")

async def reject_payment(order_id):
    await set_order_status(order_id, "rejected")

async def get_customers(limit=5000):
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            "SELECT user_id, username FROM customers ORDER BY created_at DESC LIMIT ?",
            (limit,))
        return await cur.fetchall()

async def get_dashboard_stats():
    async with aiosqlite.connect(DB_PATH) as db:
        stats = {}
        for key, query in {
            "orders": "SELECT COUNT(*) FROM orders",
            "pending": "SELECT COUNT(*) FROM orders WHERE status='pending'",
            "paid": "SELECT COUNT(*) FROM orders WHERE status='paid'",
            "customers": "SELECT COUNT(*) FROM customers",
            "accounts": "SELECT COUNT(*) FROM accounts",
        }.items():
            cur = await db.execute(query)
            stats[key] = (await cur.fetchone())[0]
        return stats

async def add_account(category, title, description, price, photo_file_id=None):
    category = str(category).strip().lower()
    if category not in ("pubg", "tiktok"):
        raise ValueError("category must be pubg or tiktok")
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute("""
        INSERT INTO accounts(category,title,description,price,photo_file_id)
        VALUES(?,?,?,?,?)
        """, (category, title, description, price, photo_file_id))
        await db.commit()
        return cur.lastrowid

async def get_accounts(category=None, available_only=True):
    async with aiosqlite.connect(DB_PATH) as db:
        sql = "SELECT * FROM accounts"
        args = []
        clauses = []
        if category:
            clauses.append("LOWER(TRIM(category))=?")
            args.append(str(category).strip().lower())
        if available_only:
            clauses.append("status='available'")
        if clauses:
            sql += " WHERE " + " AND ".join(clauses)
        sql += " ORDER BY id DESC"
        cur = await db.execute(sql, args)
        return await cur.fetchall()

async def get_account(account_id):
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute("SELECT * FROM accounts WHERE id=?", (account_id,))
        return await cur.fetchone()

async def set_account_status(account_id, status):
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("UPDATE accounts SET status=? WHERE id=?", (status, account_id))
        await db.commit()

async def request_account(account_id, user_id, username):
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            "SELECT status FROM accounts WHERE id=?", (account_id,))
        row = await cur.fetchone()
        if not row or row[0] != "available":
            return None
        cur = await db.execute("""
        INSERT INTO account_requests(account_id,user_id,username)
        VALUES(?,?,?)
        """, (account_id, user_id, username))
        await db.commit()
        return cur.lastrowid

async def get_account_requests(limit=30):
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute("""
        SELECT r.id, r.account_id, r.user_id, r.username, r.status,
               r.created_at, a.category, a.title, a.price
        FROM account_requests r JOIN accounts a ON a.id=r.account_id
        ORDER BY r.id DESC LIMIT ?
        """, (limit,))
        return await cur.fetchall()

async def save_support_message(user_id, message, direction, admin_id=None):
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("""
        INSERT INTO support_messages(user_id,admin_id,message,direction)
        VALUES(?,?,?,?)
        """, (user_id, admin_id, message, direction))
        await db.commit()


async def init_product_prices(products):
    async with aiosqlite.connect(DB_PATH) as db:
        for code, product in products.items():
            await db.execute("INSERT OR IGNORE INTO product_prices(product_code, price) VALUES(?, ?)", (code, int(product["price"])))
        await db.commit()

async def init_product_quantities(products):
    async with aiosqlite.connect(DB_PATH) as db:
        for code, product in products.items():
            await db.execute(
                "INSERT OR IGNORE INTO product_quantities(product_code, coins) VALUES(?, ?)",
                (code, int(product["coins"])))
        await db.commit()

async def get_product_quantities():
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute("SELECT product_code, coins FROM product_quantities")
        return {code: coins for code, coins in await cur.fetchall()}

async def set_product_quantity(product_code, coins):
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("""
        INSERT INTO product_quantities(product_code, coins) VALUES(?, ?)
        ON CONFLICT(product_code) DO UPDATE SET coins=excluded.coins
        """, (product_code, int(coins)))
        await db.execute(
            "UPDATE custom_products SET coins=? WHERE product_code=?",
            (int(coins), product_code))
        await db.commit()

async def get_product_prices():
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute("SELECT product_code, price FROM product_prices")
        return {code: price for code, price in await cur.fetchall()}

async def set_product_price(product_code, price):
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("INSERT INTO product_prices(product_code, price) VALUES(?, ?) ON CONFLICT(product_code) DO UPDATE SET price=excluded.price", (product_code, int(price)))
        await db.commit()

async def init_product_statuses(products):
    async with aiosqlite.connect(DB_PATH) as db:
        for code in products:
            await db.execute("INSERT OR IGNORE INTO product_status(product_code, enabled) VALUES(?, 1)", (code,))
        await db.commit()

async def add_custom_product(category, product):
    category = str(category).strip().lower()
    if category not in ("tiktok", "pubg"):
        raise ValueError("نوع المنتج غير صحيح.")
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute("SELECT 1 FROM custom_products WHERE product_code=?", (product["code"],))
        if await cur.fetchone():
            raise ValueError("الباقة موجودة بالفعل. غيّر الكمية أو احذف الباقة القديمة.")
        await db.execute(
            "INSERT INTO custom_products(product_code, category, coins, price) VALUES(?,?,?,?)",
            (product["code"], category, int(product["coins"]), int(product["price"])))
        await db.execute("INSERT OR REPLACE INTO product_status(product_code, enabled) VALUES(?,1)", (product["code"],))
        await db.execute("INSERT OR REPLACE INTO product_prices(product_code, price) VALUES(?,?)", (product["code"], int(product["price"])))
        await db.commit()

async def get_custom_products():
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute("SELECT category, product_code, coins, price FROM custom_products ORDER BY coins")
        rows = await cur.fetchall()
        return [(category, {"code": code, "coins": coins, "price": price}) for category, code, coins, price in rows]

async def delete_custom_product(product_code):
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("DELETE FROM custom_products WHERE product_code=?", (product_code,))
        await db.execute("DELETE FROM product_prices WHERE product_code=?", (product_code,))
        await db.execute("DELETE FROM product_status WHERE product_code=?", (product_code,))
        await db.execute("DELETE FROM product_quantities WHERE product_code=?", (product_code,))
        await db.commit()

async def get_product_statuses():
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute("SELECT product_code, enabled FROM product_status")
        return {code: bool(enabled) for code, enabled in await cur.fetchall()}

async def set_product_status(product_code, enabled):
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("INSERT INTO product_status(product_code, enabled) VALUES(?, ?) ON CONFLICT(product_code) DO UPDATE SET enabled=excluded.enabled", (product_code, 1 if enabled else 0))
        await db.commit()


async def add_account_submission(user_id, username, category, title, description, price, photo_file_id=None):
    category = str(category).strip().lower()
    if category not in ("pubg", "tiktok"):
        raise ValueError("category must be pubg or tiktok")
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute("""
        INSERT INTO account_submissions(user_id, username, category, title, description, price, photo_file_id)
        VALUES(?,?,?,?,?,?,?)
        """, (user_id, username, category, title, description, int(price), photo_file_id))
        await db.commit()
        return cur.lastrowid

async def get_pending_account_submissions(limit=40):
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute("""
        SELECT id, user_id, username, category, title, description, price, photo_file_id, status
        FROM account_submissions WHERE status='pending' ORDER BY id DESC LIMIT ?
        """, (limit,))
        return await cur.fetchall()

async def review_account_submission(submission_id, approve=False):
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("BEGIN IMMEDIATE")
        cur = await db.execute("""
        SELECT user_id, category, title, description, price, photo_file_id, status
        FROM account_submissions WHERE id=?
        """, (submission_id,))
        row = await cur.fetchone()
        if not row or row[6] != "pending":
            await db.rollback()
            return None
        account_id = None
        if approve:
            cur = await db.execute("""
            INSERT INTO accounts(category, title, description, price, photo_file_id, status)
            VALUES(?,?,?,?,?,'available')
            """, row[1:6])
            account_id = cur.lastrowid
            status = "approved"
        else:
            status = "rejected"
        await db.execute("UPDATE account_submissions SET status=? WHERE id=?", (status, submission_id))
        await db.commit()
        return {"user_id": row[0], "account_id": account_id, "status": status}


# Binance P2P pricing configuration and per-product supplier costs.
async def init_binance_pricing():
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("""
        CREATE TABLE IF NOT EXISTS binance_pricing_settings (
            id INTEGER PRIMARY KEY CHECK (id=1),
            margin_percent REAL NOT NULL DEFAULT 10,
            p2p_rate REAL,
            rate_updated_at TEXT,
            last_error TEXT
        )""")
        await db.execute("""
        INSERT OR IGNORE INTO binance_pricing_settings(id, margin_percent)
        VALUES(1, 10)
        """)
        await db.execute("""
        CREATE TABLE IF NOT EXISTS usdt_purchase_history (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            quantity_usdt REAL NOT NULL CHECK(quantity_usdt > 0),
            price_egp REAL NOT NULL CHECK(price_egp > 0),
            created_at TEXT DEFAULT CURRENT_TIMESTAMP
        )""")
        await db.execute("""
        CREATE TABLE IF NOT EXISTS product_supplier_costs (
            product_code TEXT PRIMARY KEY,
            cost_usdt REAL,
            auto_enabled INTEGER NOT NULL DEFAULT 0
        )""")
        await db.execute("""
        CREATE TABLE IF NOT EXISTS binance_price_audit (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            product_code TEXT NOT NULL,
            old_price INTEGER NOT NULL,
            new_price INTEGER NOT NULL,
            cost_usdt REAL NOT NULL,
            p2p_rate REAL NOT NULL,
            margin_percent REAL NOT NULL,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP
        )""")
        await db.commit()

async def add_usdt_purchase(quantity_usdt, price_egp):
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("""
        CREATE TABLE IF NOT EXISTS usdt_purchase_history (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            quantity_usdt REAL NOT NULL CHECK(quantity_usdt > 0),
            price_egp REAL NOT NULL CHECK(price_egp > 0),
            created_at TEXT DEFAULT CURRENT_TIMESTAMP
        )""")
        await db.execute(
            "INSERT INTO usdt_purchase_history(quantity_usdt, price_egp) VALUES(?,?)",
            (float(quantity_usdt), float(price_egp)))
        await db.commit()

async def get_usdt_weighted_average():
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("""
        CREATE TABLE IF NOT EXISTS usdt_purchase_history (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            quantity_usdt REAL NOT NULL CHECK(quantity_usdt > 0),
            price_egp REAL NOT NULL CHECK(price_egp > 0),
            created_at TEXT DEFAULT CURRENT_TIMESTAMP
        )""")
        await db.execute("""
        CREATE TABLE IF NOT EXISTS usdt_inventory_state (
            id INTEGER PRIMARY KEY CHECK(id=1),
            reset_after_purchase_id INTEGER NOT NULL DEFAULT 0
        )""")
        await db.execute("INSERT OR IGNORE INTO usdt_inventory_state(id, reset_after_purchase_id) VALUES(1, 0)")
        cur = await db.execute("""
        SELECT SUM(quantity_usdt), SUM(quantity_usdt * price_egp),
               SUM(quantity_usdt * price_egp) / NULLIF(SUM(quantity_usdt), 0)
        FROM usdt_purchase_history
        WHERE id > (SELECT reset_after_purchase_id FROM usdt_inventory_state WHERE id=1)
        """)
        return await cur.fetchone()

async def reset_usdt_balance():
    """Zero the active USDT balance while preserving the complete purchase history."""
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("""
        CREATE TABLE IF NOT EXISTS usdt_inventory_state (
            id INTEGER PRIMARY KEY CHECK(id=1),
            reset_after_purchase_id INTEGER NOT NULL DEFAULT 0
        )""")
        cur = await db.execute("SELECT COALESCE(MAX(id), 0) FROM usdt_purchase_history")
        last_id = (await cur.fetchone())[0]
        await db.execute("""
        INSERT INTO usdt_inventory_state(id, reset_after_purchase_id) VALUES(1, ?)
        ON CONFLICT(id) DO UPDATE SET reset_after_purchase_id=excluded.reset_after_purchase_id
        """, (int(last_id),))
        await db.commit()
        return int(last_id)

async def get_binance_pricing_settings():
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            "SELECT margin_percent, p2p_rate, rate_updated_at, last_error "
            "FROM binance_pricing_settings WHERE id=1")
        return await cur.fetchone()

async def set_binance_margin(margin):
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "UPDATE binance_pricing_settings SET margin_percent=?, last_error=NULL WHERE id=1",
            (float(margin),))
        await db.commit()

async def set_binance_rate(rate, error=None):
    async with aiosqlite.connect(DB_PATH) as db:
        if error:
            await db.execute(
                "UPDATE binance_pricing_settings SET last_error=? WHERE id=1",
                (str(error)[:500],))
        else:
            await db.execute(
                "UPDATE binance_pricing_settings SET p2p_rate=?, rate_updated_at=CURRENT_TIMESTAMP, last_error=NULL WHERE id=1",
                (float(rate),))
        await db.commit()

async def get_product_supplier_costs():
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            "SELECT product_code, cost_usdt, auto_enabled FROM product_supplier_costs")
        return {code: {"cost_usdt": cost, "auto_enabled": bool(enabled)}
                for code, cost, enabled in await cur.fetchall()}

async def set_product_supplier_cost(product_code, cost_usdt):
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("""
        INSERT INTO product_supplier_costs(product_code, cost_usdt, auto_enabled)
        VALUES(?,?,0)
        ON CONFLICT(product_code) DO UPDATE SET cost_usdt=excluded.cost_usdt
        """, (product_code, float(cost_usdt)))
        await db.commit()

async def toggle_product_auto_price(product_code):
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            "SELECT cost_usdt, auto_enabled FROM product_supplier_costs WHERE product_code=?",
            (product_code,))
        row = await cur.fetchone()
        if not row or row[0] is None:
            return None
        enabled = 0 if row[1] else 1
        await db.execute(
            "UPDATE product_supplier_costs SET auto_enabled=? WHERE product_code=?",
            (enabled, product_code))
        await db.commit()
        return bool(enabled)

async def save_binance_product_price(product_code, old_price, new_price, cost, rate, margin):
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("""
        INSERT INTO product_prices(product_code, price) VALUES(?,?)
        ON CONFLICT(product_code) DO UPDATE SET price=excluded.price
        """, (product_code, int(new_price)))
        await db.execute("""
        INSERT INTO binance_price_audit(product_code,old_price,new_price,cost_usdt,p2p_rate,margin_percent)
        VALUES(?,?,?,?,?,?)
        """, (product_code, int(old_price), int(new_price), float(cost), float(rate), float(margin)))
        await db.commit()

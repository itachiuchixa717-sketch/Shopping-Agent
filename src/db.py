import sqlite3
from datetime import datetime, timezone
from .config import db_path

def now():
    return datetime.now(timezone.utc).isoformat()

class ClosingConnection(sqlite3.Connection):
    def __exit__(self, exc_type, exc_value, traceback):
        try:
            return super().__exit__(exc_type, exc_value, traceback)
        finally:
            self.close()

def connect():
    p = db_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    c = sqlite3.connect(p, factory=ClosingConnection)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA foreign_keys=ON")
    return c

SCHEMA = """
CREATE TABLE IF NOT EXISTS jobs(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  name TEXT NOT NULL,
  query TEXT NOT NULL,
  countries TEXT,
  max_price REAL,
  currency TEXT,
  condition_text TEXT,
  payment TEXT DEFAULT 'USDT',
  active INTEGER NOT NULL DEFAULT 1,
  auto_outreach INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS leads(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  job_id INTEGER,
  title TEXT,
  url TEXT,
  source_domain TEXT,
  country TEXT,
  price_text TEXT,
  seller_name TEXT,
  telegram_username TEXT,
  email TEXT,
  whatsapp TEXT,
  snippet TEXT,
  status TEXT NOT NULL DEFAULT 'new',
  dialogue_stage TEXT NOT NULL DEFAULT 'new',
  wallet_address TEXT,
  wallet_network TEXT,
  created_at TEXT NOT NULL,
  UNIQUE(job_id, url),
  FOREIGN KEY(job_id) REFERENCES jobs(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS outbound_messages(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  lead_id INTEGER NOT NULL,
  channel TEXT NOT NULL,
  account_key TEXT NOT NULL,
  body TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'pending',
  is_followup INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL,
  approved_at TEXT,
  sent_at TEXT,
  error TEXT,
  external_id TEXT,
  FOREIGN KEY(lead_id) REFERENCES leads(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS inbound_messages(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  lead_id INTEGER,
  channel TEXT NOT NULL,
  account_key TEXT NOT NULL,
  sender_ref TEXT,
  body TEXT NOT NULL,
  processed INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL,
  external_id TEXT,
  FOREIGN KEY(lead_id) REFERENCES leads(id) ON DELETE SET NULL
);
"""

def init_db():
    with connect() as c:
        c.executescript(SCHEMA)

def add_job(name, query, countries=None, max_price=None, currency="USD",
            condition_text="new", payment="USDT", auto_outreach=False):
    with connect() as c:
        cur = c.execute(
            """INSERT INTO jobs(name,query,countries,max_price,currency,condition_text,payment,auto_outreach,created_at)
               VALUES(?,?,?,?,?,?,?,?,?)""",
            (name,query,countries,max_price,currency,condition_text,payment,int(auto_outreach),now())
        )
        return cur.lastrowid

def list_jobs():
    with connect() as c:
        return c.execute("SELECT * FROM jobs ORDER BY id").fetchall()

def get_job(job_id):
    with connect() as c:
        return c.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()

def add_lead(**kw):
    with connect() as c:
        try:
            cur = c.execute(
                """INSERT INTO leads(job_id,title,url,source_domain,country,price_text,seller_name,
                telegram_username,email,whatsapp,snippet,created_at)
                VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""",
                (kw.get("job_id"),kw.get("title"),kw.get("url"),kw.get("source_domain"),
                 kw.get("country"),kw.get("price_text"),kw.get("seller_name"),
                 kw.get("telegram_username"),kw.get("email"),kw.get("whatsapp"),
                 kw.get("snippet"),now())
            )
            return cur.lastrowid
        except sqlite3.IntegrityError:
            return None

def list_leads(job_id=None, status=None):
    sql = "SELECT l.*, j.name job_name FROM leads l LEFT JOIN jobs j ON j.id=l.job_id WHERE 1=1"
    args=[]
    if job_id is not None:
        sql += " AND l.job_id=?"; args.append(job_id)
    if status:
        sql += " AND l.status=?"; args.append(status)
    sql += " ORDER BY l.id DESC"
    with connect() as c:
        return c.execute(sql,args).fetchall()

def get_lead(lead_id):
    with connect() as c:
        return c.execute("SELECT * FROM leads WHERE id=?", (lead_id,)).fetchone()

def find_lead_by_telegram(username):
    if not username:
        return None
    username=username.lstrip("@").lower()
    with connect() as c:
        return c.execute(
            "SELECT * FROM leads WHERE lower(telegram_username)=? ORDER BY id DESC LIMIT 1",
            (username,)
        ).fetchone()

def queue_outbound(lead_id, channel, account_key, body, approved=False, is_followup=False):
    st = "approved" if approved else "pending"
    approved_at = now() if approved else None
    with connect() as c:
        cur=c.execute(
            """INSERT INTO outbound_messages(lead_id,channel,account_key,body,status,is_followup,created_at,approved_at)
               VALUES(?,?,?,?,?,?,?,?)""",
            (lead_id,channel,account_key,body,st,int(is_followup),now(),approved_at)
        )
        return cur.lastrowid

def list_outbound(status=None):
    sql="""SELECT o.*, l.title, l.url, l.telegram_username, l.email
           FROM outbound_messages o JOIN leads l ON l.id=o.lead_id"""
    args=[]
    if status:
        sql += " WHERE o.status=?"; args=[status]
    sql += " ORDER BY o.id"
    with connect() as c:
        return c.execute(sql,args).fetchall()

def approve_outbound(mid=None, all_pending=False):
    with connect() as c:
        if all_pending:
            cur=c.execute("UPDATE outbound_messages SET status='approved',approved_at=? WHERE status='pending'",(now(),))
        else:
            cur=c.execute("UPDATE outbound_messages SET status='approved',approved_at=? WHERE id=? AND status='pending'",(now(),mid))
        return cur.rowcount

def approved_outbound():
    return list_outbound("approved")

def mark_outbound(mid,status,error=None,external_id=None):
    with connect() as c:
        if status=="sent":
            c.execute("UPDATE outbound_messages SET status=?,sent_at=?,error=?,external_id=? WHERE id=?",
                      (status,now(),error,external_id,mid))
        else:
            c.execute("UPDATE outbound_messages SET status=?,error=? WHERE id=?",(status,error,mid))

def save_inbound(lead_id,channel,account_key,sender_ref,body,external_id=None):
    with connect() as c:
        cur=c.execute(
            """INSERT INTO inbound_messages(lead_id,channel,account_key,sender_ref,body,created_at,external_id)
               VALUES(?,?,?,?,?,?,?)""",
            (lead_id,channel,account_key,sender_ref,body,now(),external_id)
        )
        return cur.lastrowid

def list_inbound(unprocessed_only=False):
    sql="SELECT i.*, l.title FROM inbound_messages i LEFT JOIN leads l ON l.id=i.lead_id"
    if unprocessed_only:
        sql += " WHERE i.processed=0"
    sql += " ORDER BY i.id DESC"
    with connect() as c:
        return c.execute(sql).fetchall()

def set_lead_stage(lead_id, stage, status=None, wallet_address=None, wallet_network=None):
    fields=["dialogue_stage=?"]; args=[stage]
    if status is not None: fields.append("status=?"); args.append(status)
    if wallet_address is not None: fields.append("wallet_address=?"); args.append(wallet_address)
    if wallet_network is not None: fields.append("wallet_network=?"); args.append(wallet_network)
    args.append(lead_id)
    with connect() as c:
        c.execute(f"UPDATE leads SET {', '.join(fields)} WHERE id=?",args)

def mark_inbound_processed(iid):
    with connect() as c:
        c.execute("UPDATE inbound_messages SET processed=1 WHERE id=?",(iid,))

def claim_approved(mid):
    with connect() as c:
        cur=c.execute("UPDATE outbound_messages SET status='sending' WHERE id=? AND status='approved'",(mid,))
        if cur.rowcount != 1:return None
        return c.execute("""SELECT o.*, l.title,l.url,l.telegram_username,l.email
                           FROM outbound_messages o JOIN leads l ON l.id=o.lead_id
                           WHERE o.id=?""",(mid,)).fetchone()

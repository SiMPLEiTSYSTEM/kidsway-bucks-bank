"""KidsWay Bucks Bank. Python standard library only; one server, local SQLite."""
import base64
import csv
import hashlib
import hmac
import html
import io
import json
import os
from pathlib import Path
import re
import secrets
import sqlite3
import tempfile
from functools import wraps
import threading
import time
import zipfile
from contextlib import contextmanager
from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit
from xml.sax.saxutils import escape

ROOT = Path(__file__).resolve().parent
DATA = Path(os.environ.get('DATA_DIR', str(ROOT / 'data')))
DB = DATA / 'bank.sqlite3'
PASSWORD = os.environ.get('BANK_PASSWORD', '')
if os.environ.get('BANK_PASSWORD_FILE'):
    PASSWORD = Path(os.environ['BANK_PASSWORD_FILE']).read_text().strip()
LOCK = threading.RLock()
FAILURES = {}
APP_VERSION = '1.4.1'
BANK_TIMEZONE = os.environ.get('BANK_TIMEZONE','America/New_York')
GRADES = ['preschool','pre-k','K','1','2','3','4','5','6']
KID_ADDITIONS = {
    'birth_date': "TEXT NOT NULL DEFAULT ''",
    'grade': "TEXT NOT NULL DEFAULT '' CHECK(grade IN ('','preschool','pre-k','K','1','2','3','4','5','6'))",
    'status': "TEXT NOT NULL DEFAULT 'active' CHECK(status IN ('active','inactive','graduated'))",
    'inactive_reason': "TEXT NOT NULL DEFAULT ''",
    'graduated_at': "TEXT NOT NULL DEFAULT ''",
    'graduation_balance': 'INTEGER CHECK(graduation_balance>=0)',
    'last_promotion_cycle': "TEXT NOT NULL DEFAULT ''"
}
STUDENT_TABLES = ('promotion_runs','graduations')
STATE_EPOCH = secrets.token_hex(16)
RESTORE_KEY = secrets.token_bytes(32)
MAX_BACKUP = 20_000_000
SCANNER_SHA256 = 'b5ad3df920738ca7adcb74508d7e6b6a5b9024993fb9a0c702da1ad8964eca07'


def validate_assets():
    for name in ('index.html','app.js','students.js','camera.js','style.css','scanner-decoder.js'):
        if not (ROOT/'static'/name).is_file():
            raise RuntimeError(f'Incomplete application: static/{name} is missing. Deploy the complete project and rebuild the image.')
    if hashlib.sha256((ROOT/'static'/'scanner-decoder.js').read_bytes()).hexdigest() != SCANNER_SHA256:
        raise RuntimeError('Scanner decoder does not match the packaged version. Deploy the complete project and rebuild the image.')


def now():
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


def ministry_today():
    try:
        return datetime.now(ZoneInfo(BANK_TIMEZONE)).date()
    except ZoneInfoNotFoundError:
        return datetime.now().astimezone().date()


def birthday_value(value):
    if value=='':return ''
    try:
        parsed=date.fromisoformat(value)
        if parsed.isoformat()!=value or parsed.year<1900 or parsed>ministry_today():raise ValueError()
    except (ValueError,TypeError):
        raise Problem('Enter a birthday from 1900 through today, or leave it blank.')
    return value


def birthday_info(value,today=None):
    if not value:return {'age':None,'birthday_in_days':None,'birthday_turning':None}
    today=today or ministry_today()
    born=date.fromisoformat(value)
    def anniversary(year):
        try:return born.replace(year=year)
        except ValueError:return date(year,2,28)
    this_year=anniversary(today.year)
    age=today.year-born.year-(today<this_year)
    next_birthday=this_year if this_year>=today else anniversary(today.year+1)
    return {'age':age,'birthday_in_days':(next_birthday-today).days,'birthday_turning':next_birthday.year-born.year}


def student_fields(p,existing=None):
    existing=existing or {}
    birthday=birthday_value(p.get('birth_date',existing.get('birth_date','')))
    grade=p.get('grade',existing.get('grade',''))
    status=p.get('status',existing.get('status','active'))
    if grade not in ['']+GRADES:raise Problem('Choose a valid grade.')
    if status not in ('active','inactive','graduated'):raise Problem('Choose a valid account status.')
    if status=='graduated':grade='6'
    if grade=='6' and status=='active':raise Problem('Students beyond 5th grade must be graduated or inactive. Choose a lower grade to reactivate this account.')
    reason=text_field({'inactive_reason':p.get('inactive_reason',existing.get('inactive_reason',''))},'inactive_reason',200,False)
    if status=='inactive' and not reason:raise Problem('Add a reason for making this account inactive.')
    return birthday,grade,status,reason if status=='inactive' else ''


def record_graduation(db,kid_id,operator,cycle=''):
    kid=db.execute('SELECT balance FROM kids WHERE id=?',(kid_id,)).fetchone()
    stamp=now()
    db.execute('UPDATE kids SET graduated_at=?,graduation_balance=? WHERE id=?',(stamp,kid['balance'],kid_id))
    db.execute('INSERT INTO graduations VALUES(?,?,?,?,?,?)',(secrets.token_hex(16),kid_id,cycle,stamp,kid['balance'],operator))


def school_cycle(value):
    if not isinstance(value,str) or not re.fullmatch(r'20\d{2}-20\d{2}',value) or int(value[5:])!=int(value[:4])+1:
        raise Problem('Enter the destination school year as YYYY-YYYY, such as 2027-2028.')
    return value


def promotion_plan(db,cycle):
    cycle=school_cycle(cycle)
    if db.execute('SELECT 1 FROM promotion_runs WHERE cycle=?',(cycle,)).fetchone():
        raise Problem('This school year has already been promoted. Each school year can be applied only once.',409)
    latest=db.execute('SELECT max(cycle) FROM promotion_runs').fetchone()[0]
    if latest and cycle<latest:raise Problem('Choose a school year after the last promotion.',409)
    moves,missing=[],[]
    for row in db.execute("SELECT id,name,grade,balance FROM kids WHERE status='active' ORDER BY name COLLATE NOCASE"):
        k=dict(row)
        if not k['grade']:
            missing.append(k);continue
        if k['grade']=='6':raise Problem('An active account has a grade beyond KidsWay. Correct its status before promoting.')
        moves.append({**k,'next_grade':GRADES[GRADES.index(k['grade'])+1],'graduates':k['grade']=='5'})
    return {'cycle':cycle,'moves':moves,'missing':missing,'promoted':len(moves),'graduated':sum(m['graduates'] for m in moves),'inactive_skipped':db.execute("SELECT count(*) FROM kids WHERE status!='active'").fetchone()[0]}


def preview_promotion(cycle):
    with LOCK,connect() as db:
        plan=promotion_plan(db,cycle)
        if not plan['moves']:raise Problem('There are no active students with a grade to promote.')
        payload=json.dumps({'purpose':'promotion','cycle':cycle,'revision':revision(db),'epoch':STATE_EPOCH,'expires':time.time()+900},sort_keys=True).encode()
        plan['token']=base64.urlsafe_b64encode(payload).decode()+'.'+hmac.new(RESTORE_KEY,payload,hashlib.sha256).hexdigest()
        return plan


def verify_promotion(db,p):
    cycle=school_cycle(p.get('cycle'))
    if p.get('confirmation')!=cycle:raise Problem('Type the destination school year to confirm promotion.')
    try:
        encoded,signature=p['token'].split('.')
        payload=base64.urlsafe_b64decode(encoded)
        if not hmac.compare_digest(signature,hmac.new(RESTORE_KEY,payload,hashlib.sha256).hexdigest()):raise ValueError()
        receipt=json.loads(payload)
        if receipt.get('purpose')!='promotion' or receipt['cycle']!=cycle or receipt['epoch']!=STATE_EPOCH or receipt['expires']<time.time():raise ValueError()
    except Exception:
        raise Problem('The promotion preview expired or changed. Preview it again.',409)
    if receipt['revision']!=revision(db):raise Problem('The bank changed after the preview. Review a fresh promotion preview before continuing.',409)
    return promotion_plan(db,cycle)


def synchronized(fn):
    @wraps(fn)
    def wrapped(*args, **kwargs):
        with LOCK:
            return fn(*args, **kwargs)
    return wrapped


def revision(db):
    row = db.execute("SELECT value FROM settings WHERE key='revision'").fetchone()
    return int(row[0]) if row else 0


class ClosingConnection(sqlite3.Connection):
    def __exit__(self, *args):
        try:
            return super().__exit__(*args)
        finally:
            self.close()


def connect():
    db = sqlite3.connect(DB, timeout=20, factory=ClosingConnection)
    db.row_factory = sqlite3.Row
    db.execute('PRAGMA foreign_keys=ON')
    return db


@contextmanager
def write():
    db = connect()
    try:
        db.execute('BEGIN IMMEDIATE')
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def add_cards(db, count):
    codes = []
    batch = secrets.token_hex(4)
    while len(codes) < count:
        code = str(secrets.randbelow(9_000_000_000) + 1_000_000_000)
        if db.execute('INSERT OR IGNORE INTO cards(code,batch,created) VALUES(?,?,?)', (code, batch, now())).rowcount:
            codes.append(code)
    return {'batch': batch, 'codes': codes}


def init():
    DATA.mkdir(parents=True, exist_ok=True)
    (DATA / 'branding').mkdir(exist_ok=True)
    with connect() as db:
        db.executescript('''
        CREATE TABLE IF NOT EXISTS kids(id TEXT PRIMARY KEY, name TEXT NOT NULL, group_name TEXT NOT NULL DEFAULT '', balance INTEGER NOT NULL DEFAULT 0 CHECK(balance>=0), version INTEGER NOT NULL DEFAULT 1, created TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS cards(code TEXT PRIMARY KEY, kid_id TEXT REFERENCES kids(id), status TEXT NOT NULL DEFAULT 'available' CHECK(status IN ('available','active','revoked')), batch TEXT NOT NULL, created TEXT NOT NULL);
        CREATE UNIQUE INDEX IF NOT EXISTS one_active_card ON cards(kid_id) WHERE status='active';
        CREATE TABLE IF NOT EXISTS ledger(id TEXT PRIMARY KEY, kid_id TEXT NOT NULL REFERENCES kids(id), delta INTEGER NOT NULL, balance_after INTEGER NOT NULL, reason TEXT NOT NULL, operator TEXT NOT NULL, created TEXT NOT NULL, reversal_of TEXT UNIQUE REFERENCES ledger(id));
        CREATE TABLE IF NOT EXISTS audit(id INTEGER PRIMARY KEY, action TEXT NOT NULL, kid_id TEXT, detail TEXT NOT NULL, operator TEXT NOT NULL, created TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS requests(key TEXT PRIMARY KEY, fingerprint TEXT NOT NULL, response TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY,value TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS sessions(token TEXT PRIMARY KEY,expires REAL NOT NULL);
        CREATE TABLE IF NOT EXISTS promotion_runs(cycle TEXT PRIMARY KEY,created TEXT NOT NULL,operator TEXT NOT NULL,details TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS graduations(id TEXT PRIMARY KEY,kid_id TEXT NOT NULL REFERENCES kids(id),cycle TEXT NOT NULL,graduated_at TEXT NOT NULL,balance INTEGER NOT NULL CHECK(balance>=0),operator TEXT NOT NULL);
        ''')
        db.execute('BEGIN IMMEDIATE')
        columns={row['name'] for row in db.execute('PRAGMA table_info(kids)')}
        for name,definition in KID_ADDITIONS.items():
            if name not in columns:db.execute('ALTER TABLE kids ADD COLUMN '+name+' '+definition)
        if not db.execute("SELECT 1 FROM settings WHERE key='initialized'").fetchone():
            add_cards(db, 500)
            db.execute("INSERT INTO settings VALUES('initialized','yes')")
        for k, v in {'title':'KidsWay Bucks Bank','welcome':'Big moments. Little rewards.','logo':'','splash':''}.items():
            db.execute('INSERT OR IGNORE INTO settings VALUES(?,?)', (k, v))
        # Remove retired bundled branding; privately uploaded images stay on the host.
        db.execute("UPDATE settings SET value='' WHERE key IN ('logo','splash') AND value IN ('/assets/logo.png','/assets/splash.jpg')")
        # Restarting the app invalidates sign-ins, including after changing a password.
        db.execute('DELETE FROM sessions')


class Problem(Exception):
    def __init__(self, message, status=400):
        self.message, self.status = message, status


def text_field(p, key, limit=100, required=True):
    value = p.get(key, '')
    if not isinstance(value, str) or len(value.strip()) > limit or (required and not value.strip()):
        raise Problem(f'Enter a valid {key.replace("_", " ")} (up to {limit} characters).')
    return value.strip()


def integer(p, key, lo, hi):
    v = p.get(key)
    if type(v) is not int or not lo <= v <= hi:
        raise Problem(f'{key} must be a whole number from {lo:,} to {hi:,}.')
    return v


def account(db, kid_id):
    row = db.execute("SELECT k.*, c.code FROM kids k LEFT JOIN cards c ON c.kid_id=k.id AND c.status='active' WHERE k.id=?", (kid_id,)).fetchone()
    if not row:
        raise Problem('Account not found.', 404)
    result = dict(row)
    result.update(birthday_info(result['birth_date']))
    result['is_active']=result['status']=='active'
    result['history'] = [dict(r) for r in db.execute('SELECT l.*, EXISTS(SELECT 1 FROM ledger r WHERE r.reversal_of=l.id) AS reversed FROM ledger l WHERE kid_id=? ORDER BY rowid DESC LIMIT 50', (kid_id,))]
    return result


def student_overview(db):
    birthdays=[]
    for row in db.execute("SELECT id,name,birth_date,grade FROM kids WHERE status='active' AND birth_date!=''"):
        kid=dict(row);kid.update(birthday_info(kid['birth_date']))
        if kid['birthday_in_days']<=14:birthdays.append(kid)
    today=ministry_today()
    year=today.year+(today.month>=8)
    return {'birthdays':sorted(birthdays,key=lambda k:(k['birthday_in_days'],k['name'].lower())),
            'suggested_cycle':f'{year}-{year+1}',
            'history':[dict(r) for r in db.execute('SELECT cycle,created,operator FROM promotion_runs ORDER BY cycle DESC')],
            'cycles':[r[0] for r in db.execute("SELECT DISTINCT cycle FROM graduations WHERE cycle!='' ORDER BY cycle DESC")],
            'promotion_recovery_available':(DATA/'recovery'/'promotion.zip').is_file()}


def require_version(db, p):
    kid = account(db, text_field(p, 'kid_id'))
    if p.get('version') != kid['version']:
        raise Problem('This account changed at another station. Open it again before continuing.', 409)
    return kid


def audit(db, action, kid, detail, operator):
    db.execute('INSERT INTO audit(action,kid_id,detail,operator,created) VALUES(?,?,?,?,?)', (action, kid, detail, operator, now()))


def entry(db, kid_id, delta, reason, operator, reversal=None):
    balance = db.execute('SELECT balance FROM kids WHERE id=?', (kid_id,)).fetchone()['balance'] + delta
    if balance < 0:
        raise Problem('Not enough KidsWay Bucks. No changes were made.', 409)
    if balance > 10_000_000:
        raise Problem('Balance limit exceeded.')
    db.execute('UPDATE kids SET balance=?,version=version+1 WHERE id=?', (balance, kid_id))
    db.execute('INSERT INTO ledger VALUES(?,?,?,?,?,?,?,?)', (secrets.token_hex(16), kid_id, delta, balance, reason, operator, now(), reversal))


@synchronized
def mutate(route, p, key):
    if not re.fullmatch(r'[a-zA-Z0-9_-]{16,100}', key):
        raise Problem('Missing transaction safety key.')
    fingerprint = hashlib.sha256((route + json.dumps(p, sort_keys=True)).encode()).hexdigest()
    with write() as db:
        old = db.execute('SELECT * FROM requests WHERE key=?', (key,)).fetchone()
        if old:
            if old['fingerprint'] != fingerprint:
                raise Problem('Safety key already used for a different request.', 409)
            return json.loads(old['response'])
        operator = text_field(p, 'operator', 60)
        if route == '/api/enroll':
            code = text_field(p, 'code', 10)
            row = db.execute('SELECT * FROM cards WHERE code=?', (code,)).fetchone()
            if not row or row['status'] != 'available':
                raise Problem('Choose a printed, available card. This card cannot be assigned.', 409)
            name = text_field(p, 'name', 100)
            group = text_field(p, 'group_name', 80, False)
            opening = integer(p, 'opening', 0, 100_000)
            birthday,grade,status,inactive_reason=student_fields(p)
            kid_id = secrets.token_hex(16)
            db.execute('INSERT INTO kids(id,name,group_name,created) VALUES(?,?,?,?)', (kid_id, name, group, now()))
            db.execute("UPDATE cards SET kid_id=?,status='active' WHERE code=?", (kid_id, code))
            if opening:
                entry(db, kid_id, opening, 'Opening balance', operator)
            db.execute('UPDATE kids SET birth_date=?,grade=?,status=?,inactive_reason=? WHERE id=?',(birthday,grade,status,inactive_reason,kid_id))
            if status=='graduated':record_graduation(db,kid_id,operator)
            audit(db, 'enroll', kid_id, code, operator)
            result = account(db, kid_id)
        elif route == '/api/transaction':
            kid = require_version(db, p)
            if not kid['is_active']:raise Problem('This account is inactive. Reactivate it before adding or spending Bucks.',409)
            delta = integer(p, 'delta', -100_000, 100_000)
            if delta == 0:
                raise Problem('Enter at least 1 Buck.')
            # Recheck the physical card, so a replaced card cannot post from a stale screen.
            if p.get('code') != kid['code']:
                raise Problem('This card was replaced. Scan the active card.', 409)
            entry(db, kid['id'], delta, text_field(p, 'reason', 200), operator)
            result = account(db, kid['id'])
        elif route == '/api/replace':
            kid = require_version(db, p)
            code = text_field(p, 'code', 10)
            card = db.execute('SELECT * FROM cards WHERE code=?', (code,)).fetchone()
            if not card or card['status'] != 'available':
                raise Problem('Replacement must be an available, unassigned card.', 409)
            db.execute("UPDATE cards SET status='revoked' WHERE kid_id=? AND status='active'", (kid['id'],))
            db.execute("UPDATE cards SET kid_id=?,status='active' WHERE code=?", (kid['id'], code))
            db.execute('UPDATE kids SET version=version+1 WHERE id=?', (kid['id'],))
            audit(db, 'replace', kid['id'], f'{kid["code"]} -> {code}', operator)
            result = account(db, kid['id'])
        elif route == '/api/edit':
            kid = require_version(db, p)
            name, group = text_field(p, 'name'), text_field(p, 'group_name', 80, False)
            birthday,grade,status,inactive_reason=student_fields(p,kid)
            audit(db, 'edit', kid['id'], json.dumps({'before':{field:kid[field] for field in ('name','group_name','birth_date','grade','status','inactive_reason')}, 'after':{'name':name,'group_name':group,'birth_date':birthday,'grade':grade,'status':status,'inactive_reason':inactive_reason}}), operator)
            db.execute('UPDATE kids SET name=?,group_name=?,birth_date=?,grade=?,status=?,inactive_reason=?,version=version+1 WHERE id=?', (name,group,birthday,grade,status,inactive_reason,kid['id']))
            if status=='graduated' and kid['status']!='graduated':record_graduation(db,kid['id'],operator)
            result = account(db, kid['id'])
        elif route == '/api/promotions/apply':
            plan=verify_promotion(db,p)
            recovery=DATA/'recovery';recovery.mkdir(exist_ok=True)
            temp=recovery/'promotion.tmp'
            temp.write_bytes(backup_bytes());temp.replace(recovery/'promotion.zip')
            for movement in plan['moves']:
                status='graduated' if movement['graduates'] else 'active'
                db.execute('UPDATE kids SET grade=?,status=?,inactive_reason=\'\',last_promotion_cycle=?,version=version+1 WHERE id=?',(movement['next_grade'],status,plan['cycle'],movement['id']))
                if movement['graduates']:record_graduation(db,movement['id'],operator,plan['cycle'])
                audit(db,'promote',movement['id'],json.dumps({'cycle':plan['cycle'],'from':movement['grade'],'to':movement['next_grade'],'graduated':movement['graduates']}),operator)
            db.execute('INSERT INTO promotion_runs VALUES(?,?,?,?)',(plan['cycle'],now(),operator,json.dumps(plan)))
            result=plan
        elif route == '/api/reverse':
            kid = require_version(db, p)
            tx = db.execute('SELECT * FROM ledger WHERE id=? AND kid_id=?', (text_field(p, 'transaction_id'), kid['id'])).fetchone()
            if not tx or tx['reversal_of'] or db.execute('SELECT 1 FROM ledger WHERE reversal_of=?', (tx['id'],)).fetchone():
                raise Problem('This transaction cannot be reversed.', 409)
            reason = text_field(p, 'reason', 150)
            entry(db, kid['id'], -tx['delta'], 'Correction: ' + reason, operator, tx['id'])
            result = account(db, kid['id'])
        elif route == '/api/cards/generate':
            result = add_cards(db, integer(p, 'count', 1, 1000))
            audit(db, 'generate', None, result['batch'] + ': ' + str(len(result['codes'])), operator)
        elif route == '/api/settings':
            for k in ('title', 'welcome'):
                db.execute('UPDATE settings SET value=? WHERE key=?', (text_field(p, k, 120), k))
            for kind in ('logo', 'splash'):
                if p.get(kind + '_data'):
                    data = p[kind + '_data']
                    if not isinstance(data, str) or len(data) > 7_000_000:
                        raise Problem('Image too large (maximum 5 MB).')
                    try:
                        raw = base64.b64decode(data.split(',', 1)[1], validate=True)
                    except Exception:
                        raise Problem('Invalid image upload.')
                    ext = 'png' if raw.startswith(b'\x89PNG\r\n\x1a\n') else 'jpg' if raw.startswith(b'\xff\xd8\xff') else 'webp' if raw[:4] == b'RIFF' and raw[8:12] == b'WEBP' else None
                    if not ext or len(raw) > 5_000_000:
                        raise Problem('Use a PNG, JPG or WebP under 5 MB.')
                    filename = kind + '-' + secrets.token_hex(8) + '.' + ext
                    (DATA / 'branding' / filename).write_bytes(raw)
                    db.execute('UPDATE settings SET value=? WHERE key=?', ('/branding/' + filename, kind))
            audit(db, 'branding', None, 'Branding updated', operator)
            result = {'ok': True}
        else:
            raise Problem('Not found.', 404)
        db.execute("INSERT OR REPLACE INTO settings VALUES('revision',?)", (str(revision(db)+1),))
        db.execute('INSERT INTO requests VALUES(?,?,?)', (key, fingerprint, json.dumps(result)))
    return result


def workbook(db):
    """Small, dependency-free OpenXML report writer. All user text is literal."""
    sheets = [
        ('Accounts', ['Account ID','Child name','Group / distinguishing note','Balance','Active card','Updated version','Birthday','Age today','Grade','Account status','Inactive reason','Last graduation UTC','Bucks at last graduation','Last promotion year'], [list(r[:7])+[birthday_info(r[6])['age']]+list(r[7:]) for r in db.execute("SELECT k.id,name,group_name,balance,coalesce(c.code,''),version,birth_date,grade,k.status,inactive_reason,graduated_at,graduation_balance,last_promotion_cycle FROM kids k LEFT JOIN cards c ON c.kid_id=k.id AND c.status='active' ORDER BY name")]),
        ('Cards', ['Card number','Status','Account ID','Batch','Created UTC'], [list(r) for r in db.execute('SELECT code,status,coalesce(kid_id,\'\'),batch,created FROM cards ORDER BY rowid')]),
        ('Transactions', ['Transaction ID','Account ID','Child name','Change','Balance after','Reason','Volunteer','UTC time','Reverses transaction'], [list(r) for r in db.execute("SELECT l.id,kid_id,k.name,delta,balance_after,reason,operator,l.created,coalesce(reversal_of,'') FROM ledger l JOIN kids k ON k.id=l.kid_id ORDER BY l.rowid")]),
        ('Audit', ['Event','Action','Account ID','Detail','Volunteer','UTC time'], [list(r) for r in db.execute('SELECT * FROM audit ORDER BY id')]),
        ('Graduations', ['Account ID','Child name','School year (blank = manual)','Graduated UTC','Bucks at graduation','Current Bucks','Current status','Volunteer'], [list(r) for r in db.execute('SELECT g.kid_id,k.name,g.cycle,g.graduated_at,g.balance,k.balance,k.status,g.operator FROM graduations g JOIN kids k ON k.id=g.kid_id ORDER BY g.balance DESC,g.graduated_at DESC')]),
        ('Promotion history', ['School year','Promoted UTC','Volunteer','Details'], [list(r) for r in db.execute('SELECT * FROM promotion_runs ORDER BY cycle DESC')]),
        ('Read me', ['KidsWay Bucks Bank report'], [['Snapshot generated (UTC)',now()],['Edit accounts and balances in the Bank web app. Spreadsheet edits do not sync back.'],['Cards use Code 39 numeric barcodes; print from the Cards screen.'],['Back up bank.sqlite3 AND the branding folder. This report is not a full restore backup.']])
    ]
    out = io.BytesIO()
    with zipfile.ZipFile(out, 'w', zipfile.ZIP_DEFLATED) as z:
        z.writestr('[Content_Types].xml', '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/><Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>' + ''.join(f'<Override PartName="/xl/worksheets/sheet{i}.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>' for i in range(1,len(sheets)+1)) + '</Types>')
        z.writestr('_rels/.rels','<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/></Relationships>')
        z.writestr('xl/workbook.xml','<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets>' + ''.join(f'<sheet name="{escape(name)}" sheetId="{i}" r:id="rId{i}"/>' for i,(name,_,__) in enumerate(sheets,1)) + '</sheets></workbook>')
        z.writestr('xl/_rels/workbook.xml.rels','<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'+''.join(f'<Relationship Id="rId{i}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet{i}.xml"/>' for i in range(1,len(sheets)+1)) + f'<Relationship Id="rId{len(sheets)+1}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/></Relationships>')
        z.writestr('xl/styles.xml','<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><fonts count="2"><font><sz val="11"/><name val="Calibri"/></font><font><b/><sz val="11"/><color rgb="FFFFFFFF"/><name val="Calibri"/></font></fonts><fills count="3"><fill><patternFill patternType="none"/></fill><fill><patternFill patternType="gray125"/></fill><fill><patternFill patternType="solid"><fgColor rgb="FF3449AA"/><bgColor indexed="64"/></patternFill></fill></fills><borders count="1"><border/></borders><cellStyleXfs count="1"><xf/></cellStyleXfs><cellXfs count="2"><xf fontId="0" fillId="0" borderId="0" numFmtId="0"/><xf fontId="1" fillId="2" borderId="0" numFmtId="0" applyFill="1" applyFont="1"/></cellXfs></styleSheet>')
        for index, (_, headers, rows) in enumerate(sheets,1):
            xml = ['<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetViews><sheetView workbookViewId="0"><pane ySplit="1" topLeftCell="A2" state="frozen"/></sheetView></sheetViews><cols><col min="1" max="20" width="24" customWidth="1"/></cols><sheetData>']
            for rownum, row in enumerate([headers]+rows,1):
                xml.append(f'<row r="{rownum}">')
                for colnum, value in enumerate(row):
                    letter, n = '', colnum + 1
                    while n:
                        n, rem = divmod(n-1,26)
                        letter = chr(65+rem)+letter
                    ref = letter+str(rownum)
                    if type(value) is int:
                        xml.append(f'<c r="{ref}"><v>{value}</v></c>')
                    else:
                        clean = re.sub(r'[\x00-\x08\x0b\x0c\x0e-\x1f]', '', str(value or ''))
                        xml.append(f'<c r="{ref}" t="inlineStr" s="{1 if rownum==1 else 0}"><is><t xml:space="preserve">{escape(clean)}</t></is></c>')
                xml.append('</row>')
            xml.append('</sheetData></worksheet>')
            z.writestr(f'xl/worksheets/sheet{index}.xml', ''.join(xml))
    return out.getvalue()


@synchronized
def backup_bytes():
    # SQLite backup API produces a transactionally consistent snapshot, including WAL.
    with LOCK:
        temp = DATA / 'snapshot.tmp.sqlite3'
        with connect() as src, sqlite3.connect(temp, factory=ClosingConnection) as dst:
            src.backup(dst)
            dst.execute('DELETE FROM sessions')
            dst.commit()
            brand_names={value[10:] for key,value in dst.execute("SELECT key,value FROM settings WHERE key IN ('logo','splash')") if value.startswith('/branding/')}
        out = io.BytesIO()
        with zipfile.ZipFile(out,'w',zipfile.ZIP_DEFLATED) as z:
            z.write(temp,'bank.sqlite3')
            for name in sorted(brand_names):
                p=DATA/'branding'/name
                z.write(p,'branding/'+p.name)
            z.writestr('manifest.json',json.dumps({'format':'kidsway-bank','schema_version':2,'app_version':APP_VERSION,'created':now()}))
            z.writestr('RESTORE.txt','Open Manage bank, select this ZIP under Export & restore, review the preview and confirm. This replaces the current bank. See README.md.\n')
        temp.unlink(missing_ok=True)
        return out.getvalue()


def uploaded_backup(p):
    value = p.get('backup_data','')
    if not isinstance(value,str) or len(value)>28_000_000:
        raise Problem('Use a bank backup ZIP under 20 MB.')
    try:
        raw = base64.b64decode(value,validate=True)
    except Exception:
        raise Problem('The backup upload could not be read.')
    if not raw or len(raw)>MAX_BACKUP:
        raise Problem('Use a bank backup ZIP under 20 MB.')
    return raw


@contextmanager
def validated_backup(raw):
    """Read only known files, then validate rows against the live application's schema."""
    if len(raw)>MAX_BACKUP:
        raise Problem('Use a bank backup ZIP under 20 MB.')
    with tempfile.TemporaryDirectory(prefix='restore-',dir=DATA) as folder:
        stage = Path(folder)
        try:
            with zipfile.ZipFile(io.BytesIO(raw)) as archive:
                infos = archive.infolist()
                if len(infos)>1000 or len({i.filename for i in infos})!=len(infos) or sum(i.file_size for i in infos)>80_000_000:
                    raise Problem('This backup is too large or contains duplicate files.')
                images, manifest = {}, {}
                for item in infos:
                    name = item.filename
                    if name=='branding/' and item.is_dir():
                        continue
                    if name=='bank.sqlite3' and item.file_size<=60_000_000:
                        (stage/'input.sqlite3').write_bytes(archive.read(item))
                    elif name=='manifest.json' and item.file_size<=10000:
                        manifest=json.loads(archive.read(item))
                        if not isinstance(manifest,dict) or manifest.get('format')!='kidsway-bank' or manifest.get('schema_version') not in (1,2):
                            raise Problem('This backup uses an unsupported format. Restore it with a compatible bank version.')
                    elif name=='RESTORE.txt' and item.file_size<=10000:
                        pass
                    elif re.fullmatch(r'branding/[a-zA-Z0-9_-]+\.(png|jpg|webp)',name) and item.file_size<=5_000_000:
                        image=archive.read(item)
                        if not (image.startswith(b'\x89PNG\r\n\x1a\n') or image.startswith(b'\xff\xd8\xff') or (image[:4]==b'RIFF' and image[8:12]==b'WEBP')):
                            raise Problem('The backup contains an invalid branding image.')
                        images[name.split('/')[1]]=image
                    else:
                        raise Problem('This is not a supported bank backup ZIP.')
            if not (stage/'input.sqlite3').is_file():
                raise Problem('The backup is missing its bank database.')
            with connect() as live:
                definitions = list(live.execute("SELECT type,name,sql FROM sqlite_master WHERE sql IS NOT NULL AND name NOT LIKE 'sqlite_%'"))
                expected = {r['name']:[tuple(c) for c in live.execute('PRAGMA table_info('+r['name']+')')] for r in definitions if r['type']=='table'}
            with sqlite3.connect((stage/'input.sqlite3').as_uri()+'?mode=ro&immutable=1',uri=True,factory=ClosingConnection) as source, sqlite3.connect(stage/'validated.sqlite3',factory=ClosingConnection) as target:
                source.execute('PRAGMA trusted_schema=OFF')
                objects = source.execute("SELECT type,name,sql FROM sqlite_master WHERE name NOT LIKE 'sqlite_%'").fetchall()
                tables={r[1] for r in objects if r[0]=='table'}
                if not set(expected)-set(STUDENT_TABLES)<=tables or not tables<=set(expected) or any(r[0] not in ('table','index') or 'VIRTUAL TABLE' in (r[2] or '').upper() for r in objects):
                    raise Problem('This file is not a compatible bank database.')
                if manifest.get('schema_version')==2 and tables!=set(expected):
                    raise Problem('This backup is missing its student history tables.')
                if source.execute('PRAGMA integrity_check').fetchone()[0]!='ok':
                    raise Problem('The backup database is damaged.')
                source_columns={}
                for table in tables:
                    columns=expected[table]
                    actual=list(source.execute('PRAGMA table_info('+table+')'))
                    source_columns[table]=actual
                    valid=[(r[1],r[2]) for r in columns]
                    provided=[(r[1],r[2]) for r in actual]
                    # v1.3 backups have the original six kid columns, with no student fields.
                    if provided!=valid and not (table=='kids' and provided==valid[:6] and manifest.get('schema_version')!=2):
                        raise Problem('This backup has an incompatible database structure.')
                target.execute('PRAGMA foreign_keys=ON')
                for row in definitions:
                    if row['type']=='table':target.execute(row['sql'])
                for row in definitions:
                    if row['type']=='index':target.execute(row['sql'])
                target.execute('BEGIN')
                target.execute('PRAGMA defer_foreign_keys=ON')
                for table in ('kids','cards','ledger','audit','settings')+STUDENT_TABLES:
                    if table not in tables:continue
                    count=source.execute('SELECT count(*) FROM '+table).fetchone()[0]
                    if count>250000:raise Problem('This backup has too many records.')
                    for row in source.execute('SELECT * FROM '+table+' ORDER BY rowid'):
                        if any(v is not None and ((c[2]=='TEXT' and not isinstance(v,str)) or (c[2]=='INTEGER' and type(v) is not int)) for c,v in zip(source_columns[table],row)):
                            raise Problem('This backup contains invalid record types.')
                        names=','.join('"'+c[1]+'"' for c in source_columns[table])
                        target.execute('INSERT INTO '+table+'('+names+') VALUES('+','.join('?' for _ in row)+')',row)
                target.commit()
                if target.execute('PRAGMA foreign_key_check').fetchone():raise Problem('This backup has broken account references.')
                for birthday,grade,status,reason,stamp,balance in target.execute('SELECT birth_date,grade,status,inactive_reason,graduated_at,graduation_balance FROM kids'):
                    student_fields({'birth_date':birthday,'grade':grade,'status':status,'inactive_reason':reason})
                    if status=='graduated' and (grade!='6' or not stamp or balance is None):raise Problem('The backup has an incomplete graduation record.')
                for cycle, in target.execute('SELECT cycle FROM promotion_runs'):school_cycle(cycle)
                if target.execute("SELECT 1 FROM kids k WHERE graduated_at!='' AND NOT EXISTS(SELECT 1 FROM graduations g WHERE g.kid_id=k.id AND g.graduated_at=k.graduated_at AND g.balance=k.graduation_balance)").fetchone():
                    raise Problem('The backup is missing a recorded graduation milestone.')
                balances={r[0]:0 for r in target.execute('SELECT id FROM kids')}
                for kid,delta,after in target.execute('SELECT kid_id,delta,balance_after FROM ledger ORDER BY rowid'):
                    balances[kid]+=delta
                    if balances[kid]!=after or after<0:raise Problem('The backup transaction history does not reconcile.')
                if any(balances[kid]!=balance for kid,balance in target.execute('SELECT id,balance FROM kids')):
                    raise Problem('The backup balances do not match its transaction history.')
                if target.execute("SELECT 1 FROM kids k WHERE (SELECT count(*) FROM cards c WHERE c.kid_id=k.id AND c.status='active')!=1").fetchone():
                    raise Problem('The backup contains an account without exactly one active card.')
                for code,status,kid in target.execute('SELECT code,status,kid_id FROM cards'):
                    if not re.fullmatch(r'\d{10}',code) or (status=='available')!=(kid is None):raise Problem('The backup contains an invalid card.')
                settings=dict(target.execute('SELECT key,value FROM settings'))
                if settings.get('initialized')!='yes' or not settings.get('title') or not settings.get('welcome'):
                    raise Problem('The backup is missing its bank settings.')
                for kind in ('logo','splash'):
                    url=settings.get(kind,'')
                    if url in ('/assets/logo.png','/assets/splash.jpg'):
                        target.execute("UPDATE settings SET value='' WHERE key=?",(kind,))
                    elif url and (not url.startswith('/branding/') or url[10:] not in images):
                        raise Problem('The backup is missing its custom branding.')
                summary={'accounts':target.execute('SELECT count(*) FROM kids').fetchone()[0], 'bucks':target.execute('SELECT coalesce(sum(balance),0) FROM kids').fetchone()[0], 'cards':target.execute('SELECT count(*) FROM cards').fetchone()[0], 'transactions':target.execute('SELECT count(*) FROM ledger').fetchone()[0], 'created':manifest.get('created'), 'app_version':manifest.get('app_version','Earlier version')}
            yield stage/'validated.sqlite3',images,summary
        except Problem:
            raise
        except (zipfile.BadZipFile,sqlite3.DatabaseError,ValueError,KeyError,TypeError,RuntimeError):
            raise Problem('This backup is damaged or is not a compatible bank backup. No records were changed.')


@synchronized
def preview_restore(raw):
    with validated_backup(raw) as (_,images,summary), connect() as db:
        payload=json.dumps({'sha':hashlib.sha256(raw).hexdigest(),'revision':revision(db),'epoch':STATE_EPOCH,'expires':time.time()+900},sort_keys=True).encode()
        token=base64.urlsafe_b64encode(payload).decode()+'.'+hmac.new(RESTORE_KEY,payload,hashlib.sha256).hexdigest()
        return {'summary':summary,'token':token}


@synchronized
def apply_restore(raw,token,confirmation,operator):
    global STATE_EPOCH
    if confirmation!='RESTORE':raise Problem('Type RESTORE to confirm replacing the current bank.')
    try:
        encoded,signature=token.split('.')
        payload=base64.urlsafe_b64decode(encoded)
        if not hmac.compare_digest(signature,hmac.new(RESTORE_KEY,payload,hashlib.sha256).hexdigest()):raise ValueError()
        receipt=json.loads(payload)
        if receipt['sha']!=hashlib.sha256(raw).hexdigest() or receipt['epoch']!=STATE_EPOCH or receipt['expires']<time.time():raise ValueError()
    except Exception:
        raise Problem('The restore preview expired or the selected file changed. Preview the backup again.',409)
    with validated_backup(raw) as (path,images,summary):
        with connect() as db:
            if revision(db)!=receipt['revision']:raise Problem('The bank changed at another station after the preview. Preview the backup again before restoring.',409)
        # Keep one recovery snapshot of the bank being replaced. Stop if this cannot be saved.
        recovery=DATA/'recovery'
        recovery.mkdir(exist_ok=True)
        pending=recovery/'latest.tmp'
        pending.write_bytes(backup_bytes())
        pending.replace(recovery/'latest.zip')
        written=[]
        try:
            prefix='restored-'+secrets.token_hex(8)+'-'
            for name,image in images.items():
                file=DATA/'branding'/(prefix+name)
                file.write_bytes(image);written.append(file)
            with sqlite3.connect(path,factory=ClosingConnection) as source, write() as db:
                db.execute('PRAGMA defer_foreign_keys=ON')
                for table in ('requests','sessions','graduations','promotion_runs','ledger','cards','audit','kids','settings'):db.execute('DELETE FROM '+table)
                for table in ('kids','cards','ledger','audit','settings')+STUDENT_TABLES:
                    for row in source.execute('SELECT * FROM '+table+' ORDER BY rowid'):
                        db.execute('INSERT INTO '+table+' VALUES('+','.join('?' for _ in row)+')',row)
                for kind in ('logo','splash'):
                    url=db.execute('SELECT value FROM settings WHERE key=?',(kind,)).fetchone()[0]
                    if url.startswith('/branding/'):
                        db.execute('UPDATE settings SET value=? WHERE key=?',('/branding/'+prefix+url[10:],kind))
                db.execute("INSERT OR REPLACE INTO settings VALUES('revision',?)",(str(receipt['revision']+1),))
                audit(db,'restore',None,json.dumps(summary),operator)
            STATE_EPOCH=secrets.token_hex(16)
        except Exception:
            for file in written:file.unlink(missing_ok=True)
            raise
        return {'ok':True,'summary':summary,'epoch':STATE_EPOCH}


# Code 39: 9 alternating bars/spaces, 3 wide elements; explicit start/stop + quiet zones.
PATTERNS = dict(zip('0123456789*', ['nnnwwnwnn','wnnwnnnnw','nnwwnnnnw','wnwwnnnnn','nnnwwnnnw','wnnwwnnnn','nnwwwnnnn','nnnwnnwnw','wnnwnnwnn','nnwwnnwnn','nwnnwnwnn']))


def barcode(code):
    if not re.fullmatch(r'\d{10}',code):
        raise Problem('Invalid card number.')
    x, bars = 20, []
    for c in '*'+code+'*':
        for i, width in enumerate(PATTERNS[c]):
            w = 3 if width=='w' else 1
            if i % 2 == 0:
                bars.append(f'<rect x="{x}" y="0" width="{w}" height="50"/>')
            x += w
        x += 1
    return f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {x+20} 50" role="img" aria-label="Barcode {code}"><rect width="100%" height="100%" fill="white"/><g fill="black">{"".join(bars)}</g></svg>'


class Handler(BaseHTTPRequestHandler):
    server_version = 'KidsWayBank'

    def log_message(self, fmt, *args):
        # Avoid logging child names or card lookup URLs.
        pass

    def send(self, body, status=200, content_type='application/json', extra=None):
        if isinstance(body, (dict,list)):
            body = json.dumps(body).encode()
        elif isinstance(body,str):
            body = body.encode()
        self.send_response(status)
        self.send_header('Content-Type',content_type)
        self.send_header('Content-Length',str(len(body)))
        self.send_header('Cache-Control','no-store')
        self.send_header('X-Content-Type-Options','nosniff')
        self.send_header('Referrer-Policy','no-referrer')
        self.send_header('Permissions-Policy', 'camera=(self), microphone=()')
        self.send_header('Content-Security-Policy', "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; script-src 'self'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'")
        for k,v in (extra or {}).items():
            self.send_header(k,v)
        self.end_headers()
        self.wfile.write(body)

    def authorized(self):
        if not PASSWORD:
            return True
        cookie = SimpleCookie()
        try:
            cookie.load(self.headers.get('Cookie',''))
            token = cookie['bank_session'].value
        except Exception:
            return False
        with connect() as db:
            return bool(db.execute('SELECT 1 FROM sessions WHERE token=? AND expires>?', (hashlib.sha256(token.encode()).hexdigest(),time.time())).fetchone())

    @synchronized
    def do_GET(self):
        try:
            self.get()
        except Problem as e:
            self.send({'error':e.message},e.status)
        except Exception as e:
            print('GET failed:', type(e).__name__, flush=True)
            self.send({'error':'Server error. Please try again.'},500)

    def get(self):
        url = urlsplit(self.path)
        path, q = url.path, parse_qs(url.query)
        if path == '/health':
            with connect() as db:
                db.execute('SELECT 1').fetchone()
            ready = (ROOT/'static'/'scanner-decoder.js').is_file()
            return self.send({'ok':ready,'scanner_ready':ready,'version':APP_VERSION},status=200 if ready else 503)
        if path == '/api/session':
            return self.send({'authenticated':self.authorized(),'password_enabled':bool(PASSWORD)})
        public = {'/':'index.html','/app.js':'app.js','/students.js':'students.js','/camera.js':'camera.js','/style.css':'style.css','/scanner-decoder.js':'scanner-decoder.js','/vendor/zxing-browser-0.1.5.min.js':'scanner-decoder.js'}
        if path in public:
            ct = 'text/html; charset=utf-8' if path=='/' else 'text/css; charset=utf-8' if path=='/style.css' else 'text/javascript; charset=utf-8'
            return self.send((ROOT/'static'/public[path]).read_bytes(),content_type=ct)
        if not self.authorized():
            raise Problem('Please sign in.',401)
        if path.startswith('/branding/'):
            filename = path.rsplit('/',1)[-1]
            if not re.fullmatch(r'[a-zA-Z0-9_-]+\.(png|jpg|webp)',filename):
                raise Problem('Not found.',404)
            folder = DATA/'branding'
            file = folder/filename
            if not file.is_file():
                raise Problem('Not found.',404)
            ct = 'image/png' if file.suffix=='.png' else 'image/webp' if file.suffix=='.webp' else 'image/jpeg'
            return self.send(file.read_bytes(),content_type=ct)
        with connect() as db:
            if path == '/api/overview':
                settings = dict(db.execute('SELECT key,value FROM settings'))
                stats = dict(db.execute('SELECT count(*) kids,coalesce(sum(balance),0) bucks FROM kids').fetchone())
                stats['available'] = db.execute("SELECT count(*) FROM cards WHERE status='available'").fetchone()[0]
                stats['transactions'] = db.execute('SELECT count(*) FROM ledger').fetchone()[0]
                stats['active'] = db.execute("SELECT count(*) FROM kids WHERE status='active'").fetchone()[0]
                return self.send({'settings':settings,'stats':stats,'epoch':STATE_EPOCH,'today':ministry_today().isoformat(),'recovery_available':(DATA/'recovery'/'latest.zip').is_file()})
            if path == '/api/students':return self.send(student_overview(db))
            if path == '/api/graduations':
                cycle=q.get('cycle',[''])[0]
                try:minimum=int(q.get('minimum',['0'])[0])
                except ValueError:raise Problem('Minimum Bucks must be a whole number.')
                if not 0<=minimum<=10_000_000:raise Problem('Minimum Bucks must be from 0 to 10,000,000.')
                rows=db.execute('SELECT g.*,k.name,k.balance AS current_balance,k.status AS current_status FROM graduations g JOIN kids k ON k.id=g.kid_id WHERE g.balance>=? ORDER BY g.balance DESC,g.graduated_at DESC',(minimum,))
                return self.send([dict(r) for r in rows if not cycle or r['cycle']==cycle or (cycle=='manual' and not r['cycle'])])
            if path == '/api/lookup':
                code = q.get('code',[''])[0].strip()
                row = db.execute('SELECT * FROM cards WHERE code=?',(code,)).fetchone()
                if not row:
                    raise Problem('Card not found. Check the printed number.',404)
                if row['status']=='revoked':
                    raise Problem('This card has been replaced and is disabled.',409)
                return self.send({'card':dict(row),'account':account(db,row['kid_id']) if row['status']=='active' else None})
            if path == '/api/accounts':
                query = q.get('q',[''])[0][:100].lower()
                status=q.get('status',['all'])[0]
                grade=q.get('grade',['all'])[0]
                if status not in ('all','active','inactive','graduated') or grade not in ['all','']+GRADES:raise Problem('Choose a valid account filter.')
                rows = db.execute("SELECT k.*, c.code FROM kids k LEFT JOIN cards c ON c.kid_id=k.id AND c.status='active' ORDER BY name COLLATE NOCASE")
                return self.send([{**dict(r),**birthday_info(r['birth_date'])} for r in rows if (status=='all' or (status=='inactive' and r['status']!='active') or r['status']==status) and (grade=='all' or r['grade']==grade) and (query in r['name'].lower() or query in r['group_name'].lower() or query in (r['code'] or ''))])
            if path == '/api/account':
                return self.send(account(db,q.get('id',[''])[0]))
            if path == '/api/cards':
                batch, status = q.get('batch',[''])[0], q.get('status',[''])[0]
                rows = db.execute('SELECT c.*, k.name FROM cards c LEFT JOIN kids k ON k.id=c.kid_id ORDER BY c.rowid')
                return self.send([dict(r) for r in rows if (not batch or r['batch']==batch) and (not status or r['status']==status)])
            if path == '/api/report.xlsx':
                db.execute('BEGIN')
                return self.send(workbook(db),content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',extra={'Content-Disposition':'attachment; filename="KidsWay-Bank.xlsx"'})
        if path == '/api/backup.zip':
            filename=datetime.now(timezone.utc).strftime('KidsWay-backup-%Y%m%d-%H%M%S.zip')
            return self.send(backup_bytes(),content_type='application/zip',extra={'Content-Disposition':f'attachment; filename="{filename}"'})
        if path in ('/api/recovery.zip','/api/promotion-recovery.zip'):
            promotion=path=='/api/promotion-recovery.zip'
            recovery=DATA/'recovery'/('promotion.zip' if promotion else 'latest.zip')
            if not recovery.is_file():raise Problem('There is no pre-restore recovery copy yet.',404)
            return self.send(recovery.read_bytes(),content_type='application/zip',extra={'Content-Disposition':f'attachment; filename="KidsWay-before-{"promotion" if promotion else "restore"}.zip"'})
        if path.startswith('/barcode/'):
            return self.send(barcode(path.rsplit('/',1)[-1]),content_type='image/svg+xml')
        raise Problem('Not found.',404)

    def do_POST(self):
        try:
            self.post()
        except Problem as e:
            self.send({'error':e.message},e.status)
        except (ValueError,TypeError,json.JSONDecodeError):
            self.send({'error':'Invalid request.'},400)
        except Exception as e:
            print('POST failed:', type(e).__name__, flush=True)
            self.send({'error':'Server error. Open the account again before retrying.'},500)

    def post(self):
        size = int(self.headers.get('Content-Length','0'))
        maximum=28_100_000 if urlsplit(self.path).path.startswith('/api/restore/') else 14_000_000
        if not 0 < size <= maximum:
            raise Problem('Request too large or empty.',413)
        # Consume a bounded request before responding, including rejected requests.
        # Closing a Windows socket with unread request data can discard the error response.
        body = self.rfile.read(size)
        if self.headers.get('X-Bank-Request') != '1':
            raise Problem('Request blocked.',403)
        origin = self.headers.get('Origin')
        if origin and urlsplit(origin).netloc != self.headers.get('Host'):
            raise Problem('Request blocked.',403)
        p = json.loads(body)
        if not isinstance(p,dict):
            raise Problem('Invalid request.')
        with LOCK:
            self.dispatch_post(p)

    def dispatch_post(self,p):
        route = urlsplit(self.path).path
        if route == '/api/login':
            addr, t = self.client_address[0], time.time()
            with LOCK:
                attempts = [x for x in FAILURES.get(addr,[]) if x>t-300]
                if len(attempts)>=10:
                    raise Problem('Too many attempts. Try again in five minutes.',429)
                if not PASSWORD or not hmac.compare_digest(str(p.get('password','')).encode(),PASSWORD.encode()):
                    FAILURES[addr] = attempts+[t]
                    raise Problem('Incorrect password.',401)
                FAILURES.pop(addr,None)
            token = secrets.token_urlsafe(32)
            with write() as db:
                db.execute('DELETE FROM sessions WHERE expires<?',(t,))
                db.execute('INSERT INTO sessions VALUES(?,?)',(hashlib.sha256(token.encode()).hexdigest(),t+12*3600))
            secure = '; Secure' if os.environ.get('COOKIE_SECURE')=='1' else ''
            return self.send({'ok':True},extra={'Set-Cookie':f'bank_session={token}; Path=/; HttpOnly; SameSite=Strict; Max-Age=43200{secure}'})
        if not self.authorized():
            raise Problem('Please sign in.',401)
        if route == '/api/logout':
            cookie = SimpleCookie(self.headers.get('Cookie',''))
            if cookie.get('bank_session'):
                with write() as db:
                    db.execute('DELETE FROM sessions WHERE token=?',(hashlib.sha256(cookie['bank_session'].value.encode()).hexdigest(),))
            return self.send({'ok':True},extra={'Set-Cookie':'bank_session=; Path=/; HttpOnly; SameSite=Strict; Max-Age=0'})
        if self.headers.get('X-Bank-Epoch')!=STATE_EPOCH:
            raise Problem('The bank was restarted or restored. Reload this page before making changes.',409)
        if route == '/api/restore/preview':
            text_field(p,'operator',60)
            return self.send(preview_restore(uploaded_backup(p)))
        if route == '/api/promotions/preview':
            text_field(p,'operator',60)
            return self.send(preview_promotion(school_cycle(p.get('cycle'))))
        if route == '/api/restore/apply':
            return self.send(apply_restore(uploaded_backup(p),text_field(p,'token',2000),text_field(p,'confirmation',20),text_field(p,'operator',60)))
        result = mutate(route,p,self.headers.get('Idempotency-Key',''))
        self.send(result)


if __name__ == '__main__':
    validate_assets()
    init()
    port = int(os.environ.get('PORT','8080'))
    host = os.environ.get('HOST','0.0.0.0')
    print(f'KidsWay Bank serving http://{host}:{port}',flush=True)
    ThreadingHTTPServer((host,port),Handler).serve_forever()

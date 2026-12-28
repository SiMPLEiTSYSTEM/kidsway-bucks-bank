import importlib.util
import io
import base64
import hashlib
import json
from pathlib import Path
import secrets
import sqlite3
import tempfile
import threading
import unittest
import urllib.request
import urllib.error
import zipfile
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor

spec = importlib.util.spec_from_file_location('bank', Path(__file__).resolve().parents[1]/'bank.py')
b = importlib.util.module_from_spec(spec)
spec.loader.exec_module(b)


TEST_IMAGE=base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+aF1sAAAAASUVORK5CYII=')


class BankTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        b.DATA = Path(self.temp.name)
        b.DB = b.DATA/'bank.sqlite3'
        b.STATE_EPOCH=secrets.token_hex(16)
        b.PASSWORD = ''
        b.FAILURES.clear()
        b.init()
        with b.connect() as db:
            self.codes = [r[0] for r in db.execute('SELECT code FROM cards LIMIT 5')]

    def tearDown(self):
        self.temp.cleanup()

    def post(self, route, payload, key=None):
        return b.mutate('/api/'+route, {'operator':'Test volunteer',**payload}, key or secrets.token_hex(16))

    def enroll(self, opening=20):
        return self.post('enroll', {'code':self.codes[0], 'name':'Test Child', 'group_name':'Test group', 'opening':opening})

    def tx(self, k, delta, key=None):
        return self.post('transaction', {'kid_id':k['id'],'version':k['version'],'code':k['code'],'delta':delta,'reason':'Test'},key)

    def test_inventory_persists_no_fake_children(self):
        b.init()
        with b.connect() as db:
            self.assertEqual(db.execute('SELECT count(*) FROM cards').fetchone()[0],500)
            self.assertEqual(db.execute('SELECT count(DISTINCT code) FROM cards').fetchone()[0],500)
            self.assertEqual(db.execute('SELECT count(*) FROM kids').fetchone()[0],0)
        r=self.post('cards/generate',{'count':100})
        self.assertEqual(len(r['codes']),100)

    def test_branding_is_blank_by_default_and_legacy_defaults_are_retired(self):
        with b.connect() as db:
            settings=dict(db.execute('SELECT key,value FROM settings'))
        self.assertEqual((settings['logo'],settings['splash']),('',''))
        self.assertFalse((b.ROOT/'static/assets/logo.png').exists())
        self.assertFalse((b.ROOT/'static/assets/splash.jpg').exists())
        with b.write() as db:
            db.execute("UPDATE settings SET value='/assets/logo.png' WHERE key='logo'")
            db.execute("UPDATE settings SET value='/assets/splash.jpg' WHERE key='splash'")
        legacy=b.backup_bytes()
        b.init()
        with b.connect() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM settings WHERE key IN ('logo','splash') AND value='' ").fetchone()[0],2)
        with b.validated_backup(legacy) as (path,_,__):
            with sqlite3.connect(path,factory=b.ClosingConnection) as db:
                self.assertEqual(db.execute("SELECT count(*) FROM settings WHERE key IN ('logo','splash') AND value='' ").fetchone()[0],2)

    def test_private_branding_upload_survives_restart_and_backup(self):
        self.post('settings',{'title':'KidsWay Bucks Bank','welcome':'Big moments. Little rewards.','logo_data':'data:image/png;base64,'+base64.b64encode(TEST_IMAGE).decode()})
        b.init()
        with b.connect() as db:
            logo=db.execute("SELECT value FROM settings WHERE key='logo'").fetchone()[0]
        self.assertTrue(logo.startswith('/branding/'))
        self.assertEqual((b.DATA/logo.lstrip('/')).read_bytes(),TEST_IMAGE)
        self.assertEqual(b.preview_restore(b.backup_bytes())['summary']['accounts'],0)

    def test_packaged_scanner_assets_are_present_and_startup_rejects_incomplete_install(self):
        b.validate_assets()
        original=b.ROOT
        try:
            b.ROOT=b.DATA/'incomplete'
            (b.ROOT/'static').mkdir(parents=True)
            for name in ('index.html','app.js','students.js','camera.js','style.css'):
                (b.ROOT/'static'/name).write_text('fixture')
            with self.assertRaisesRegex(RuntimeError,'scanner-decoder.js is missing'):
                b.validate_assets()
        finally:
            b.ROOT=original

    def test_transactions_retries_stale_and_overdraft(self):
        k=self.enroll()
        key=secrets.token_hex(16)
        changed=self.tx(k,-7,key)
        self.assertEqual(changed['balance'],13)
        self.assertEqual(self.tx(k,-7,key),changed)
        with self.assertRaises(b.Problem): self.tx(k,-2)
        with self.assertRaises(b.Problem): self.tx(changed,-14)
        with self.assertRaises(b.Problem): self.tx(changed,1.5)
        with self.assertRaises(b.Problem): self.tx(changed,True)
        with self.assertRaises(b.Problem): self.tx(changed,0)
        with self.assertRaises(b.Problem): self.tx(changed,2,key)
        with b.connect() as db:
            self.assertEqual(b.account(db,k['id'])['balance'],13)
            self.assertEqual(db.execute('SELECT sum(delta) FROM ledger').fetchone()[0],13)

    def test_two_stations_only_one_spend_succeeds(self):
        k=self.enroll(10)
        def spend(_):
            try: return self.tx(k,-8)['balance']
            except b.Problem: return 'conflict'
        with ThreadPoolExecutor(2) as pool:
            results=list(pool.map(spend, range(2)))
        self.assertCountEqual(results,[2,'conflict'])

    def test_replace_atomic_preserves_child_and_revokes_old(self):
        k=self.enroll()
        replacement=self.post('replace',{'kid_id':k['id'],'version':k['version'],'code':self.codes[1]})
        self.assertEqual(replacement['id'],k['id'])
        self.assertEqual(replacement['balance'],20)
        self.assertEqual(replacement['history'],k['history'])
        with b.connect() as db:
            self.assertEqual(db.execute('SELECT status FROM cards WHERE code=?',(k['code'],)).fetchone()[0],'revoked')
        with self.assertRaises(b.Problem): self.tx(k,5)
        other=self.post('enroll',{'code':self.codes[2],'name':'Other child','opening':0})
        with self.assertRaises(b.Problem): self.post('replace',{'kid_id':replacement['id'],'version':replacement['version'],'code':other['code']})
        with b.connect() as db:
            self.assertEqual(b.account(db,k['id'])['code'],self.codes[1])
            self.assertEqual(db.execute('SELECT count(*) FROM kids').fetchone()[0],2)

    def test_reversals_append_history_once(self):
        k=self.enroll()
        k=self.tx(k,-5)
        original=k['history'][0]['id']
        fixed=self.post('reverse',{'kid_id':k['id'],'version':k['version'],'transaction_id':original,'reason':'Wrong amount'})
        self.assertEqual(fixed['balance'],20)
        self.assertEqual(len(fixed['history']),3)
        with self.assertRaises(b.Problem): self.post('reverse',{'kid_id':fixed['id'],'version':fixed['version'],'transaction_id':original,'reason':'Again'})
        with self.assertRaises(b.Problem): self.post('reverse',{'kid_id':fixed['id'],'version':fixed['version'],'transaction_id':fixed['history'][0]['id'],'reason':'Again'})

    def test_reversal_cannot_overdraw(self):
        k=self.enroll(20)
        opening=k['history'][0]['id']
        k=self.tx(k,-15)
        with self.assertRaises(b.Problem): self.post('reverse',{'kid_id':k['id'],'version':k['version'],'transaction_id':opening,'reason':'Wrong opening'})

    def test_excel_literal_text_and_backup_restore(self):
        k=self.enroll()
        self.post('edit',{'kid_id':k['id'],'version':k['version'],'name':'=HYPERLINK("bad") & <child>','group_name':'Group'})
        with b.connect() as db:
            data=b.workbook(db)
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            for name in z.namelist():
                if name.endswith('.xml') or name.endswith('.rels'): ET.fromstring(z.read(name))
            sheet=z.read('xl/worksheets/sheet1.xml').decode()
            self.assertIn('t="inlineStr"',sheet)
            self.assertNotIn('<f>',sheet)
            self.assertIn('&lt;child&gt;',sheet)
        with b.write() as db: db.execute('INSERT INTO sessions VALUES(?,?)',('test-session',9999999999))
        image=TEST_IMAGE
        (b.DATA/'branding'/'test.png').write_bytes(image)
        with b.write() as db:db.execute("UPDATE settings SET value='/branding/test.png' WHERE key='logo'")
        backup=b.backup_bytes()
        restore=b.DATA/'restored'
        with zipfile.ZipFile(io.BytesIO(backup)) as z:
            z.extractall(restore)
        with sqlite3.connect(restore/'bank.sqlite3', factory=b.ClosingConnection) as db:
            self.assertEqual(db.execute('PRAGMA integrity_check').fetchone()[0],'ok')
            self.assertEqual(db.execute('SELECT balance FROM kids').fetchone()[0],20)
            self.assertEqual(db.execute('SELECT count(*) FROM cards').fetchone()[0],500)
            self.assertEqual(db.execute('SELECT count(*) FROM sessions').fetchone()[0],0)
        self.assertEqual((restore/'branding'/'test.png').read_bytes(),image)

    def test_restore_roundtrip_preserves_cards_history_branding_and_recovery(self):
        k=self.enroll(20)
        image=TEST_IMAGE
        (b.DATA/'branding'/'logo.png').write_bytes(image)
        with b.write() as db:db.execute("UPDATE settings SET value='/branding/logo.png' WHERE key='logo'")
        raw=b.backup_bytes()
        current=self.tx(k,-7)
        preview=b.preview_restore(raw)
        self.assertEqual(preview['summary']['accounts'],1)
        self.assertEqual(preview['summary']['bucks'],20)
        previous_epoch=b.STATE_EPOCH
        result=b.apply_restore(raw,preview['token'],'RESTORE','Restore volunteer')
        self.assertNotEqual(previous_epoch,result['epoch'])
        with b.connect() as db:
            restored=b.account(db,k['id'])
            self.assertEqual(restored['balance'],20)
            self.assertEqual(restored['code'],k['code'])
            self.assertEqual(len(restored['history']),1)
            self.assertEqual(db.execute('SELECT count(*) FROM requests').fetchone()[0],0)
            self.assertEqual(db.execute('SELECT count(*) FROM sessions').fetchone()[0],0)
            self.assertEqual(db.execute('SELECT action FROM audit ORDER BY id DESC LIMIT 1').fetchone()[0],'restore')
            logo=db.execute("SELECT value FROM settings WHERE key='logo'").fetchone()[0]
        self.assertEqual((b.DATA/logo.lstrip('/')).read_bytes(),image)
        with zipfile.ZipFile(b.DATA/'recovery/latest.zip') as z:
            recovery=b.DATA/'recovery.sqlite3';recovery.write_bytes(z.read('bank.sqlite3'))
        with sqlite3.connect(recovery,factory=b.ClosingConnection) as db:
            self.assertEqual(db.execute('SELECT balance FROM kids').fetchone()[0],13)

    def test_restore_rejects_changed_bank_wrong_file_and_missing_confirmation(self):
        k=self.enroll()
        raw=b.backup_bytes();preview=b.preview_restore(raw)
        with self.assertRaisesRegex(b.Problem,'Type RESTORE'):
            b.apply_restore(raw,preview['token'],'yes','Test')
        with self.assertRaisesRegex(b.Problem,'selected file changed'):
            b.apply_restore(raw+b'changed',preview['token'],'RESTORE','Test')
        self.tx(k,-1)
        with self.assertRaisesRegex(b.Problem,'changed at another station'):
            b.apply_restore(raw,preview['token'],'RESTORE','Test')
        with b.connect() as db:self.assertEqual(b.account(db,k['id'])['balance'],19)

    def test_restore_accepts_legacy_backup_without_manifest(self):
        self.enroll()
        out=io.BytesIO()
        with zipfile.ZipFile(io.BytesIO(b.backup_bytes())) as old,zipfile.ZipFile(out,'w') as new:
            for name in old.namelist():
                if name!='manifest.json':new.writestr(name,old.read(name))
        self.assertEqual(b.preview_restore(out.getvalue())['summary']['bucks'],20)

    def test_restore_rejects_corrupt_traversal_and_unreconciled_data(self):
        k=self.enroll()
        for payload in [b'not a zip',b'']:
            with self.assertRaises(b.Problem):b.preview_restore(payload)
        out=io.BytesIO()
        with zipfile.ZipFile(out,'w') as z:z.writestr('../outside.txt','bad')
        with self.assertRaises(b.Problem):b.preview_restore(out.getvalue())
        original=b.backup_bytes()
        with zipfile.ZipFile(io.BytesIO(original)) as z:
            path=b.DATA/'bad.sqlite3';path.write_bytes(z.read('bank.sqlite3'))
            with sqlite3.connect(path,factory=b.ClosingConnection) as db:db.execute('UPDATE kids SET balance=999')
            out=io.BytesIO()
            with zipfile.ZipFile(out,'w') as changed:
                for name in z.namelist():changed.writestr(name,path.read_bytes() if name=='bank.sqlite3' else z.read(name))
        with self.assertRaisesRegex(b.Problem,'balances do not match'):b.preview_restore(out.getvalue())
        with b.connect() as db:self.assertEqual(b.account(db,k['id'])['balance'],20)

    def test_restore_database_changes_rollback_if_final_write_fails(self):
        k=self.enroll()
        raw=b.backup_bytes();self.tx(k,-7);preview=b.preview_restore(raw)
        original_audit=b.audit
        def fail(*args):raise RuntimeError('simulated disk failure')
        b.audit=fail
        try:
            with self.assertRaises(b.Problem):b.apply_restore(raw,preview['token'],'RESTORE','Test')
        finally:b.audit=original_audit
        with b.connect() as db:self.assertEqual(b.account(db,k['id'])['balance'],13)

    def test_barcode_encodings_against_code39_reference(self):
        # Numeric encodings verified against the published Code 39 wide/narrow values.
        expected=[0x034,0x121,0x061,0x160,0x031,0x130,0x070,0x025,0x124,0x064,0x094]
        for char,value in zip('0123456789*',expected):
            pattern=''.join('1' if p=='w' else '0' for p in b.PATTERNS[char])
            self.assertEqual(int(pattern,2),value)
        svg=ET.fromstring(b.barcode('1234567890'))
        bars=svg.findall('{http://www.w3.org/2000/svg}g/{http://www.w3.org/2000/svg}rect')
        self.assertEqual(len(bars),60)
        self.assertGreaterEqual(int(bars[0].attrib['x']),10)
        with self.assertRaises(b.Problem): b.barcode('<script>')

    def test_http_password_csrf_and_logout(self):
        b.PASSWORD='test-only-password'
        server=b.ThreadingHTTPServer(('127.0.0.1',0),b.Handler)
        thread=threading.Thread(target=server.serve_forever,daemon=True)
        thread.start()
        base=f'http://127.0.0.1:{server.server_port}'
        def request(path, data=None, headers=None):
            req=urllib.request.Request(base+path, data=json.dumps(data).encode() if data is not None else None,headers=headers or {})
            return urllib.request.urlopen(req,timeout=5)
        try:
            with self.assertRaises(urllib.error.HTTPError) as error: request('/api/accounts')
            self.assertEqual(error.exception.code,401)
            error.exception.close()
            with self.assertRaises(urllib.error.HTTPError) as error: request('/api/login',{'password':b.PASSWORD})
            self.assertEqual(error.exception.code,403)
            error.exception.close()
            with request('/') as response:
                self.assertIn(b'KidsWay Bucks Bank',response.read())
            with request('/app.js') as response:
                self.assertIn(b'async function start()',response.read())
            with request('/camera.js') as response:
                self.assertIn(b'class KidswayCamera',response.read())
                self.assertIn('camera=(self)',response.headers['Permissions-Policy'])
            with request('/vendor/zxing-browser-0.1.5.min.js') as response:
                self.assertIn(b'ZXingBrowser',response.read())
                self.assertIn('javascript',response.headers['Content-Type'])
            with request('/scanner-decoder.js?v=1.2.0') as response:
                self.assertEqual(hashlib.sha256(response.read()).hexdigest(),b.SCANNER_SHA256)
                self.assertIn('javascript',response.headers['Content-Type'])
            with request('/health') as response:
                self.assertTrue(json.loads(response.read())['scanner_ready'])
            with request('/api/login',{'password':b.PASSWORD},{'X-Bank-Request':'1'}) as response:
                cookie=response.headers['Set-Cookie'].split(';')[0]
                self.assertIn('HttpOnly',response.headers['Set-Cookie'])
            with request('/api/accounts',headers={'Cookie':cookie}) as response: self.assertEqual(response.status,200)
            with self.assertRaises(urllib.error.HTTPError) as error: request('/api/export',{}, {'Cookie':cookie,'X-Bank-Request':'1','Origin':'http://127.0.0.1:1'})
            self.assertEqual(error.exception.code,403)
            error.exception.close()
            with request('/api/logout',{}, {'Cookie':cookie,'X-Bank-Request':'1'}) as response: self.assertEqual(response.status,200)
            with self.assertRaises(urllib.error.HTTPError) as error: request('/api/accounts',headers={'Cookie':cookie})
            error.exception.close()
        finally:
            server.shutdown();server.server_close();thread.join()
            b.PASSWORD=''

    def test_http_restore_invalidates_sessions_and_rejects_old_station_epoch(self):
        k=self.enroll()
        raw=b.backup_bytes();self.tx(k,-7)
        b.PASSWORD='restore-test-password'
        server=b.ThreadingHTTPServer(('127.0.0.1',0),b.Handler)
        thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        base=f'http://127.0.0.1:{server.server_port}'
        def request(path,p=None,cookie='',epoch=''):
            headers={'X-Bank-Request':'1','X-Bank-Epoch':epoch,'Cookie':cookie,'Content-Type':'application/json','Idempotency-Key':secrets.token_hex(16)}
            req=urllib.request.Request(base+path,data=json.dumps(p).encode() if p is not None else None,headers=headers)
            return urllib.request.urlopen(req,timeout=5)
        def login():
            with request('/api/login',{'password':b.PASSWORD}) as response:return response.headers['Set-Cookie'].split(';')[0]
        try:
            cookie=login();epoch=b.STATE_EPOCH
            payload={'backup_data':base64.b64encode(raw).decode(),'operator':'Restore volunteer'}
            with request('/api/restore/preview',payload,cookie,epoch) as response:preview=json.load(response)
            with request('/api/restore/apply',{**payload,'token':preview['token'],'confirmation':'RESTORE'},cookie,epoch) as response:self.assertTrue(json.load(response)['ok'])
            with self.assertRaises(urllib.error.HTTPError) as error:request('/api/accounts',cookie=cookie)
            self.assertEqual(error.exception.code,401);error.exception.close()
            cookie=login()
            with self.assertRaises(urllib.error.HTTPError) as error:request('/api/cards/generate',{'count':1,'operator':'Test'},cookie,epoch)
            self.assertEqual(error.exception.code,409);error.exception.close()
            with request('/api/recovery.zip',cookie=cookie) as response:self.assertTrue(zipfile.is_zipfile(io.BytesIO(response.read())))
            with request('/api/lookup?code='+k['code'],cookie=cookie) as response:self.assertEqual(json.load(response)['account']['balance'],20)
        finally:
            server.shutdown();server.server_close();thread.join();b.PASSWORD=''


if __name__=='__main__':
    unittest.main()

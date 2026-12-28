"""Student lifecycle, annual promotion and old/new backup compatibility."""
import io
import json
import secrets
import sqlite3
import unittest
from datetime import date, timedelta
from unittest.mock import patch
import urllib.request
import zipfile
import threading
import test_bank as base
b=base.b


class StudentTests(unittest.TestCase):
    setUp=base.BankTests.setUp
    tearDown=base.BankTests.tearDown
    post=base.BankTests.post
    tx=base.BankTests.tx

    def child(self,index=0,**extra):
        return self.post('enroll',{'code':self.codes[index],'name':f'Student {index}','opening':30,**extra})

    def edit(self,k,**extra):
        return self.post('edit',{'kid_id':k['id'],'version':k['version'],'name':k['name'],'group_name':k['group_name'],**extra})

    def promote(self,plan,key=None,**extra):
        return self.post('promotions/apply',{'cycle':plan['cycle'],'token':plan['token'],'confirmation':plan['cycle'],**extra},key)

    def test_birthday_age_today_upcoming_year_boundary_and_leap_day(self):
        self.assertEqual(b.birthday_info('2016-12-31',date(2026,12,30)),{'age':9,'birthday_in_days':1,'birthday_turning':10})
        self.assertEqual(b.birthday_info('2016-12-31',date(2026,12,31))['age'],10)
        self.assertEqual(b.birthday_info('2016-01-01',date(2026,12,31))['birthday_in_days'],1)
        self.assertEqual(b.birthday_info('2016-02-29',date(2027,2,28))['age'],11)
        self.assertEqual(b.birthday_info('')['age'],None)
        for birthday in ('2020-02-30','1899-12-31','01/02/2015',None,(b.ministry_today()+timedelta(days=1)).isoformat()):
            with self.assertRaises(b.Problem):self.child(birth_date=birthday)
        k=self.child(birth_date='2015-03-02',grade='4')
        self.assertIsInstance(k['age'],int)

    def test_inactive_pauses_bucks_and_reactivation_keeps_card_and_history(self):
        k=self.child(grade='3')
        with self.assertRaises(b.Problem):self.edit(k,status='inactive')
        inactive=self.edit(k,status='inactive',inactive_reason='Moved away')
        self.assertFalse(inactive['is_active'])
        self.assertEqual((inactive['code'],inactive['balance'],inactive['history']),(k['code'],30,k['history']))
        with self.assertRaisesRegex(b.Problem,'inactive'):self.tx(inactive,5)
        active=self.edit(inactive,status='active')
        self.assertEqual(active['inactive_reason'],'')
        self.assertEqual(self.tx(active,5)['balance'],35)

    def test_manual_graduation_and_correction_preserve_snapshot(self):
        k=self.child(grade='5')
        graduate=self.edit(k,status='graduated')
        self.assertEqual((graduate['grade'],graduate['status'],graduate['graduation_balance']),('6','graduated',30))
        with self.assertRaises(b.Problem):self.edit(graduate,status='active')
        fixed=self.post('reverse',{'kid_id':k['id'],'version':graduate['version'],'transaction_id':k['history'][0]['id'],'reason':'Opening balance correction'})
        self.assertEqual((fixed['balance'],fixed['graduation_balance']),(0,30))
        active=self.edit(fixed,status='active',grade='5')
        self.assertTrue(active['is_active'])
        with b.connect() as db:self.assertEqual(db.execute('SELECT balance FROM graduations').fetchone()[0],30)

    def test_promotion_skips_unknown_and_inactive_graduates_fifth_and_retries_once(self):
        kids=[self.child(0,grade='5'),self.child(1,grade='K'),self.child(2),self.child(3,grade='2',status='inactive',inactive_reason='Moved')]
        plan=b.preview_promotion('2027-2028')
        self.assertEqual((plan['promoted'],plan['graduated'],len(plan['missing']),plan['inactive_skipped']),(2,1,1,1))
        key=secrets.token_hex(16)
        result=self.promote(plan,key)
        self.assertEqual(self.promote(plan,key),result)
        with b.connect() as db:
            graduate=b.account(db,kids[0]['id'])
            self.assertEqual((graduate['grade'],graduate['status'],graduate['graduation_balance']),('6','graduated',30))
            self.assertEqual(b.account(db,kids[1]['id'])['grade'],'1')
            self.assertEqual(b.account(db,kids[2]['id'])['grade'],'')
            self.assertEqual(b.account(db,kids[3]['id'])['grade'],'2')
            self.assertEqual(db.execute('SELECT count(*) FROM promotion_runs').fetchone()[0],1)
            self.assertEqual(db.execute('SELECT count(*) FROM graduations').fetchone()[0],1)
        with self.assertRaisesRegex(b.Problem,'already been promoted'):b.preview_promotion('2027-2028')
        with self.assertRaisesRegex(b.Problem,'after the last'):b.preview_promotion('2026-2027')
        recovery=(b.DATA/'recovery/promotion.zip').read_bytes()
        p=b.preview_restore(recovery);b.apply_restore(recovery,p['token'],'RESTORE','Test')
        with b.connect() as db:
            self.assertEqual(b.account(db,kids[0]['id'])['grade'],'5')
            self.assertEqual(db.execute('SELECT count(*) FROM promotion_runs').fetchone()[0],0)

    def test_preview_confirmation_expiry_tampering_and_changed_bank(self):
        k=self.child(grade='4')
        plan=b.preview_promotion('2027-2028')
        with self.assertRaisesRegex(b.Problem,'Type the destination'):self.promote(plan,confirmation='yes')
        with self.assertRaisesRegex(b.Problem,'expired or changed'):self.promote({**plan,'token':'bad'})
        with patch.object(b.time,'time',return_value=b.time.time()+901):
            with self.assertRaisesRegex(b.Problem,'expired or changed'):self.promote(plan)
        self.tx(k,1)
        with self.assertRaisesRegex(b.Problem,'bank changed'):self.promote(plan)
        for cycle in ('2027','2027-2027','2027-2029',None):
            with self.assertRaises(b.Problem):b.preview_promotion(cycle)

    def test_promotion_is_atomic_if_any_record_fails(self):
        k=self.child(grade='5');plan=b.preview_promotion('2027-2028')
        with patch.object(b,'audit',side_effect=RuntimeError('simulated disk failure')):
            with self.assertRaises(RuntimeError):self.promote(plan)
        with b.connect() as db:
            self.assertEqual(b.account(db,k['id'])['grade'],'5')
            self.assertEqual(db.execute('SELECT count(*) FROM graduations').fetchone()[0],0)
            self.assertEqual(db.execute('SELECT count(*) FROM promotion_runs').fetchone()[0],0)

    def test_backup_restore_keeps_birthdays_graduations_and_promotion_history(self):
        k=self.child(birth_date='2015-04-06',grade='5')
        self.promote(b.preview_promotion('2027-2028'))
        raw=b.backup_bytes()
        with zipfile.ZipFile(io.BytesIO(raw)) as z:self.assertEqual(json.loads(z.read('manifest.json'))['schema_version'],2)
        p=b.preview_restore(raw);b.apply_restore(raw,p['token'],'RESTORE','Test')
        with b.connect() as db:
            restored=b.account(db,k['id'])
            self.assertEqual((restored['birth_date'],restored['status'],restored['graduation_balance']),('2015-04-06','graduated',30))
            self.assertEqual(db.execute('SELECT cycle FROM promotion_runs').fetchone()[0],'2027-2028')
            self.assertEqual(db.execute('SELECT balance FROM graduations').fetchone()[0],30)
            report=b.workbook(db)
        with zipfile.ZipFile(io.BytesIO(report)) as z:
            self.assertIn(b'Bucks at graduation',z.read('xl/worksheets/sheet5.xml'))
            self.assertIn(b'2015-04-06',z.read('xl/worksheets/sheet1.xml'))

    def legacy_zip(self):
        raw=b.backup_bytes();path=b.DATA/'legacy.sqlite3'
        with zipfile.ZipFile(io.BytesIO(raw)) as z:path.write_bytes(z.read('bank.sqlite3'))
        with sqlite3.connect(path,factory=b.ClosingConnection) as db:
            db.execute('DROP TABLE graduations');db.execute('DROP TABLE promotion_runs')
            for name in reversed(b.KID_ADDITIONS):db.execute('ALTER TABLE kids DROP COLUMN '+name)
        out=io.BytesIO()
        with zipfile.ZipFile(out,'w') as z:
            z.writestr('bank.sqlite3',path.read_bytes())
            z.writestr('manifest.json',json.dumps({'format':'kidsway-bank','schema_version':1,'app_version':'1.3.0'}))
        return out.getvalue(),path

    def test_v13_restore_and_in_place_upgrade_default_to_unknown_grade_and_birthday(self):
        k=self.child();raw,path=self.legacy_zip()
        p=b.preview_restore(raw);b.apply_restore(raw,p['token'],'RESTORE','Test')
        with b.connect() as db:
            restored=b.account(db,k['id'])
            self.assertEqual((restored['birth_date'],restored['grade'],restored['status'],restored['balance']),('','','active',30))
        original=b.DB
        try:
            b.DB=path;b.init();b.init()
            with b.connect() as db:self.assertEqual(b.account(db,k['id'])['balance'],30)
        finally:b.DB=original

    def test_new_backup_missing_student_history_is_rejected_instead_of_treated_as_legacy(self):
        k=self.child(grade='5');self.promote(b.preview_promotion('2027-2028'))
        raw=b.backup_bytes();path=b.DATA/'damaged-history.sqlite3'
        with zipfile.ZipFile(io.BytesIO(raw)) as original:
            for damage in ('DROP TABLE graduations','DELETE FROM graduations'):
                path.write_bytes(original.read('bank.sqlite3'))
                with sqlite3.connect(path,factory=b.ClosingConnection) as db:db.execute(damage)
                out=io.BytesIO()
                with zipfile.ZipFile(out,'w') as changed:
                    for name in original.namelist():changed.writestr(name,path.read_bytes() if name=='bank.sqlite3' else original.read(name))
                with self.assertRaisesRegex(b.Problem,'missing'):b.preview_restore(out.getvalue())
        with b.connect() as db:self.assertEqual(b.account(db,k['id'])['graduation_balance'],30)

    def test_http_student_views_and_promotion_end_to_end(self):
        k=self.child(grade='5',birth_date=b.ministry_today().replace(year=b.ministry_today().year-10,day=min(b.ministry_today().day,28)).isoformat())
        server=b.ThreadingHTTPServer(('127.0.0.1',0),b.Handler)
        thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        def request(path,data=None):
            headers={'X-Bank-Request':'1','X-Bank-Epoch':b.STATE_EPOCH,'Idempotency-Key':secrets.token_hex(16)}
            req=urllib.request.Request(f'http://127.0.0.1:{server.server_port}'+path,data=json.dumps(data).encode() if data is not None else None,headers=headers)
            with urllib.request.urlopen(req,timeout=10) as response:return json.load(response)
        try:
            self.assertEqual(request('/api/students')['birthdays'][0]['id'],k['id'])
            plan=request('/api/promotions/preview',{'cycle':'2027-2028','operator':'Test'})
            request('/api/promotions/apply',{'cycle':plan['cycle'],'confirmation':plan['cycle'],'token':plan['token'],'operator':'Test'})
            self.assertEqual(request('/api/accounts?status=active'),[])
            self.assertEqual(request('/api/accounts?status=inactive')[0]['status'],'graduated')
            self.assertEqual(request('/api/accounts?grade=6')[0]['id'],k['id'])
            self.assertEqual(request('/api/graduations?minimum=31'),[])
            self.assertEqual(request('/api/graduations?cycle=2027-2028')[0]['balance'],30)
            self.assertEqual(request('/api/students')['birthdays'],[])
        finally:server.shutdown();server.server_close();thread.join()


if __name__=='__main__':unittest.main()

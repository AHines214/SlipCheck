import unittest,datetime,sqlite3
import history,links

class TeamTests(unittest.TestCase):
    def setUp(self):
        self.db=sqlite3.connect(':memory:')
        history.initialize(self.db)
        self.keys=['KXNBAGAME-26DEC18CHISAS-SAS','KXNBAGAME-26DEC18OKCCHA-OKC','KXNFLGAME-26DEC19SEAPHI-SEA']
    def tearDown(self):self.db.close()
    def test_seed(self):
        self.assertEqual(sum(r['games'] for r in history.coverage(self.db)),8113)
    def test_restart(self):
        history.initialize(self.db)
        self.assertEqual(len(history.coverage(self.db)),12)
    def test_teams(self):
        for key,t,opp,venue in zip(self.keys,['SAS','OKC','SEA'],['CHI','CHA','PHI'],['home','away','away']):
            r=history.report(self.db,key,datetime.date(2026,12,18))
            self.assertEqual((r['team'],r['opponent'],r['venue']),(t,opp,venue))
    def test_no_leakage(self):
        r=history.report(self.db,self.keys[0],datetime.date(2026,12,20))
        self.db.execute("INSERT INTO results VALUES('NBA',2026,'2026-12-18','CHI','SAS',111,100,0)")
        self.assertEqual(r,history.report(self.db,self.keys[0],datetime.date(2026,12,20)))
    def test_refresh_guard(self):
        with self.assertRaises(ValueError):history.store(self.db,'NBA',2026,[])
        self.test_seed()
    def test_duplicate(self):
        with self.assertRaises(ValueError):history.validate([('NFL',2026,'2026-09-20','SEA','PHI',3,0,0)]*2,'NFL',2026)
    def test_combo(self):
        def get(path,deadline):
            key=path.split('/')[1]
            return dict(market=dict(ticker=key,event_ticker='X-E',mve_selected_legs=[dict(side='yes',market_ticker=k) for k in self.keys] if key=='X-E-C' else []))
        q=dict(url='https://kalshi.com/markets/kxmvecrosscategory/combo/X-E?marketTicker=X-E-C')
        r=links.resolve(q,self.db,None,get)
        self.assertFalse(r['items'][0]['choose'])
        self.assertEqual(len([m for m in r['items'] if m.get('record')]),3)
        r=links.resolve(dict(q,ticker='X-E-C',side='no'),self.db,None,get)
        self.assertEqual([m['side'] for m in r['items']],['no','yes','yes','yes'])

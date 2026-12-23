import unittest, app, tempfile
class Checks(unittest.TestCase):
    def setUp(self):
        self.db=app.connect(':memory:')
        app.ingest(self.db,app.ROOT/'fixture.csv')
    def tearDown(self): self.db.close()
    def check(self,s='Player A 3+ threes',confirm=True):
        return app.analyze(self.db,dict(day='2025-04-01',text=s,confirmed=confirm))
    def test_count(self): self.assertEqual(self.check()['legs'][0]['hits'],16)
    def test_link(self): self.assertEqual(self.check('https://kalshi.com/event')['status'],'needs_details')
    def test_crop(self): self.assertEqual(self.check('Player A 3+ threes\nPlayer B over')['status'],'needs_details')
    def test_confirm(self): self.assertEqual(self.check(confirm=False)['status'],'needs_details')
    def test_integer(self): self.assertEqual(self.check('Player A over 3 threes')['status'],'needs_details')
    def test_duplicate(self): self.assertEqual(self.check('Player A 3+ threes\nPlayer A over 2.5 3PM')['all_hit_rate'],.4)
    def test_conflict(self): self.assertEqual(self.check('Player A 3+ threes\nPlayer A under 2.5 threes')['all_hit_rate'],0)
    def test_unknown(self): self.assertIsNone(self.check('Player A 3+ threes\nPlayer B 3+ threes')['all_hit_rate'])
    def test_delays(self):
        before=self.check()
        for day,available,m in [('2025-03-27','2025-04-02',30),('2025-04-02','2025-04-02',30),('2025-03-26','2025-03-26',0)]:
            self.db.execute('INSERT INTO games VALUES(?,?,?,?,0,0)',(day,available,'player a',m))
        self.assertEqual(before,self.check())
    def test_replay(self): self.assertEqual(app.replay(self.db)['n'],20)
    def test_restart(self):
        with tempfile.TemporaryDirectory() as d:
            db=app.connect(d+'/test.db')
            app.ingest(db,app.ROOT/'fixture.csv')
            db.close()
            db=app.connect(d+'/test.db')
            app.ingest(db,app.ROOT/'fixture.csv')
            self.assertEqual(app.replay(db)['n'],20)
            db.close()

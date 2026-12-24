import app,links,unittest
EVENT='KXNBA3PT-25APR01AAABBB'
KEY=EVENT+'-AAATEST33-3'
URL='https://kalshi.com/markets/kxnba3pt/nba-player-threes/'+EVENT.lower()
M=dict(ticker=KEY,event_ticker=EVENT,yes_sub_title='Player A: 3+',status='active',yes_ask_dollars='0.55')
def mock(path,deadline):
    if path=='markets/'+KEY:return dict(market=M)
    if path=='markets/KXCOMBO-123':return dict(market=dict(ticker='KXCOMBO-123',mve_selected_legs=[dict(side='no',market_ticker=KEY)]))
    if path.startswith('events/'+EVENT+'?'):return dict(event=dict(event_ticker=EVENT,markets=[M]))
class LinkChecks(unittest.TestCase):
    def setUp(self):
        self.db=app.connect(':memory:')
        app.ingest(self.db,app.ROOT/'fixture.csv')
    def tearDown(self):self.db.close()
    def runlink(self,url,**choice):return links.resolve(dict(url=url,**choice),self.db,app.analyze,mock)
    def test_event(self):self.assertTrue(self.runlink(URL)['items'][0]['choose'])
    def test_select(self):self.assertIn('16/40',self.runlink(URL,ticker=KEY,side='yes')['items'][0]['history'])
    def test_no(self):self.assertIn('24/40',self.runlink(URL+'?marketTicker='+KEY+'&side=no')['items'][0]['history'])
    def test_combo(self):self.assertEqual(self.runlink('https://kalshi.com/markets/KXCOMBO-123')['items'][1]['side'],'no')
    def test_bad_host(self):self.assertNotIn('items',self.runlink(URL.replace('.com','.com.invalid')))
    def test_foreign(self):self.assertNotIn('items',self.runlink(URL,ticker='OTHER-1',side='yes'))
    def test_no_side(self):self.assertTrue(self.runlink(URL+'?market='+KEY)['items'][0]['choose'])
    def test_incomplete(self):self.assertNotIn('items',self.runlink('https://kalshi.com/'))
    def test_share_link_and_safelink(self):
        short='https://kalshi.com/s/m/KXMVECROSSCATEGORY-S2026O5URLERL62TACVCN/PX6Y4VQFE?r=mnhbxoov'
        self.assertEqual(links.parse_link(short),('KXMVECROSSCATEGORY-S2026O5URLERL62TACVCN','KXMVECROSSCATEGORY-S2026O5URLERL62TACVCN-PX6Y4VQFE',''))
        wrapped='https://nam02.safelinks.protection.outlook.com/?url=https%3A%2F%2Fkalshi.com%2Fs%2Fm%2FKXMVECROSSCATEGORY-S2026O5URLERL62TACVCN%2FPX6Y4VQFE%3Fr%3Dmnhbxoov&data=05%7C02%7C&reserved=0'
        self.assertEqual(links.parse_link(wrapped),('KXMVECROSSCATEGORY-S2026O5URLERL62TACVCN','KXMVECROSSCATEGORY-S2026O5URLERL62TACVCN-PX6Y4VQFE',''))
        bad='https://nam02.safelinks.protection.outlook.com/?url=https%3A%2F%2Fevil.example%2Fs%2Fm%2FA-B%2FC&reserved=0'
        with self.assertRaises(ValueError): links.parse_link(bad)
    def test_combo_summary_math(self):
        m=dict(allowed_leg_misses=0,last_price_dollars='0.0130',yes_ask_dollars='1.0000')
        legs=[dict(label='A',player=dict(games=50,rate=0.5)),dict(label='B',player=dict(games=50,rate=0.4)),dict(label='C',player=None)]
        cb=links.combo_summary(m,'yes',legs,self.db)
        self.assertAlmostEqual(cb['independent_product'],0.2,places=5)
        self.assertAlmostEqual(cb['market_implied'],0.013,places=4)
        self.assertEqual(cb['used_legs'],2)
        self.assertEqual(cb['skipped'],['C'])
        self.assertNotIn('ask_price',cb)
        cb_no=links.combo_summary(m,'no',legs,self.db)
        self.assertAlmostEqual(cb_no['independent_product'],0.8,places=5)
    def test_polymarket_and_sportsbooks(self):
        def fake_poly(url,deadline):
            return [dict(slug='test-ev',title='Test Event',markets=[dict(slug='test-mkt',question='Will X happen?',outcomes='["Yes","No"]',outcomePrices='["0.62","0.38"]',active=True,closed=False,description='Test rules')])]
        r=links.resolve(dict(url='https://polymarket.com/event/test-ev'),self.db,app.analyze,mock,fake_poly)
        self.assertEqual(r['status'],'imported')
        self.assertIn('62.0%',r['items'][0]['quote'])
        for book,url in [
            ('DraftKings','https://sportsbook.draftkings.com/event/123'),
            ('FanDuel','https://sportsbook.fanduel.com/basketball/123'),
            ('PrizePicks','https://app.prizepicks.com/entry/abc'),
            ('Underdog','https://underdogfantasy.com/pick-em/abc'),
            ('BetMGM','https://sports.betmgm.com/en/sports'),
            ('Sleeper','https://sleeper.com/picks/abc'),
        ]:
            res=links.resolve(dict(url=url),self.db,app.analyze,mock,fake_poly)
            self.assertEqual(res['status'],'needs_details')
            self.assertIn(book,res['summary'])

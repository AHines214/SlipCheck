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

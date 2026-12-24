import datetime as dt,sqlite3,unittest
import features,history,players,links,app,venues,research
from unittest.mock import patch
import json
TODAY=dt.date(2026,12,18)
NBA='KXNBAGAME-26DEC18CHISAS-SAS'
NFL='KXNFLGAME-26DEC19SEAPHI-SEA'
class Context(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        players.bootstrap()
        cls.db=sqlite3.connect(players.ROOT/'history.sqlite')
        cls.nba=features.analyze(cls.db,NBA,TODAY)
        cls.nfl=features.analyze(cls.db,NFL,TODAY)
    @classmethod
    def tearDownClass(cls):cls.db.close()
    def test_registry(self):
        for c in [self.nba,self.nfl]:
            for side in c['teams']:
                self.assertEqual(list(range(1,81)),[f['id'] for f in side['features']])
                self.assertTrue(all(f['note'] for f in side['features']))
    def test_known(self):
        f=self.nba['teams'][0]['features']
        self.assertEqual(f[2]['value'],'5')
        self.assertEqual(f[14]['state'],'missing')
        self.assertEqual(f[64]['state'],'n/a')
        self.assertEqual(f[10]['state'],'estimated')
    def test_prior(self):
        a=self.nfl['teams'][0]
        self.assertEqual(a['team'],'SEA')
        self.assertTrue(all(r['day']<self.nfl['cutoff'] for r in a['past']))
        self.assertEqual(a['features'][12]['value'],'+3 h')
    def test_missing_early_availability(self):
        a=features.analyze(self.db,'KXNBAGAME-24DEC18CHISAS-SAS',TODAY)
        self.assertEqual(a['teams'][0]['features'][20]['state'],'missing')
    def test_name(self):
        self.assertEqual(players.norm('Nikola Jokić'),players.norm('NIKOLA JOKIC'))
    def test_time_leakage(self):
        data=players.prior(self.db,'Desmond Bane','2025-01-01')
        self.assertTrue(len(data)==50 and all(r[0]<'2025-01-01' for r in data))
    def test_prop(self):
        m=dict(ticker='KXNBA3PT-26DEC17PORIND-PORTCAMARA33-3',yes_sub_title='Toumani Camara: 3+',floor_strike=2.5)
        got=players.prop(self.db,m,'yes',TODAY)
        self.assertEqual(got['player']['games'],50)
        self.assertIsNone(players.prop(self.db,dict(m,floor_strike=3.5),'yes',TODAY))
        self.assertIsNone(players.prop(self.db,dict(m,yes_sub_title='Someone Else: 3+'),'yes',TODAY))
    def test_prop_card(self):
        m=dict(ticker='KXNBA3PT-26DEC17PORIND-PORTCAMARA33-3',yes_sub_title='Toumani Camara: 3+',floor_strike=2.5)
        c=links.describe(m,'yes',self.db,app.analyze)
        self.assertEqual(c['context']['teams'][0]['team'],'POR')
        self.assertEqual(c['context']['teams'][1]['team'],'IND')
    def test_nfl_prop(self):
        m=dict(ticker='KXNFLPASSYDS-26DEC19SEAPHI-SEASDARNOLD14-200',yes_sub_title='Sam Darnold: 200+',floor_strike=199.5)
        self.assertEqual(players.prop(self.db,m,'yes',TODAY)['player']['field'],'passyd')
    def test_manual_nfl_and_ocr_cleanup(self):
        text='C.J. Stroud over 219.5 pass yards\nTank Bigsby under 68.5 rush + rec yards\nJawhar Jordan under 10.5 rush attempts'
        r=app.analyze(self.db,dict(day='2026-12-24',text=text,confirmed=True))
        self.assertEqual(len(r['legs']),3)
        self.assertEqual(r['legs'][0]['league'],'NFL')
        self.assertEqual(r['legs'][0]['games'],50)
        self.assertEqual(r['legs'][1]['stat'],'rush + rec yards')
        self.assertGreaterEqual(r['legs'][1]['games'],20)
        self.assertLessEqual(r['legs'][1]['games'],50)
        self.assertIn('games',r['legs'][2])
        self.assertEqual(r['status'],'insufficient_data')
        cleaned=app.clean_ocr('8 Picks\nTexans vs Eagles + 7:15pm\nC.J. Stroud\nOver 219.5 Pass Yards\nTank Bigsby\nUnder 68.5 Rush + Rec Yards\n')
        self.assertEqual(cleaned,'C.J. Stroud Over 219.5 Pass Yards\nTank Bigsby Under 68.5 Rush + Rec Yards')
    def test_manual_nba_other_stats(self):
        r=app.analyze(self.db,dict(day='2026-12-24',text='Desmond Bane over 19.5 points',confirmed=True))
        self.assertEqual(r['legs'][0]['league'],'NBA')
        self.assertEqual(r['legs'][0]['stat'],'points')
        self.assertEqual(r['legs'][0]['games'],50)
    def test_partial_skip_unsupported_legs(self):
        text='C.J. Stroud over 219.5 pass yards\nAJ Dillon under 7.5 fake stat'
        r=app.analyze(self.db,dict(day='2026-12-24',text=text,confirmed=True))
        self.assertEqual(r['status'],'needs_details')
        self.assertEqual(len(r['legs']),1)
        self.assertEqual(r['skipped'],['AJ Dillon under 7.5 fake stat'])
        self.assertIsNone(r['all_hit_rate'])
    def test_longest_rush_and_rec(self):
        r=app.analyze(self.db,dict(day='2026-12-24',text='AJDillon under 7.5 longest rush',confirmed=True))
        self.assertEqual(len(r['legs']),1)
        self.assertEqual(r['legs'][0]['player'],'AJ Dillon')
        self.assertEqual(r['legs'][0]['stat'],'longest rush')
        self.assertGreaterEqual(r['legs'][0]['games'],20)
    def test_nfl_tds(self):
        r=app.analyze(self.db,dict(day='2026-12-24',text='C.J. Stroud over 1.5 pass TDs\nWoody Marks over 0.5 anytime TD',confirmed=True))
        self.assertEqual(len(r['legs']),2)
        self.assertEqual(r['legs'][0]['stat'],'pass TDs')
        self.assertEqual(r['legs'][0]['games'],50)
        self.assertEqual(r['legs'][1]['stat'],'anytime TD')
        self.assertGreaterEqual(r['legs'][1]['games'],20)
        m1=dict(ticker='KXNFLPASSTDS-26DEC24HOUPHI-HOUCSTROUD7-2',yes_sub_title='C.J. Stroud: 2+',floor_strike=1.5)
        m2=dict(ticker='KXNFLTD-26DEC24HOUPHI-HOUWMARKS4-1',yes_sub_title='Woody Marks: 1+',floor_strike=0.5)
        self.assertEqual(players.prop(self.db,m1,'yes',dt.date(2026,12,24))['player']['field'],'passtd')
        self.assertEqual(players.prop(self.db,m2,'yes',dt.date(2026,12,24))['player']['field'],'anytd')
    def test_dfs_sides_and_combo_output(self):
        text='C.J. Stroud higher 219.5 pass yards\nTank Bigsby less 68.5 rush + rec yards\nDalton Schultz more 23.5 receiving yards'
        r=app.analyze(self.db,dict(day='2026-12-24',text=text,confirmed=True))
        self.assertEqual([l['side'] for l in r['legs']],['over','under','over'])
        self.assertEqual(r['combo']['used_legs'],3)
        self.assertIn('independent_product',r['combo'])
    def test_kalshi_pasted_slip_text(self):
        text='\n'.join([
            'HOU Texans vs PHI Eagles',
            'C.J. Stroud: 2+ passing TDs 43%',
            'C.J. Stroud: 200+ passing yards 62%',
            'Dalton Schultz: 25+ receiving yards 47%',
            'Woody Marks: 10+ receiving yards 58%',
            'No · Jawhar Jordan: 50+ rushing yards 71%',
            'No · AJ Dillon: 15+ rushing yards 48%',
            'No · Tank Bigsby: 70+ rushing yards 67%',
            'Woody Marks: 1+ touchdowns 35%',
        ])
        r=app.analyze(self.db,dict(day='2026-12-24',text=text,confirmed=True))
        self.assertEqual(len(r['legs']),8)
        self.assertNotIn('skipped',r)
        self.assertEqual([l['side'] for l in r['legs']],['over','over','over','over','under','under','under','over'])
        self.assertEqual(r['legs'][0]['line'],1.5)
        self.assertEqual(r['legs'][4]['line'],49.5)
        self.assertEqual(r['combo']['used_legs'],7)
    def test_multiline_and_bullets_and_pra(self):
        text='1. C.J. Stroud\nOver 219.5 Pass Yds -110\n• Woody Marks (HOU)\nMore 0.5 Anytime TD\nNikola Jokic O 45.5 PRA @ 1.91\nPayout: $100'
        r=app.analyze(self.db,dict(day='2026-12-24',text=text,confirmed=True))
        self.assertEqual(len(r['legs']),3)
        self.assertEqual([l['stat'] for l in r['legs']],['pass yards','anytime TD','pts+reb+ast'])
        self.assertNotIn('Desmond Bane',app.analyze(self.db,dict(day='2026-12-24',text='garbage line',confirmed=True))['summary'])
    def test_roster(self):
        self.assertTrue(len(self.nfl['teams'][0]['players'])>=30)
        self.assertTrue(all(x['games']<=5 for x in self.nba['teams'][1]['players']))
    def test_venues(self):
        for l in history.TEAMS:
            for t in history.TEAMS[l]: self.assertAlmostEqual(venues.distance(l,t,t),0)
    def test_holdout(self):
        for lg in ('NBA','NFL'):
            rows=list(research.sample(self.db,lg))
            self.assertEqual({r[0] for r in rows},{2021,2022,2023,2024})
            self.assertTrue(all(len(r[2])==36 for r in rows))
    def test_indoor_no_forecast(self):
        with patch('urllib.request.urlopen') as call:
            self.assertIsNone(features.forecast(self.db,NBA))
            call.assert_not_called()
    def test_coverage(self):
        self.assertGreaterEqual(self.db.execute('SELECT count(*) FROM box').fetchone()[0],286090)
        self.assertFalse(self.db.execute('SELECT 1 FROM box WHERE load<0 OR triples>tpa LIMIT 1').fetchone())

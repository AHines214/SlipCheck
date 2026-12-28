"""Single-user local NBA historical replay. Python 3.10+."""
import forecast_lab, time, threading, collections
import history,players,features,model,extrasports,moneyline,scoreboard
import csv, datetime as dt, json, math, os, pathlib, re, sqlite3, subprocess, sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse

ROOT=pathlib.Path(__file__).resolve().parent
def date(s): return dt.date.fromisoformat(s)
def connect(path):
    db=sqlite3.connect(path)
    db.execute("CREATE TABLE IF NOT EXISTS games(day TEXT, available TEXT, player TEXT, mins REAL, attempts INTEGER, made INTEGER, PRIMARY KEY(day,player))")
    return db

def ingest(db,path):
    seen=set()
    with open(path,encoding='utf-8-sig',newline='') as f,db:
        for r in csv.DictReader(f):
            day,available=date(r['day']),date(r['available'])
            name=r['player'].strip().casefold()
            m,a,k=float(r['minutes']),int(r['attempts']),int(r['made'])
            if not (name and available>=day and 0<=m<=100 and 0<=k<=a<=100 and (m or not a)):
                raise ValueError(f'Invalid row for {name} on {day}')
            if (day,name) in seen: raise ValueError('Duplicate player day in file')
            seen.add((day,name))
            db.execute('INSERT OR REPLACE INTO games VALUES(?,?,?,?,?,?)',(day.isoformat(),available.isoformat(),name,m,a,k))
    return len(seen)

STATS={
    'made threes':('NBA','triples','made threes'),'threes':('NBA','triples','made threes'),
    'threes made':('NBA','triples','made threes'),'3pm':('NBA','triples','made threes'),
    '3pt':('NBA','triples','made threes'),'3-pt':('NBA','triples','made threes'),
    '3ptm':('NBA','triples','made threes'),'3pt made':('NBA','triples','made threes'),
    '3-pt made':('NBA','triples','made threes'),'3s':('NBA','triples','made threes'),
    "3's":('NBA','triples','made threes'),'3s made':('NBA','triples','made threes'),
    "3's made":('NBA','triples','made threes'),'triples':('NBA','triples','made threes'),
    '3fg':('NBA','triples','made threes'),'3fgm':('NBA','triples','made threes'),
    '3-pointers':('NBA','triples','made threes'),'3-pointers made':('NBA','triples','made threes'),
    '3 pointers':('NBA','triples','made threes'),'3 pointers made':('NBA','triples','made threes'),
    '3-pointer':('NBA','triples','made threes'),'3 pointer':('NBA','triples','made threes'),
    '3 point':('NBA','triples','made threes'),'3 points':('NBA','triples','made threes'),
    '3-point field goals':('NBA','triples','made threes'),'three-point fg':('NBA','triples','made threes'),
    'three-pointers':('NBA','triples','made threes'),'three-pointers made':('NBA','triples','made threes'),
    'three pointers':('NBA','triples','made threes'),'three pointers made':('NBA','triples','made threes'),
    '3pa':('NBA','tpa','3-pt attempts'),'3-pt attempts':('NBA','tpa','3-pt attempts'),
    '3pt attempts':('NBA','tpa','3-pt attempts'),'three-point attempts':('NBA','tpa','3-pt attempts'),
    'threes attempted':('NBA','tpa','3-pt attempts'),'3-pointers attempted':('NBA','tpa','3-pt attempts'),
    'fga':('NBA','fga','FG attempts'),'fg attempts':('NBA','fga','FG attempts'),
    'field goal attempts':('NBA','fga','FG attempts'),'shot attempts':('NBA','fga','FG attempts'),
    'fta':('NBA','fta','FT attempts'),'ft attempts':('NBA','fta','FT attempts'),
    'free throw attempts':('NBA','fta','FT attempts'),
    'turnovers':('NBA','tov','turnovers'),'turnover':('NBA','tov','turnovers'),
    'tov':('NBA','tov','turnovers'),'tovs':('NBA','tov','turnovers'),'to':('NBA','tov','turnovers'),
    'offensive rebounds':('NBA','oreb','offensive rebounds'),'offensive rebound':('NBA','oreb','offensive rebounds'),
    'oreb':('NBA','oreb','offensive rebounds'),'orebs':('NBA','oreb','offensive rebounds'),
    'off reb':('NBA','oreb','offensive rebounds'),'o-reb':('NBA','oreb','offensive rebounds'),
    'minutes':('NBA','load','minutes'),'minute':('NBA','load','minutes'),'mins':('NBA','load','minutes'),'min':('NBA','load','minutes'),
    'steals':('NBA','stl','steals'),'steal':('NBA','stl','steals'),'stl':('NBA','stl','steals'),'stls':('NBA','stl','steals'),
    'blocks':('NBA','blk','blocks'),'block':('NBA','blk','blocks'),'blk':('NBA','blk','blocks'),'blks':('NBA','blk','blocks'),
    'stocks':('NBA','stocks','steals+blocks'),'steals + blocks':('NBA','stocks','steals+blocks'),'steals+blocks':('NBA','stocks','steals+blocks'),
    'stl + blk':('NBA','stocks','steals+blocks'),'stl+blk':('NBA','stocks','steals+blocks'),
    'blks+stls':('NBA','stocks','blocks+steals'),'blks + stls':('NBA','stocks','blocks+steals'),
    'stls+blks':('NBA','stocks','steals+blocks'),'stls + blks':('NBA','stocks','steals+blocks'),
    'blocks+steals':('NBA','stocks','blocks+steals'),'blocks + steals':('NBA','stocks','blocks+steals'),
    'blk+stl':('NBA','stocks','blocks+steals'),'blk + stl':('NBA','stocks','blocks+steals'),
    'nba fantasy score':('NBA','nba_fs','fantasy score'),'fantasy score':('NBA','nba_fs','fantasy score'),
    'fantasy pts':('NBA','nba_fs','fantasy score'),'fantasy points':('NBA','nba_fs','fantasy score'),'fpts':('NBA','nba_fs','fantasy score'),
    'nfl fantasy score':('NFL','nfl_fs','fantasy score'),
    'nhl fantasy score':('NHL','nhl_fs','fantasy score'),'goalie fantasy score':('NHL','nhl_fs','fantasy score'),
    '3-pt attempted':('NBA','tpa','3-pt attempts'),'3-pt att':('NBA','tpa','3-pt attempts'),'3pt att':('NBA','tpa','3-pt attempts'),
    '3-pointers att':('NBA','tpa','3-pt attempts'),'3-pt fg made':('NBA','triples','made threes'),'3pt fg made':('NBA','triples','made threes'),
    '3-pt made fg':('NBA','triples','made threes'),
    'fg attempted':('NBA','fga','FG attempts'),'ft attempted':('NBA','fta','FT attempts'),'free throws att':('NBA','fta','FT attempts'),
    'off rebounds':('NBA','oreb','offensive rebounds'),'offensive rebs':('NBA','oreb','offensive rebounds'),'off. rebounds':('NBA','oreb','offensive rebounds'),
    'def rebounds':('NBA','dreb','defensive rebounds'),'defensive rebs':('NBA','dreb','defensive rebounds'),'def. rebounds':('NBA','dreb','defensive rebounds'),
    'fgm':('NBA','fgm','FG made'),'fg made':('NBA','fgm','FG made'),'field goals made':('NBA','fgm','FG made'),'field goals':('NBA','fgm','FG made'),
    'ftm':('NBA','ftm','FT made'),'ft made':('NBA','ftm','FT made'),'free throws made':('NBA','ftm','FT made'),'free throws':('NBA','ftm','FT made'),
    'defensive rebounds':('NBA','dreb','defensive rebounds'),'defensive rebound':('NBA','dreb','defensive rebounds'),
    'dreb':('NBA','dreb','defensive rebounds'),'drebs':('NBA','dreb','defensive rebounds'),'def reb':('NBA','dreb','defensive rebounds'),
    'fouls':('NBA','pf','fouls'),'personal fouls':('NBA','pf','fouls'),'pf':('NBA','pf','fouls'),
    'plus minus':('NBA','pm','plus/minus'),'plus/minus':('NBA','pm','plus/minus'),
    'double double':('NBA','dd','double-double'),'double-double':('NBA','dd','double-double'),'double doubles':('NBA','dd','double-double'),'dd':('NBA','dd','double-double'),
    'triple double':('NBA','trd','triple-double'),'triple-double':('NBA','trd','triple-double'),'triple doubles':('NBA','trd','triple-double'),
    'points':('NBA','pts','points'),'pts':('NBA','pts','points'),'point':('NBA','pts','points'),
    'rebounds':('NBA','reb','rebounds'),'reb':('NBA','reb','rebounds'),'rebs':('NBA','reb','rebounds'),
    'assists':('NBA','ast','assists'),'ast':('NBA','ast','assists'),'asts':('NBA','ast','assists'),
    'pts + reb + ast':('NBA','pra','pts+reb+ast'),'pts+reb+ast':('NBA','pra','pts+reb+ast'),
    'pts+rebs+asts':('NBA','pra','pts+reb+ast'),'pts + rebs + asts':('NBA','pra','pts+reb+ast'),'pts/rebs/asts':('NBA','pra','pts+reb+ast'),'p+r+a':('NBA','pra','pts+reb+ast'),
    'pra':('NBA','pra','pts+reb+ast'),'points + rebounds + assists':('NBA','pra','pts+reb+ast'),'points+rebs+asts':('NBA','pra','pts+reb+ast'),
    'pts + reb':('NBA','pr','pts+reb'),'pts+reb':('NBA','pr','pts+reb'),'pts+rebs':('NBA','pr','pts+reb'),'pts + rebs':('NBA','pr','pts+reb'),
    'points + rebounds':('NBA','pr','pts+reb'),'points+rebounds':('NBA','pr','pts+reb'),
    'pr':('NBA','pr','pts+reb'),'p+r':('NBA','pr','pts+reb'),
    'pts + ast':('NBA','pa','pts+ast'),'pts+ast':('NBA','pa','pts+ast'),'pts+asts':('NBA','pa','pts+ast'),'pts + asts':('NBA','pa','pts+ast'),
    'points + assists':('NBA','pa','pts+ast'),'points+assists':('NBA','pa','pts+ast'),
    'pa':('NBA','pa','pts+ast'),'p+a':('NBA','pa','pts+ast'),
    'reb + ast':('NBA','ra','reb+ast'),'reb+ast':('NBA','ra','reb+ast'),'rebs+asts':('NBA','ra','reb+ast'),'rebs + asts':('NBA','ra','reb+ast'),
    'rebounds + assists':('NBA','ra','reb+ast'),'rebounds+assists':('NBA','ra','reb+ast'),
    'ra':('NBA','ra','reb+ast'),'r+a':('NBA','ra','reb+ast'),
    'pass yd':('NFL','passyd','pass yards'),'passing yd':('NFL','passyd','pass yards'),
    'rush yd':('NFL','rushyd','rush yards'),'rushing yd':('NFL','rushyd','rush yards'),
    'receiving yd':('NFL','recyd','receiving yards'),'rec yd':('NFL','recyd','receiving yards'),
    'pass yards':('NFL','passyd','pass yards'),'passing yards':('NFL','passyd','pass yards'),
    'pass yds':('NFL','passyd','pass yards'),'passing yds':('NFL','passyd','pass yards'),
    'rush yards':('NFL','rushyd','rush yards'),'rushing yards':('NFL','rushyd','rush yards'),
    'rush yds':('NFL','rushyd','rush yards'),'rushing yds':('NFL','rushyd','rush yards'),
    'receiving yards':('NFL','recyd','receiving yards'),'rec yards':('NFL','recyd','receiving yards'),
    'receiving yds':('NFL','recyd','receiving yds'),'rec yds':('NFL','recyd','receiving yards'),
    'passing':('NFL','passyd','pass yards'),'rushing':('NFL','rushyd','rush yards'),'receiving':('NFL','recyd','receiving yards'),
    'pass + rush yards':('NFL','passrush','pass + rush yards'),'pass+rush yards':('NFL','passrush','pass + rush yards'),
    'passing + rushing yards':('NFL','passrush','pass + rush yards'),'passing+rushing yards':('NFL','passrush','pass + rush yards'),
    'passing+rushing yds':('NFL','passrush','pass + rush yards'),'pass + rush yds':('NFL','passrush','pass + rush yards'),
    'pass+rush yds':('NFL','passrush','pass + rush yards'),'pass+rush yd':('NFL','passrush','pass + rush yards'),
    'pass+rush':('NFL','passrush','pass + rush yards'),'pass + rush':('NFL','passrush','pass + rush yards'),
    'passing+rushing':('NFL','passrush','pass + rush yards'),'total yards':('NFL','passrush','pass + rush yards'),
    'rec + rush yds':('NFL','rushrec','rush + rec yards'),'rec+rush yds':('NFL','rushrec','rush + rec yards'),
    'rushing+receiving yards':('NFL','rushrec','rush + rec yards'),'rushing+receiving yds':('NFL','rushrec','rush + rec yards'),
    'rushing+receiving':('NFL','rushrec','rush + rec yards'),'rush+rec yd':('NFL','rushrec','rush + rec yards'),
    'scrimmage':('NFL','rushrec','rush + rec yards'),
    'total tds':('NFL','totaltd','total TDs'),'total touchdowns':('NFL','totaltd','total TDs'),
    'pass + rush tds':('NFL','totaltd','total TDs'),'pass+rush tds':('NFL','totaltd','total TDs'),
    'pass+rush+rec tds':('NFL','totaltd','total TDs'),'pass + rush + rec tds':('NFL','totaltd','total TDs'),
    'pass+rush+rec td':('NFL','totaltd','total TDs'),'pass + rush + rec td':('NFL','totaltd','total TDs'),
    'passing+rushing+receiving tds':('NFL','totaltd','total TDs'),
    'rush+rec tds':('NFL','anytd','rush + rec TDs'),'rush + rec tds':('NFL','anytd','rush + rec TDs'),
    'rush+rec td':('NFL','anytd','rush + rec TDs'),'rush + rec td':('NFL','anytd','rush + rec TDs'),
    'rushing+receiving tds':('NFL','anytd','rush + rec TDs'),
    'passing + rushing tds':('NFL','totaltd','total TDs'),'anytime scorer':('NFL','anytd','anytime TD'),
    'offensive snaps':('NFL','offsnaps','offensive snaps'),'off snaps':('NFL','offsnaps','offensive snaps'),
    'snaps':('NFL','offsnaps','offensive snaps'),
    'defensive snaps':('NFL','defsnaps','defensive snaps'),'def snaps':('NFL','defsnaps','defensive snaps'),
    'completions':('NFL','comp','completions'),'pass completions':('NFL','comp','completions'),'passing completions':('NFL','comp','completions'),'pass comp':('NFL','comp','completions'),'passing comp':('NFL','comp','completions'),'comp':('NFL','comp','completions'),
    'interceptions':('NFL','ints','interceptions thrown'),'interception':('NFL','ints','interceptions thrown'),'ints':('NFL','ints','interceptions thrown'),'int':('NFL','ints','interceptions thrown'),'pass interceptions':('NFL','ints','interceptions thrown'),'ints thrown':('NFL','ints','interceptions thrown'),
    'sacks taken':('NFL','sacks_taken','sacks taken'),'times sacked':('NFL','sacks_taken','sacks taken'),
    'pass first downs':('NFL','pass_fd','passing 1st downs'),'passing first downs':('NFL','pass_fd','passing 1st downs'),
    'rush first downs':('NFL','rush_fd','rushing 1st downs'),'rushing first downs':('NFL','rush_fd','rushing 1st downs'),
    'rec first downs':('NFL','rec_fd','receiving 1st downs'),'receiving first downs':('NFL','rec_fd','receiving 1st downs'),
    'fumbles lost':('NFL','fuml','fumbles lost'),'fumble lost':('NFL','fuml','fumbles lost'),
    'field goals made':('NFL','fgm_k','field goals made'),'field goal made':('NFL','fgm_k','field goals made'),'kicking fg':('NFL','fgm_k','field goals made'),'fgs made':('NFL','fgm_k','field goals made'),
    'field goal attempts':('NFL','fg_att','FG attempts'),'fg attempts kicked':('NFL','fg_att','FG attempts'),
    'extra points':('NFL','patm','extra points made'),'extra points made':('NFL','patm','extra points made'),'extra pts made':('NFL','patm','extra points made'),'extra pts':('NFL','patm','extra points made'),'xp made':('NFL','patm','extra points made'),'pat made':('NFL','patm','extra points made'),'pats made':('NFL','patm','extra points made'),'pat':('NFL','patm','extra points made'),'xp':('NFL','patm','extra points made'),'xpm':('NFL','patm','extra points made'),
    'longest field goal':('NFL','fg_long','longest FG'),'longest fg':('NFL','fg_long','longest FG'),
    'kicking points':('NFL','kick_pts','kicking points'),'kicking pts':('NFL','kick_pts','kicking points'),'kicker points':('NFL','kick_pts','kicking points'),
    'sacks':('NFL','def_sacks','sacks'),'sack':('NFL','def_sacks','sacks'),'defensive sacks':('NFL','def_sacks','sacks'),
    'tackles':('NFL','tackles','tackles'),'total tackles':('NFL','tackles','tackles'),'tackles + assists':('NFL','tackles','tackles'),'tackles+assists':('NFL','tackles','tackles'),'tackles and assists':('NFL','tackles','tackles'),'tackles+ast':('NFL','tackles','tackles'),'tackles + ast':('NFL','tackles','tackles'),'tackles+asts':('NFL','tackles','tackles'),'tackles + asts':('NFL','tackles','tackles'),'tkl+ast':('NFL','tackles','tackles'),'tkl + ast':('NFL','tackles','tackles'),'tkl':('NFL','tackles','tackles'),
    'assisted tackles':('NFL','tkl_ast','assisted tackles'),'ast tackles':('NFL','tkl_ast','assisted tackles'),
    'solo tackles':('NFL','tkl_solo','solo tackles'),
    'tfl':('NFL','tfl','tackles for loss'),'tackles for loss':('NFL','tfl','tackles for loss'),
    'defensive interceptions':('NFL','def_int','def interceptions'),'def interceptions':('NFL','def_int','def interceptions'),
    'passes defended':('NFL','pdef','passes defended'),'pass deflections':('NFL','pdef','passes defended'),'pbu':('NFL','pdef','passes defended'),
    'qb hits':('NFL','qb_hits','QB hits'),'quarterback hits':('NFL','qb_hits','QB hits'),
    'forced fumbles':('NFL','ff','forced fumbles'),'ff':('NFL','ff','forced fumbles'),
    'recs':('NFL','catches','receptions'),
    'rush + rec yards':('NFL','rushrec','rush + rec yards'),'rush+rec yards':('NFL','rushrec','rush + rec yards'),
    'rush & rec yards':('NFL','rushrec','rush + rec yards'),'rush + rec yds':('NFL','rushrec','rush + rec yards'),
    'rush+rec yds':('NFL','rushrec','rush + rec yards'),'rush + rec':('NFL','rushrec','rush + rec yards'),
    'rush+rec':('NFL','rushrec','rush + rec yards'),'scrimmage yds':('NFL','rushrec','rush + rec yards'),
    'rushing + receiving yards':('NFL','rushrec','rush + rec yards'),'scrimmage yards':('NFL','rushrec','rush + rec yards'),
    'receptions':('NFL','catches','receptions'),'catches':('NFL','catches','receptions'),'rec':('NFL','catches','receptions'),
    'pass attempts':('NFL','att','pass attempts'),'passing attempts':('NFL','att','pass attempts'),'pass att':('NFL','att','pass attempts'),
    'rush attempts':('NFL','rush','rush attempts'),'rushing attempts':('NFL','rush','rush attempts'),
    'rush att':('NFL','rush','rush attempts'),'carries':('NFL','rush','rush attempts'),
    'targets':('NFL','targets','targets'),'tgt':('NFL','targets','targets'),
    'pass tds':('NFL','passtd','pass TDs'),'pass td':('NFL','passtd','pass TDs'),
    'passing tds':('NFL','passtd','pass TDs'),'passing td':('NFL','passtd','pass TDs'),
    'pass touchdowns':('NFL','passtd','pass TDs'),'passing touchdowns':('NFL','passtd','pass TDs'),
    'rush tds':('NFL','rushtd','rush TDs'),'rush td':('NFL','rushtd','rush TDs'),
    'rushing tds':('NFL','rushtd','rush TDs'),'rushing td':('NFL','rushtd','rush TDs'),
    'rush touchdowns':('NFL','rushtd','rush TDs'),'rushing touchdowns':('NFL','rushtd','rush TDs'),
    'receiving tds':('NFL','rectd','receiving TDs'),'receiving td':('NFL','rectd','receiving TDs'),
    'rec tds':('NFL','rectd','receiving TDs'),'rec td':('NFL','rectd','receiving TDs'),
    'receiving touchdowns':('NFL','rectd','receiving TDs'),'rec touchdowns':('NFL','rectd','receiving TDs'),
    'anytime td':('NFL','anytd','anytime TD'),'anytime tds':('NFL','anytd','anytime TD'),
    'anytime touchdown':('NFL','anytd','anytime TD'),'touchdowns':('NFL','anytd','anytime TD'),
    'touchdown':('NFL','anytd','anytime TD'),'tds':('NFL','anytd','anytime TD'),'td':('NFL','anytd','anytime TD'),
    'longest rush':('NFL','longrush','longest rush'),'long rush':('NFL','longrush','longest rush'),
    'longest rushing':('NFL','longrush','longest rush'),'longest carry':('NFL','longrush','longest rush'),
    'longest reception':('NFL','longrec','longest reception'),'long reception':('NFL','longrec','longest reception'),
    'longest rec':('NFL','longrec','longest reception'),'long rec':('NFL','longrec','longest reception'),
    'longest catch':('NFL','longrec','longest reception'),
    # NHL (hockey)
    'goals':('NHL','goals','goals'),'goal':('NHL','goals','goals'),'anytime goal':('NHL','goals','goals'),
    'shots on goal':('NHL','sog','shots on goal'),'shots':('NHL','sog','shots on goal'),'sog':('NHL','sog','shots on goal'),
    'saves':('NHL','saves','saves'),'goalie saves':('NHL','saves','saves'),
    'nhl points':('NHL','nhl_pts','points'),'hockey points':('NHL','nhl_pts','points'),
    'nhl assists':('NHL','nhl_ast','assists'),'hockey assists':('NHL','nhl_ast','assists'),
    'power play points':('NHL','nhl_ppp','power play points'),'pp points':('NHL','nhl_ppp','power play points'),
    'power-play points':('NHL','nhl_ppp','power play points'),'pp pts':('NHL','nhl_ppp','power play points'),
    'ppp':('NHL','nhl_ppp','power play points'),
    'nhl goals':('NHL','goals','goals'),'hockey goals':('NHL','goals','goals'),
    'hockey shots':('NHL','sog','shots on goal'),'nhl saves':('NHL','saves','saves'),
    'pp goals':('NHL','nhl_ppg','power play goals'),'power play goals':('NHL','nhl_ppg','power play goals'),'ppg':('NHL','nhl_ppg','power play goals'),
    'pim':('NHL','nhl_pim','penalty minutes'),'penalty minutes':('NHL','nhl_pim','penalty minutes'),
    'nhl plus minus':('NHL','nhl_pm','plus/minus'),'time on ice':('NHL','nhl_toi','time on ice'),'toi':('NHL','nhl_toi','time on ice'),
    'goals against':('NHL','nhl_ga','goals against'),'goals allowed':('NHL','nhl_ga','goals against'),'ga':('NHL','nhl_ga','goals against'),
    'shots against':('NHL','nhl_sa','shots faced'),'shots faced':('NHL','nhl_sa','shots faced'),'sa':('NHL','nhl_sa','shots faced'),
    # MLB (baseball)
    'hits':('MLB','mlb_h','hits'),'hit':('MLB','mlb_h','hits'),
    'home runs':('MLB','mlb_hr','home runs'),'home run':('MLB','mlb_hr','home runs'),'hr':('MLB','mlb_hr','home runs'),'hrs':('MLB','mlb_hr','home runs'),
    'rbis':('MLB','mlb_rbi','RBIs'),'rbi':('MLB','mlb_rbi','RBIs'),
    'total bases':('MLB','mlb_tb','total bases'),'tb':('MLB','mlb_tb','total bases'),
    'runs':('MLB','mlb_runs','runs'),'runs scored':('MLB','mlb_runs','runs'),
    'runs + rbis':('MLB','mlb_rr','R+RBI'),'runs+rbis':('MLB','mlb_rr','R+RBI'),'runs + rbi':('MLB','mlb_rr','R+RBI'),'runs+rbi':('MLB','mlb_rr','R+RBI'),'r+rbi':('MLB','mlb_rr','R+RBI'),
    'walks':('MLB','mlb_bb','walks'),'base on balls':('MLB','mlb_bb','walks'),'bb':('MLB','mlb_bb','walks'),
    'stolen bases':('MLB','mlb_sb','stolen bases'),'sb':('MLB','mlb_sb','stolen bases'),
    'hits + runs + rbis':('MLB','mlb_hrr','H+R+RBI'),'hits+runs+rbis':('MLB','mlb_hrr','H+R+RBI'),
    'hits + runs + rbi':('MLB','mlb_hrr','H+R+RBI'),'hits+runs+rbi':('MLB','mlb_hrr','H+R+RBI'),
    'h+r+rbis':('MLB','mlb_hrr','H+R+RBI'),'h + r + rbis':('MLB','mlb_hrr','H+R+RBI'),
    'h+r+rbi':('MLB','mlb_hrr','H+R+RBI'),'h + r + rbi':('MLB','mlb_hrr','H+R+RBI'),
    'h/r/rbi':('MLB','mlb_hrr','H+R+RBI'),
    'batter strikeouts':('MLB','mlb_so','batter strikeouts'),'batter ks':('MLB','mlb_so','batter strikeouts'),'batter so':('MLB','mlb_so','batter strikeouts'),
    'hitter strikeouts':('MLB','mlb_so','batter strikeouts'),'hitter ks':('MLB','mlb_so','batter strikeouts'),'hitter so':('MLB','mlb_so','batter strikeouts'),
    'strikeouts':('MLB','mlb_k','strikeouts'),'ks':('MLB','mlb_k','strikeouts'),"k's":('MLB','mlb_k','strikeouts'),
    'pitcher strikeouts':('MLB','mlb_k','strikeouts'),'pitcher ks':('MLB','mlb_k','strikeouts'),'pitcher so':('MLB','mlb_k','strikeouts'),
    'strikeouts thrown':('MLB','mlb_k','strikeouts'),
    'outs':('MLB','mlb_outs','outs recorded'),'pitching outs':('MLB','mlb_outs','outs recorded'),'pitcher outs':('MLB','mlb_outs','outs recorded'),'outs recorded':('MLB','mlb_outs','outs recorded'),
    'earned runs':('MLB','mlb_er','earned runs'),'earned runs allowed':('MLB','mlb_er','earned runs'),'er allowed':('MLB','mlb_er','earned runs'),'er':('MLB','mlb_er','earned runs'),
    'hits allowed':('MLB','mlb_ha','hits allowed'),'pitcher hits allowed':('MLB','mlb_ha','hits allowed'),
    'walks allowed':('MLB','mlb_bba','walks allowed'),'pitcher walks':('MLB','mlb_bba','walks allowed'),
    'singles':('MLB','mlb_1b','singles'),'single':('MLB','mlb_1b','singles'),'1b':('MLB','mlb_1b','singles'),
    'doubles':('MLB','mlb_2b','doubles'),'double':('MLB','mlb_2b','doubles'),'2b':('MLB','mlb_2b','doubles'),
    'mlb triples':('MLB','mlb_3b','triples'),'3b':('MLB','mlb_3b','triples'),
    'at bats':('MLB','mlb_ab','at bats'),'ab':('MLB','mlb_ab','at bats'),
    'plate appearances':('MLB','mlb_pa','plate appearances'),
    'pitches':('MLB','mlb_pitches','pitches thrown'),'pitches thrown':('MLB','mlb_pitches','pitches thrown'),'pitch count':('MLB','mlb_pitches','pitches thrown'),
    'home runs allowed':('MLB','mlb_hra','HR allowed'),'hr allowed':('MLB','mlb_hra','HR allowed'),
    'batters faced':('MLB','mlb_bf','batters faced'),'bf':('MLB','mlb_bf','batters faced'),
    'quality start':('MLB','mlb_qs','quality start'),'qs':('MLB','mlb_qs','quality start'),
}
STAT_RE='|'.join(re.escape(k) for k in sorted(STATS,key=len,reverse=True))
SIDE_MAP={'over':'over','higher':'over','more':'over','o':'over','under':'under','lower':'under','less':'under','u':'under'}
_TRAILING_JUNK_RE=re.compile(r'(?:(?:\s*(?:--+|—|–|−|×|✕|\u2713|\u2714))|(?:\s+x))+\s*$',re.I)
def _strip_trailing_junk(s):
    return _TRAILING_JUNK_RE.sub('',s).strip()
LEG_RE=re.compile(rf"^(?:(yes|no)\s*[·•:\-]\s*)?([\w .’'\-]+?)(?:\s*\([A-Z]{{2,4}}\))?\s*[:·•\-]?\s+(?:(over|under|higher|lower|more|less|o|u)\s+(\d{{1,3}}\.5)|(\d{{1,3}})\+)\s+({STAT_RE})(?:\s+(?:full\s+game|game|goblin|demon|taco|standard|promo|discount|discounted|flash\s*sale|alt|\d+(?:\.\d+)?%|[+-]\d{{3,4}}|@\s*\d+\.\d+|\$\d+(?:\.\d+)?))*(?:(?:\s*(?:--+|—|–|−|×|✕|\u2713|\u2714))|(?:\s+x))*$",re.I)
MATCHUP_RE=re.compile(r'^[A-Za-z0-9.\s]+?\s+(?:vs\.?|@|at)\s+[A-Za-z0-9.\s]+$',re.I)
NOISE_RE=re.compile(r'^(?:\d+(?:\.\d+)?%|[+-]\d{3,4}|\$[\d,]+(?:\.\d+)?|[\d,]+|\$?[\d.,]+\s+pays\s+\$?[\d.,]+|\d+\s+market\s+combos?|[\W_]+|\d{1,2}:\d{2}(?:\s*[ap]m)?|\d+\s+picks?|\d+\s+more\b.*|x\s*combo|combo|sgp|same\s+game|safari|chrome|lte|5g|wifi|done|share|edit|copy|cancel|search|return|filter|more|less|higher|lower|open|settled|cash\s*out|slip|bet\s*slip|your\s+picks?|my\s+picks?|selected\s+picks?|your\s+slip|your\s+combo|lineup|your\s+lineup|power\s+play|flex\s+play|power|flex|goblin|demon|taco|standard|promo|discount|discounted|flash\s*sale|pick\s+more|submit\s+lineup|place\s+lineup|place\s+order|place\s+bet|review\s+order|submit|continue|confirm|buy|clear\s+all|remove\s+all|edit\s+slip|add\s+to\s+slip|max\s+payout.*|potential\s+payout.*|est\.?\s+payout.*|total\s+payout.*|win\s+up\s+to.*|payout.*|to\s+win\s+\$?[\d.,]+|to\s+pay.*|entry.*|less\s*[/|]\s*more|more\s*[/|]\s*less|[a-zA-Z]{1,3})$',re.I)
SLIP_HEADER_RE=re.compile(r'^(?:[^\w]*)(?:your\s+picks?|my\s+picks?|selected\s+picks?|your\s+slip|your\s+combo|combo\s+picks?|picks?\s+in\s+(?:your\s+)?slip|your\s+bet|bet\s+slip)(?:\s*(?:clear\s+all|remove\s+all|edit|[\(\[]?\d+[\)\]]?))*\s*[:·•\-–—]?\s*$',re.I)
TEAM_POS_RE=re.compile(r'^[A-Z]{2,4}\s*[-–—]\s*[A-Z]{1,3}(?:\s*[·•\-–—]\s*.*)?$')
LOOKS_LIKE_LEG=re.compile(r'(?:\d+\.5|\d+\+|\b(?:over|under|higher|lower)\b|\bmore\b(?!\s+[a-z]?$))',re.I)

def _is_pick_like(s):
    """True if a single line looks like a real prop/ML/spread/total selection."""
    t=_strip_trailing_junk(s.strip())
    if not t or NOISE_RE.fullmatch(t): return False
    if LEG_RE.fullmatch(re.sub(r'\s+',' ',t)): return True
    if re.search(r'\b(?:to\s+win|moneyline|money\s+line|ml)\b',t,re.I) and moneyline.parse_team_leg(t): return True
    if moneyline.parse_spread_leg(t) or moneyline.parse_total_leg(t): return True
    return bool(LOOKS_LIKE_LEG.search(t))

def _slice_kalshi_picks(text):
    """If a Kalshi-style slip header (e.g. 'Your picks (4)') appears WITH real picks below it, slice from there down.
    Never affects PrizePicks/DK/FD/Underdog/other sportsbooks without that header, nor a trailing footer header."""
    raw_lines=text.splitlines()
    for i in range(len(raw_lines)-1,-1,-1):
        cand=raw_lines[i].strip().strip('.,;:')
        if SLIP_HEADER_RE.fullmatch(cand):
            below=raw_lines[i+1:]
            if any(_is_pick_like(x) for x in below):
                return '\n'.join(below)
    return text

def _matchup_pair(s):
    """Extract (lg, code1, code2, name1, name2) from a bare matchup header like 'Bears vs Packers'."""
    if not MATCHUP_RE.fullmatch(s) or re.search(r'\d',s): return None
    hits=moneyline._match_teams(s)
    if len(hits)<2: return None
    t1=hits[0][2]
    t2=next((h[2] for h in hits[1:] if h[2][0]==t1[0] and h[2][1]!=t1[1]),None)
    if not t2: return None
    return (t1[0],t1[1],t2[1],t1[2],t2[2])

def _attach_matchup(s,ctx):
    """If s is a single-team ML/spread pick without an opponent and matches the last matchup header, attach the opponent."""
    if not ctx: return s
    lg_c,c1,c2,n1,n2=ctx
    p=moneyline.parse_team_leg(s) or moneyline.parse_spread_leg(s)
    if not p or p.get('opponent') or p.get('league')!=lg_c: return s
    if p['team']==c1: other=n2
    elif p['team']==c2: other=n1
    else: return s
    m_pre=re.match(r'^((?:yes|no)\s*[·•:\-]\s*)(.*)$',s,re.I)
    if m_pre:
        return f"{m_pre.group(1)}{other} vs {m_pre.group(2)}"
    return f"{other} vs {s}"

def normalize_lines(raw):
    """Pair multi-line sportsbook pastes, preserve matchup context, and keep unknown lines."""
    raw=_slice_kalshi_picks(raw)
    pre=[]; ctx=None
    for s in raw.splitlines():
        s=_strip_trailing_junk(re.sub(r'^(?:[\u2022•\-\*]+\s*|\d+[.)]\s+|pick:\s*)','',s.strip(),flags=re.I))
        if not s: continue
        if TEAM_POS_RE.fullmatch(s): continue
        if re.search(r'\b(?:to\s+win|moneyline|money\s+line|ml)\b',s,re.I) and moneyline.parse_team_leg(s):
            pre.append(_attach_matchup(s,ctx))
            continue
        if moneyline.parse_spread_leg(s) or moneyline.parse_total_leg(s):
            pre.append(_attach_matchup(s,ctx))
            continue
        if MATCHUP_RE.fullmatch(s) and not re.search(r'\d',s):
            mp=_matchup_pair(s)
            if mp: ctx=mp
            continue
        if NOISE_RE.fullmatch(s): continue
        pre.append(s)
    prop_start=re.compile(r'^(?:(?:over|under|higher|lower|more|less|o|u)\s+\d{1,3}(?:\.\d+)?|\d{1,3}\+)\s+[a-z0-9]',re.I)
    name_only=re.compile(r"^(?:[A-Z][\w.’'\-]*(?:\s+[A-Z][\w.’'\-]*){1,3}(?:\s*\([A-Z]{2,4}\))?|[A-Z]{2,}[a-z][\w.’'\-]*):?$")
    out=[]; i=0
    while i<len(pre):
        cur=pre[i]
        if i+1<len(pre) and name_only.fullmatch(cur) and prop_start.match(pre[i+1]):
            out.append(cur.rstrip(':')+' '+pre[i+1])
            i+=2
        else:
            out.append(cur)
            i+=1
    return out

def parse_market_prob(line):
    """Extract implied probability from trailing %, American odds, decimal odds, or $price."""
    s=line.strip()
    m=re.search(r'(\d{1,2}(?:\.\d+)?|100)\s*%\s*$',s)
    if m:
        v=float(m.group(1))/100.0
        return round(v,4) if 0<v<1 else None
    m=re.search(r'\$\s*(0?\.\d+)\s*$',s)
    if m:
        v=float(m.group(1))
        return round(v,4) if 0<v<1 else None
    m=re.search(r'@\s*(\d+\.\d+)\s*$',s)
    if m:
        d=float(m.group(1))
        return round(1.0/d,4) if d>1.0 else None
    m=re.search(r'([+-]\d{3,4})\s*$',s)
    if m:
        a=int(m.group(1))
        if a<=-100: return round((-a)/((-a)+100.0),4)
        if a>=100: return round(100.0/(a+100.0),4)
    return None

def parse(line):
    s=_strip_trailing_junk(re.sub(r'\s+',' ',line.strip()))
    m=LEG_RE.fullmatch(s)
    if not m: raise ValueError('Could not recognize that line. Try "Player over 219.5 pass yards", "Player: 200+ passing yards", or "Player more 2.5 threes".')
    prefix,player,side,threshold,count,stat=m.groups()
    lg,col,label=STATS[re.sub(r'\s+',' ',stat.strip().lower())]
    norm_side=SIDE_MAP[side.lower()] if side else 'over'
    if prefix and prefix.lower()=='no':
        norm_side='under' if norm_side=='over' else 'over'
    return (player.strip().casefold(),norm_side,float(threshold) if threshold else int(count)-.5,lg,col,label)

def prior(db,name,cut):
    rows=db.execute('SELECT day,mins,attempts,made FROM games WHERE player=? AND day<? AND available<? AND mins>0 ORDER BY day DESC LIMIT 50',(name,cut,cut)).fetchall()
    return rows if rows else players.prior(db,name,cut)

_ROSTER_CACHE={}

def _active_roster(db,lg,cut):
    """Cached list of active players (last 450 days) for fast initial/fuzzy OCR matching."""
    ck=(lg,str(cut)[:7])
    hit=_ROSTER_CACHE.get(ck)
    if hit: return hit
    try:
        lo=(dt.date.fromisoformat(str(cut))-dt.timedelta(days=450)).isoformat()
    except ValueError:
        lo='2024-01-01'
    rows=db.execute(
        "SELECT pid, name, lookup, max(day), count(*) FROM box WHERE lg=? AND day>=? AND day<? GROUP BY pid",
        (lg,lo,str(cut))
    ).fetchall()
    if len(rows)>=100:
        if len(_ROSTER_CACHE)>16: _ROSTER_CACHE.clear()
        _ROSTER_CACHE[ck]=rows
    return rows

def player_snapshot(db, lg, pid, cut):
    """Resolve display name and simulation position as of the prediction cutoff."""
    return db.execute(
        "SELECT name, pos FROM box WHERE lg=? AND pid=? AND day<? ORDER BY day DESC LIMIT 1",
        (lg, pid, str(cut)),
    ).fetchone()


def find_player_smart(db,lg,name,cut,col=None):
    pid=players.find(db,lg,name,cut)
    if pid: return pid,name
    # Split OCR-fused initials like "AJDillon" -> "AJ Dillon"
    m=re.fullmatch(r'([a-z]{2})([a-z]{3,})',name.strip(),re.I)
    if m:
        alt=m.group(1)+' '+m.group(2)
        pid=players.find(db,lg,alt,cut)
        if pid: return pid,alt
    if not players.active(db): return None,name
    cleaned=re.sub(r'\s+',' ',name.strip())
    key=players.norm(cleaned)
    if not key: return None,name
    roster=_active_roster(db,lg,cut)
    # 0. Disambiguate exact duplicate names (e.g. two NFL "Justin Jefferson" players — WR vs LB!)
    exact=[r for r in roster if r[2]==key]
    if len(exact)>1:
        if col and col in players.STAT_SQL:
            expr=players.STAT_SQL[col]
            scored=[]
            for r in exact:
                nn=db.execute(f"SELECT COUNT(*) FROM box WHERE lg=? AND pid=? AND day<? AND ({expr}) IS NOT NULL",(lg,r[0],str(cut))).fetchone()[0]
                scored.append((nn,r[3],r[4],r))
            scored.sort(key=lambda x:(x[0]>0,x[0],x[1],x[2]),reverse=True)
            if scored[0][0]>0: return scored[0][3][0],scored[0][3][1]
        exact.sort(key=lambda r:(r[3],r[4]),reverse=True)
        return exact[0][0],exact[0][1]
    # 1. Abbreviated first initial + last name (e.g., "N. Jokic", "S Curry", "C. Stroud")
    parts=cleaned.split()
    if len(parts)==2 and len(re.sub(r'\W','',parts[0]))==1:
        fi=re.sub(r'\W','',parts[0]).lower()
        ln=players.norm(parts[1])
        cands=[r for r in roster if r[2].startswith(fi) and r[2].endswith(ln) and len(r[2])>len(ln)]
        if len(cands)==1: return cands[0][0],cands[0][1]
        if cands:
            # Prefer unambiguous games leader (e.g. established starter)
            cands.sort(key=lambda r:(r[3],r[4]),reverse=True)
            if cands[0][4]>=cands[1][4]*1.5: return cands[0][0],cands[0][1]
    # 2. Unique last name only (e.g., "Jokic", "Mahomes", min 5 chars to avoid ambiguous common names)
    if len(parts)==1 and len(key)>=5:
        cands=[r for r in roster if r[2].endswith(key) and (r[1].split()[-1].casefold()==cleaned.casefold() or players.norm(r[1].split()[-1])==key)]
        if len(cands)==1: return cands[0][0],cands[0][1]
    # 3. Fuzzy OCR typo match (e.g., "Nikola Jokie", "Nikoia Jokic", "Nikola Joklc")
    import difflib
    lookups=[r[2] for r in roster]
    hits=difflib.get_close_matches(key,lookups,n=2,cutoff=0.80)
    if hits:
        s0=difflib.SequenceMatcher(None,key,hits[0]).ratio()
        s1=difflib.SequenceMatcher(None,key,hits[1]).ratio() if len(hits)>1 else 0.0
        if len(hits)==1 or s0-s1>=0.04:
            match=next((r for r in roster if r[2]==hits[0]),None)
            if match: return match[0],match[1]
    return None,name

def prior_for(db,lg,col,name,cut):
    if lg=='NBA' and col=='triples':
        rows=prior(db,name,cut)
        if rows: return rows
        pid,_=find_player_smart(db,lg,name,cut,col=col)
        if not pid: return []
        return db.execute("SELECT day,load,tpa,triples FROM box WHERE lg='NBA' AND pid=? AND day<? ORDER BY day DESC LIMIT 50",(pid,cut)).fetchall()
    pid,_=find_player_smart(db,lg,name,cut,col=col)
    if not pid or col not in players.STAT_SQL or not players.active(db): return []
    expr=players.STAT_SQL[col]
    rs=db.execute(f"SELECT day,load,{expr} FROM box WHERE lg=? AND pid=? AND day<? ORDER BY day DESC LIMIT 50",(lg,pid,cut)).fetchall()
    return [(d,load,None,val) for d,load,val in rs if val is not None]

def _build_warnings(report):
    """Hard-data-backed plain-English warnings citing exact numbers for a leg report."""
    w=[]
    md=report.get('model') or {}
    mp=md.get('prob')
    hr=report.get('historical_rate')
    l10=md.get('last10_rate')
    edge=md.get('edge')
    n=report.get('games') or 0
    hits=report.get('hits')
    is_team=report.get('stat') in ('moneyline','spread','puck line','run line','game total')
    if mp is not None and mp<0.45:
        w.append(f"Low projected hit chance: {100*mp:.1f}% (under 45%)")
    if hr is not None and n>0 and hr<0.50:
        if hits is not None and report.get('side')!='no':
            w.append(f"Low past hit rate: hit only {hits}/{n} games ({100*hr:.1f}%)")
        else:
            w.append(f"Low past hit rate: {100*hr:.1f}% over {n} games")
    if l10 is not None and hr is not None and (l10-hr)<=-0.15:
        drop=(hr-l10)*100
        w.append(f"Cooling off recently: {100*l10:.1f}% over last 10 vs {100*hr:.1f}% overall ({drop:.1f} pts lower)")
    mkt=report.get('market_prob')
    if edge is not None and edge<=-0.03:
        if mkt is not None and mp is not None:
            w.append(f"Overpriced vs market: price implies {100*mkt:.1f}%, model gives {100*mp:.1f}% ({100*edge:+.1f} pts)")
        else:
            w.append(f"Overpriced vs market: {100*edge:+.1f} pts edge")
    if mp is not None and hr is not None and abs(mp-hr)>=0.18:
        diff=(mp-hr)*100
        dir_txt='above' if diff>0 else 'below'
        w.append(f"Big gap vs past results: model {100*mp:.1f}% is {abs(diff):.1f} pts {dir_txt} past hit rate ({100*hr:.1f}%)")
    key_outs=[o for o in (report.get('team_out') or []) if o.get('key')]
    if key_outs:
        club=md.get('club') or 'Team'
        names=', '.join(f"{o['name']} ({o['status']})" for o in key_outs[:4])
        if is_team:
            w.append(f"Key {club} starters out: {names}")
        else:
            w.append(f"Key {club} teammates out: {names} (can shift role/minutes)")
    my_inj_pen=md.get('my_inj_pen') or 0.0
    if is_team and my_inj_pen>=2.0:
        club=md.get('club') or 'Team'
        w.append(f"Missing starter impact: -{my_inj_pen:.1f} pts applied to {club}'s projection")
    if n<20:
        w.append(f"Small sample: only {n} recorded game{'s' if n!=1 else ''} (<20)")
    return w

def analyze(db,q):
    try:
        if not isinstance(q,dict) or not isinstance(q.get('text'),str): raise ValueError('Supply ticket text.')
        raw=q['text'].strip()
        if urlparse(raw).scheme: raise ValueError('Link alone unverified. Import a screenshot or enter all legs.')
        raw_day=q.get('day')
        cut=date(str(raw_day)).isoformat() if raw_day else (dt.datetime.now(dt.timezone.utc)-dt.timedelta(hours=6)).date().isoformat()
        lines=normalize_lines(raw)
        if not 1<=len(lines)<=30: raise ValueError('Enter 1 to 30 selections.')
        if q.get('confirmed') is not True: raise ValueError('Confirm all selections, game date and rules first.')
        raw_items=[]; skipped=[]
        for s in lines:
            try:
                p=(*parse(s),parse_market_prob(s))
                raw_items.append(('prop',p,s))
            except ValueError:
                ml=moneyline.parse_team_leg(s)
                if ml: raw_items.append(('ml',(ml,parse_market_prob(s)),s)); continue
                sp=moneyline.parse_spread_leg(s)
                if sp: raw_items.append(('sp',(sp,parse_market_prob(s)),s)); continue
                tot=moneyline.parse_total_leg(s)
                if tot: raw_items.append(('tot',(tot,parse_market_prob(s)),s)); continue
                st=s.strip()
                if LOOKS_LIKE_LEG.search(st): skipped.append(st)
        if not raw_items:
            detail=(': '+', '.join(skipped)) if skipped else ''
            raise ValueError('No supported legs found'+detail+'.')
    except ValueError as e: return dict(status='needs_details',summary=str(e))
    active_db=players.active(db)
    # Deduplicate overlapping/repeated legs while preserving first-seen order & merging market_prob/opponent
    items=[]; legs=[]; seen_idx={}
    def _canon_key(kind,payload):
        if kind=='ml':
            ml,_=payload
            return ('ml',ml['league'],ml['team'],ml['side'])
        if kind=='sp':
            sp,_=payload
            return ('sp',sp['league'],sp['team'],sp['spread'])
        if kind=='tot':
            tot,_=payload
            return ('tot',tot['league'],tuple(sorted([tot['team'],tot['opp']])),tot['side'],tot['total'])
        name,side,line,lg,col,label,mkt_p=payload
        ident=None
        if active_db and lg in ('NBA','NFL'):
            pid,_=find_player_smart(db,lg,name,cut)
            if pid: ident=f'pid:{pid}'
        if not ident:
            ident=f'nm:{players.norm(name) or name.casefold()}'
        return ('prop',lg,ident,col,side,line)
    for kind,payload,src_line in raw_items:
        ck=_canon_key(kind,payload)
        if ck in seen_idx:
            idx=seen_idx[ck]
            ek,ep,es=items[idx]
            if kind in ('ml','sp','tot'):
                new_d,new_mp=payload
                old_d,old_mp=ep
                if kind in ('ml','sp') and not old_d.get('opponent') and new_d.get('opponent'):
                    old_d=dict(old_d,opponent=new_d['opponent'])
                if old_mp is None and new_mp is not None:
                    items[idx]=(ek,(old_d,new_mp),src_line)
                elif old_d is not ep[0]:
                    items[idx]=(ek,(old_d,old_mp),es)
            else:
                old_p=ep
                if old_p[6] is None and payload[6] is not None:
                    items[idx]=(ek,(*old_p[:6],payload[6]),src_line)
            continue
        seen_idx[ck]=len(items)
        items.append((kind,payload,src_line))
        if kind=='prop': legs.append(payload)
    # Build slip_opps FIRST from all ML/spread/total legs so props always match the slip's opponent
    slip_opps={}
    for kind,payload,_ in items:
        if kind=='ml':
            ml,_=payload
            lg_m,t_m,o_m=ml.get('league'),ml.get('team'),ml.get('opponent')
        elif kind=='sp':
            sp,_=payload
            lg_m,t_m,o_m=sp.get('league'),sp.get('team'),sp.get('opponent')
        elif kind=='tot':
            tot,_=payload
            lg_m,t_m,o_m=tot.get('league'),tot.get('team'),tot.get('opp')
        else:
            continue
        if lg_m and t_m and o_m:
            slip_opps.setdefault((lg_m,t_m),o_m)
            slip_opps.setdefault((lg_m,o_m),t_m)
    outs_cache={}; impact_cache={}
    def _get_outs(lg_x,club_x):
        if lg_x not in ('NBA','NFL') or not club_x: return []
        ck_o=(lg_x,club_x,cut)
        if ck_o in outs_cache: return outs_cache[ck_o]
        try:
            val=moneyline.live_key_outs(db,lg_x,club_x,cut) or []
        except Exception:
            val=[]
        outs_cache[ck_o]=val
        return val
    def _get_impact(lg_x,club_x):
        if lg_x not in ('NBA','NFL') or not club_x: return (0.0,[],'')
        ck_o=(lg_x,club_x,cut)
        if ck_o in impact_cache: return impact_cache[ck_o]
        try:
            val=moneyline.injury_impact(db,lg_x,club_x,cut)
        except Exception:
            val=(0.0,[],'')
        impact_cache[ck_o]=val
        return val
    VOLUME_STATS={
        'pts','reb','ast','triples','fga','pra','pr','pa','ra','fgm','tpa',
        'targets','recyd','catches','rush','rushyd','passyd','passrush','rushrec',
    }
    def _attach_meta(report,spec,lg_x=None,club_x=None,opp_x=None):
        md_r=report.get('model') or {}
        lg_u=lg_x or report.get('league')
        c_u=club_x or md_r.get('club')
        o_u=opp_x or md_r.get('opp')
        t_out=_get_outs(lg_u,c_u)
        o_out=_get_outs(lg_u,o_u)
        report['team_out']=t_out
        report['opp_out']=o_out
        report['warnings']=_build_warnings(report)
        if spec is not None:
            om={}
            if c_u and t_out: om[c_u]=t_out
            if o_u and o_out: om[o_u]=o_out
            if om: spec['outs_map']=om
    reports=[]; joint=None; specs=[]
    for kind,payload,src_line in items:
        if kind=='ml':
            ml,mkt_p=payload
            if not ml.get('opponent') and slip_opps.get((ml.get('league'),ml.get('team'))):
                ml=dict(ml,opponent=slip_opps[(ml['league'],ml['team'])])
            report,spec=moneyline.analyze_moneyline(db,ml,cut,mkt_p=mkt_p)
            report['source_line']=src_line
            _attach_meta(report,spec,ml.get('league'),ml.get('team'),ml.get('opponent'))
            reports.append(report)
            if spec: specs.append(spec)
            continue
        if kind=='sp':
            sp,mkt_p=payload
            if not sp.get('opponent') and slip_opps.get((sp.get('league'),sp.get('team'))):
                sp=dict(sp,opponent=slip_opps[(sp['league'],sp['team'])])
            report,spec=moneyline.analyze_spread(db,sp,cut,mkt_p=mkt_p)
            report['source_line']=src_line
            _attach_meta(report,spec,sp.get('league'),sp.get('team'),sp.get('opponent'))
            reports.append(report)
            if spec: specs.append(spec)
            continue
        if kind=='tot':
            tot,mkt_p=payload
            report,spec=moneyline.analyze_total(db,tot,cut,mkt_p=mkt_p)
            report['source_line']=src_line
            _attach_meta(report,spec,tot.get('league'),tot.get('team'),tot.get('opp'))
            reports.append(report)
            if spec: specs.append(spec)
            continue
        name,side,line,lg,col,label,mkt_p=payload
        # Handle NHL/MLB live API stats directly (and fallback NBA 'points'/'assists' to NHL if player not in NBA!)
        if lg in ('NHL','MLB'):
            report,spec=extrasports.analyze_extra(db,lg,name,side,line,col,label,cut)
            if mkt_p is not None:
                report['market_prob']=mkt_p
                if report.get('model'):
                    md=report['model']
                    md['edge']=round(md['prob']-mkt_p,4)
                    md['verdict']='value' if md['edge']>=0.03 else ('fade' if md['edge']<=-0.03 else 'fair')
            if spec:
                spec['market_prob']=mkt_p
                specs.append(spec)
            report['source_line']=src_line
            _attach_meta(report,spec)
            reports.append(report)
            continue
        rows=prior_for(db,lg,col,name,cut)
        # Disambiguate cross-sport stat names (PrizePicks "FG Made", "FG Attempts", "Fantasy Score", "Points", "Assists", "Triples")
        if not rows and active_db and lg=='NBA':
            nfl_map={'fgm':'fgm_k','fga':'fg_att','nba_fs':'nfl_fs'}
            if col in nfl_map:
                alt_col=nfl_map[col]
                alt_rows=prior_for(db,'NFL',alt_col,name,cut)
                if alt_rows:
                    lg,col,rows='NFL',alt_col,alt_rows
            if not rows and col in ('pts','ast','nba_fs') and not players.find(db,'NBA',name,cut):
                nhl_map={'pts':'nhl_pts','ast':'nhl_ast','nba_fs':'nhl_fs'}
                report,spec=extrasports.analyze_extra(db,'NHL',name,side,line,nhl_map[col],label,cut)
                if report.get('games',0)>0:
                    if mkt_p is not None:
                        report['market_prob']=mkt_p
                        if report.get('model'):
                            md=report['model']
                            md['edge']=round(md['prob']-mkt_p,4)
                            md['verdict']='value' if md['edge']>=0.03 else ('fade' if md['edge']<=-0.03 else 'fair')
                    if spec:
                        spec['market_prob']=mkt_p
                        specs.append(spec)
                    report['source_line']=src_line
                    _attach_meta(report,spec)
                    reports.append(report)
                    continue
            if not rows and col=='triples' and not players.find(db,'NBA',name,cut):
                report,spec=extrasports.analyze_extra(db,'MLB',name,side,line,'mlb_3b','triples',cut)
                if report.get('games',0)>0:
                    if mkt_p is not None:
                        report['market_prob']=mkt_p
                        if report.get('model'):
                            md=report['model']
                            md['edge']=round(md['prob']-mkt_p,4)
                            md['verdict']='value' if md['edge']>=0.03 else ('fade' if md['edge']<=-0.03 else 'fair')
                    if spec:
                        spec['market_prob']=mkt_p
                        specs.append(spec)
                    report['source_line']=src_line
                    _attach_meta(report,spec)
                    reports.append(report)
                    continue
        n=len(rows)
        report=dict(player=name,side=side,line=line,league=lg,stat=label,games=n,source_line=src_line)
        if mkt_p is not None:
            report['market_prob']=mkt_p
        leg_spec=None; use_club=None; use_opp=None; self_out=None
        if active_db:
            pid,resolved_name=find_player_smart(db,lg,name,cut,col=col)
            if pid:
                nm_row=player_snapshot(db,lg,pid,cut)
                canon=nm_row[0] if nm_row and nm_row[0] else resolved_name
                report['player']=canon
                report['pid']=pid
                report['col']=col
                fit_rows=model.fetch_rows(db,lg,pid,col,cut,limit=50)
                cur_club=fit_rows[0][1] if fit_rows else None
                if not cur_club:
                    cr=db.execute("SELECT club FROM box WHERE lg=? AND pid=? AND day<? ORDER BY day DESC LIMIT 1",(lg,pid,cut)).fetchone()
                    cur_club=cr[0] if cr else None
                slip_opp=slip_opps.get((lg,cur_club)) if cur_club else None
                # Score teammate absences for conservative usage boost (or flag if picked player is ruled out!)
                usage_mult=1.0; boost_outs=[]
                if lg in ('NBA','NFL') and cur_club:
                    _,scored_outs,_=_get_impact(lg,cur_club)
                    my_norm=players.norm(canon)
                    for o in scored_outs:
                        if players.norm(o['name'])==my_norm:
                            self_out=o
                            break
                    if not self_out and col in VOLUME_STATS:
                        if lg=='NBA':
                            boost_outs=[o for o in scored_outs if o.get('recent') and o.get('penalty_pts',0)>0 and players.norm(o['name'])!=my_norm]
                            rec_pen=sum(o['penalty_pts'] for o in boost_outs)
                            if rec_pen>0:
                                usage_mult=min(1.10,1.0+0.014*rec_pen)
                        else:
                            # NFL: only boost usage for non-QB skill/starter teammates (QB out hurts passing volume!)
                            boost_outs=[o for o in scored_outs if o.get('recent') and o.get('pos') in ('WR','RB','TE') and o.get('penalty_pts',0)>0 and players.norm(o['name'])!=my_norm]
                            rec_pen=sum(o['penalty_pts'] for o in boost_outs)
                            if rec_pen>0:
                                usage_mult=min(1.08,1.0+0.025*rec_pen)
                fit=model.fit_leg(db,lg,pid,col,side,line,cut,opponent=slip_opp,rows=fit_rows,usage_mult=usage_mult)
                use_club=fit['club'] or cur_club
                use_opp=slip_opp or fit['opponent']
                if fit['model_prob'] is not None:
                    factors=list(fit['factors'] or [])
                    promoted=forecast_lab.promoted(db,lg,col,cut,pid,use_opp,use_club,line,side) if usage_mult==1 else None
                    if promoted is not None:
                        fit["model_prob"]=promoted
                        factors=["Forecast from "+forecast_lab.VERSION+" pregame snapshot"]
                    if usage_mult>1.005 and boost_outs:
                        bnames=', '.join(f"{o['name']} ({o['status']})" for o in boost_outs[:3])
                        factors.append(f"Teammate out boost: +{100*(usage_mult-1.0):.1f}% expected usage with {bnames}")
                    md=dict(prob=fit['model_prob'],version=forecast_lab.VERSION if promoted is not None else "baseline",base_prob=fit['base_prob'],hidden_delta=fit['hidden_delta'],
                        ci95=fit['ci95'],factors=factors,two_stage=fit.get('two_stage'),
                        sample=fit['sample'],last10_rate=fit['last10_rate'],club_rate=fit['club_rate'],
                        club_n=fit['club_n'],club=use_club,opp=use_opp,opp_mult=fit['opp_mult'],
                        usage_mult=fit.get('usage_mult',1.0),
                        w_mean=fit['w_mean'],confidence=fit['confidence'])
                    if mkt_p is not None:
                        md['edge']=round(fit['model_prob']-mkt_p,4)
                        md['verdict']='value' if md['edge']>=0.03 else ('fade' if md['edge']<=-0.03 else 'fair')
                    report['model']=md
                    game_tag='|'.join(sorted([use_club,use_opp])) if (use_club and use_opp) else ''
                    leg_spec=dict(label=f'{canon} {side} {line} {label}',lg=lg,pid=pid,stat=col,side=side,
                        threshold=line,cut=cut,club=use_club,game=game_tag,
                        pos=(nm_row[1] if nm_row else ''),model_prob=fit['model_prob'],
                        market_prob=mkt_p,rows=fit['rows'])
                    specs.append(leg_spec)
        if n>=20:
            by_day={d:(k>line if side=='over' else k<line) for d,_,_,k in rows}
            hits=sum(by_day.values())
            if not skipped and len({leg[0] for leg in legs})==1 and len({leg[3] for leg in legs})==1:
                joint=dict(by_day) if joint is None else {d:joint[d] and by_day[d] for d in joint if d in by_day}
            p=hits/n
            z=1.96
            center=(p+z*z/(2*n))/(1+z*z/n)
            radius=z*math.sqrt(p*(1-p)/n+z*z/(4*n*n))/(1+z*z/n)
            report.update(hits=hits,historical_rate=round(p,4),wilson95=[round(center-radius,4),round(center+radius,4)],
                first=rows[-1][0],last=rows[0][0],mean_minutes=round(sum(r[1] for r in rows)/n,2),
                mean_value=round(sum(r[3] for r in rows)/n,2))
            if lg=='NBA' and col=='triples' and all(r[2] is not None for r in rows):
                report['mean_attempts']=round(sum(r[2] for r in rows)/n,2)
        _attach_meta(report,leg_spec,lg,use_club,use_opp)
        if self_out:
            report['warnings'].insert(0,f"RULED OUT/DOUBTFUL: {report['player']} is listed as {self_out['status']} — avoid playing this leg.")
        reports.append(report)
    used=[r for r in reports if r.get('historical_rate') is not None]
    team_stats=('moneyline','spread','puck line','run line','game total')
    def _lbl(r): return r['player'] if r.get('stat') in team_stats else f"{r['player']} {r['side']} {r['line']} {r['stat']}"
    low_sample=[f"{_lbl(r)} ({r['games']}g)" for r in reports if r.get('historical_rate') is None and not (r.get('model') or {}).get('prob')]
    skipped_combo=[_lbl(r) for r in reports if r.get('historical_rate') is None and not (r.get('model') or {}).get('prob')]+list(skipped)
    combo=None
    if len(reports)>1 or used or specs:
        iffy=[]
        for r in reports:
            lbl=_lbl(r)
            mp=(r.get('model') or {}).get('prob')
            hr=r.get('historical_rate')
            if mp is not None and mp<0.5:
                raw_txt=f" · raw {100*hr:.1f}%" if hr is not None else f" · {r['games']}g"
                iffy.append(dict(label=lbl,rate=mp,detail=f"Model {100*mp:.1f}%{raw_txt}"))
            elif hr is None:
                if mp is None:
                    iffy.append(dict(label=lbl,rate=None,detail=f"Low sample ({r['games']} games)"))
            elif hr<0.5:
                iffy.append(dict(label=lbl,rate=hr,detail=f"{r['hits']}/{r['games']} ({100*hr:.1f}%)"+(f" · model {100*mp:.1f}%" if mp is not None else '')))
        for s in skipped:
            iffy.append(dict(label=s,rate=None,detail='Unsupported stat'))
        iffy.sort(key=lambda x:(x['rate'] is None,x['rate'] if x['rate'] is not None else 1))
        combo=dict(side='yes',total_legs=len(reports)+len(skipped),used_legs=len(used),skipped=skipped_combo,low_sample=low_sample,unsupported=list(skipped),allowed_misses=0,overlaps=[],iffy=iffy)
        if specs:
            sim=model.simulate_combo(db,specs,side='yes',allowed_misses=0,n_sims=6000)
            if sim: combo['sim']=sim
        if used:
            combo['independent_product']=round(math.prod(r['historical_rate'] for r in used),6)
        if joint is not None and not skipped and len(reports)>1:
            combo['overlaps'].append(dict(label=f"{reports[0]['player']} ({len(reports)} legs)",legs=len(reports),
                hits=sum(joint.values()),games=len(joint),rate=round(sum(joint.values())/len(joint),4) if joint else 0))
    if skipped:
        return dict(status='needs_details',
            summary=f'{len(reports)} leg{"s" if len(reports)!=1 else ""} analyzed.',
            legs=reports,skipped=skipped,combo=combo,all_hit_rate=None)
    return dict(status='historical_only' if all('hits' in r for r in reports) else 'insufficient_data',
        summary=f'{len(reports)} leg{"s" if len(reports)!=1 else ""} analyzed.',
        legs=reports,combo=combo,all_hit_rate=round(sum(joint.values())/len(joint),4) if joint else (0 if joint is not None and len(joint)==0 else None))

def replay(db):
    scores=[]
    for day,name,k in db.execute('SELECT day,player,made FROM games WHERE mins>0 ORDER BY day'):
        rows=prior(db,name,day)
        if len(rows)<20: continue
        p=(1+sum(r[3]>=3 for r in rows))/(len(rows)+2)
        y=int(k>=3)
        scores.append(((p-y)**2,-math.log(p if y else 1-p)))
    return dict(target='3+ made threes, expanding replay capped at 50 appearances',n=len(scores),
        brier=sum(x for x,_ in scores)/len(scores) if scores else None,
        log_loss=sum(x for _,x in scores)/len(scores) if scores else None)

def clean_ocr(text):
    """Slice Kalshi 'Your picks' section when present; handle PrizePicks/DK/FD/Underdog/multi-line cards cleanly."""
    text=_slice_kalshi_picks(text)
    prop_re=re.compile(r'^(?:(?:over|under|higher|lower|more|less|o|u)\s+\d{1,3}(?:\.\d+)?|\d{1,3}\+)\s+[a-z0-9].*$',re.I)
    name_re=re.compile(r"^(?:(?:yes|no)\s*[·•:\-]\s*)?(?:[A-Z][\w.’'\-]*(?:\s+[A-Z][\w.’'\-]*){1,3}(?:\s*\([A-Z]{2,4}\))?|[A-Z]{2,}[a-z][\w.’'\-]*):?$",re.I)
    single_leg_re=re.compile(r'^(?:(?:yes|no)\s*[·•:\-]\s*)?[\w .’\'\-]+:?\s+(?:(?:over|under|higher|lower|more|less|o|u)\s+\d{1,3}(?:\.\d+)?|\d{1,3}\+)\s+[a-z0-9]',re.I)
    wrap_end=re.compile(r'(?:\d+\+|\d+\.5|\b(?:over|under|higher|lower|more|less|passing|rushing|receiving|pass|rush|rec|anytime|made|3-pt|3pt|fantasy|longest|total|field|extra|free|defensive|offensive|shots|goalie|power|time|earned|pitching|hitter|pitcher|stolen|home|base))$',re.I)
    bare_num_re=re.compile(r'^(\d{1,3}(?:\.5)?)$')
    bare_num_stat_re=re.compile(rf'^(\d{{1,3}}(?:\.5)?)\s+({STAT_RE})$',re.I)
    stat_only_re=re.compile(rf'^({STAT_RE})$',re.I)
    side_word_re=re.compile(r'^(over|under|higher|lower|more|less)$',re.I)
    lines=[]; ctx=None
    for raw in text.splitlines():
        s=_strip_trailing_junk(raw.strip().strip('.,;:'))
        if not s: continue
        if TEAM_POS_RE.fullmatch(s): continue
        if side_word_re.fullmatch(s):
            # Keep bare direction words briefly so PrizePicks card rows ("24.5" / "Pts+Rebs+Asts" / "More") can assemble
            lines.append(s)
            continue
        if NOISE_RE.fullmatch(s): continue
        if re.search(r'\b(?:to\s+win|moneyline|money\s+line|ml)\b',s,re.I) and moneyline.parse_team_leg(s):
            lines.append(_attach_matchup(s,ctx))
            continue
        if moneyline.parse_spread_leg(s) or moneyline.parse_total_leg(s):
            lines.append(_attach_matchup(s,ctx))
            continue
        if MATCHUP_RE.fullmatch(s) and not re.search(r'\d',s):
            mp=_matchup_pair(s)
            if mp: ctx=mp
            continue
        if re.search(r'\b(picks?|power play|flex play|entry|to win\s+\$?[\d.,]+|payout|place order|max payout)\b',s,re.I): continue
        s_clean=re.sub(r'^[^\w]+|(?:^[a-z]{1,2}\s+(?=(?:over|under|higher|lower|more|less|yes|no)\b))','',s,flags=re.I).strip()
        if s_clean: lines.append(s_clean)
    # Rejoin narrow iPhone-wrapped lines (e.g. "C.J. Stroud: 2+ passing" + "TDs 43%" or "Steph Curry More 4.5" + "3-PT Made")
    def _is_team_line(x):
        return bool((re.search(r'\b(?:to\s+win|moneyline|money\s+line|ml)\b',x,re.I) and moneyline.parse_team_leg(x)) or moneyline.parse_spread_leg(x) or moneyline.parse_total_leg(x))
    def _is_full_leg(x):
        return bool(LEG_RE.fullmatch(re.sub(r'\s+',' ',x)))
    def _is_next_leg(x):
        return bool(_is_full_leg(x) or single_leg_re.match(x) or prop_re.match(x))
    next_name_re=re.compile(r"^(?:(?:yes|no)\s*[·•:\-]\s*)?[A-Z][a-zA-Z.’'\-]+(?:\s+[A-Z][a-zA-Z.’'\-]+){1,3}(?:\s*\([A-Z]{2,4}\))?:?$")
    cont_re=re.compile(r'^(?:tds?|touchdowns?|yards?|yds?|made|attempted|att|score|points?|pts|rebounds?|rebs?|assists?|asts?|allowed|recorded|thrown|on\s+goal|on\s+ice|play\s+points?|play\s+goals?)(?:\s+(?:\d+(?:\.\d+)?%|[+-]\d{3,4}|@\s*\d+\.\d+|\$\d+(?:\.\d+)?))*$',re.I)
    joined=[]; i=0
    while i<len(lines):
        cur=lines[i]
        nxt=lines[i+1] if i+1<len(lines) else ''
        wants_join=bool(nxt) and not _is_team_line(cur) and not _is_team_line(nxt) and not _is_next_leg(nxt) and not side_word_re.fullmatch(cur) and not side_word_re.fullmatch(nxt) and re.match(r'^[a-zA-Z0-9+]',nxt) and not next_name_re.fullmatch(nxt) and ((wrap_end.search(cur) and not _is_full_leg(cur)) or (cont_re.fullmatch(nxt) and bool(re.search(r'(?:\d+\+|\d+\.5)',cur))))
        if wants_join:
            joined.append(cur+' '+nxt)
            i+=2
        else:
            joined.append(cur)
            i+=1
    out=[]; pending=None; p_num=None; p_stat=None
    for s in joined:
        if re.search(r'\b(?:to\s+win|moneyline|money\s+line|ml)\b',s,re.I) and moneyline.parse_team_leg(s):
            pending=p_num=p_stat=None
            out.append(s)
            continue
        if moneyline.parse_spread_leg(s) or moneyline.parse_total_leg(s):
            pending=p_num=p_stat=None
            out.append(s)
            continue
        if LEG_RE.fullmatch(re.sub(r'\s+',' ',s)) or single_leg_re.match(s):
            pending=p_num=p_stat=None
            out.append(s)
            continue
        if pending and prop_re.match(s):
            out.append(pending.rstrip(':')+' '+s)
            pending=p_num=p_stat=None
            continue
        # PrizePicks multi-line card assembly: Name -> [num] -> [stat] -> More/Less
        m_ns=bare_num_stat_re.fullmatch(s)
        if pending and m_ns:
            p_num,p_stat=m_ns.group(1),m_ns.group(2)
            continue
        m_num=bare_num_re.fullmatch(s)
        if pending and m_num and p_num is None:
            p_num=m_num.group(1)
            continue
        if pending and p_num is not None and p_stat is None and stat_only_re.fullmatch(s):
            p_stat=s
            continue
        if pending and p_num is not None and p_stat is not None and side_word_re.fullmatch(s):
            out.append(f"{pending.rstrip(':')} {s} {p_num} {p_stat}")
            pending=p_num=p_stat=None
            continue
        if side_word_re.fullmatch(s):
            pending=p_num=p_stat=None
            continue
        if pending:
            pending=p_num=p_stat=None
        if prop_re.match(s):
            out.append(s)
        elif name_re.match(s):
            pending=s
    seen_ocr=set(); dedup_out=[]
    for line_o in out:
        k_o=re.sub(r'\s+',' ',line_o.strip()).casefold()
        if k_o in seen_ocr: continue
        seen_ocr.add(k_o)
        dedup_out.append(line_o)
    return '\n'.join(dedup_out) if dedup_out else text.strip()

def ocr(data):
    import tempfile
    is_png=data.startswith(b'\x89PNG\r\n\x1a\n')
    is_jpg=data.startswith(b'\xff\xd8\xff')
    is_webp=len(data)>12 and data[:4]==b'RIFF' and data[8:12]==b'WEBP'
    is_heic=len(data)>12 and data[4:8]==b'ftyp' and data[8:12] in (b'heic',b'heix',b'hevc',b'hevx',b'mif1',b'msf1',b'heis',b'hevm',b'avif')
    if is_heic:
        with tempfile.TemporaryDirectory() as td:
            src=pathlib.Path(td)/'in.heic'
            dst=pathlib.Path(td)/'out.png'
            src.write_bytes(data)
            try:
                proc=subprocess.run(['heif-convert',str(src),str(dst)],capture_output=True,timeout=30)
            except FileNotFoundError:
                raise ValueError('HEIC converter missing on server. Save as PNG/JPEG or install libheif-examples.')
            pngs=sorted(pathlib.Path(td).glob('out*.png'))
            if proc.returncode!=0 or not pngs:
                detail=(proc.stderr or proc.stdout).decode(errors='ignore').strip()[:160]
                print('HEIC ERR:',detail,flush=True)
                raise ValueError('Could not decode HEIC image'+(f': {detail}' if detail else '.'))
            data=pngs[0].read_bytes()
    elif not (is_png or is_jpg or is_webp):
        raise ValueError('Unsupported image format. Use PNG, JPEG, WEBP, or iPhone HEIC/HEIF.')
    env={**os.environ,'OMP_THREAD_LIMIT':'1'}
    try:
        proc=subprocess.run(['tesseract','stdin','stdout','--psm','3','--oem','1'],input=data,capture_output=True,timeout=45,env=env)
    except subprocess.TimeoutExpired:
        raise ValueError('Screenshot took too long to read. Crop closer to the picks and try again.')
    if proc.returncode!=0:
        detail=(proc.stderr or b'').decode(errors='ignore').strip()[:160]
        print('TESS ERR:',detail,flush=True)
        raise ValueError('Could not read that image'+(f': {detail}' if detail else '.'))
    return clean_ocr(proc.stdout.decode(errors='ignore'))

_latencies=collections.deque(maxlen=500)
_perf_lock=threading.Lock()


def performance():
    with _perf_lock:
        observations=list(_latencies)
    times=sorted(ms for ms,_ in observations)
    return dict(requests=len(times),errors=sum(code>=500 for _,code in observations),
                p95_ms=round(times[math.ceil(.95*len(times))-1]) if times else None)


class Handler(BaseHTTPRequestHandler):
    def send_response(self,code,message=None):
        self.response_status=code
        super().send_response(code,message)

    def send(self,data,typ='application/json',code=200):
        self.send_response(code)
        self.send_header('Content-Type',typ+'; charset=utf-8')
        self.send_header('Cache-Control','no-store')
        self.send_header('X-Frame-Options','DENY')
        self.end_headers()
        self.wfile.write(data if isinstance(data,bytes) else json.dumps(data).encode())
    def valid(self):
        host=self.headers.get('Host','')
        origin=self.headers.get('Origin')
        allowed_hosts={HOST,f'127.0.0.1:{PORT}',f'localhost:{PORT}'}
        if PUBLIC_HOST: allowed_hosts.add(PUBLIC_HOST)
        if host not in allowed_hosts: return False
        if origin is None: return True
        allowed_origins={f'http://{host}',f'https://{host}'}
        if PUBLIC_ORIGIN: allowed_origins.add(PUBLIC_ORIGIN)
        return origin in allowed_origins
    def do_GET(self):
        if self.path=='/monitor' and self.valid():
            from contextlib import closing
            with closing(connect(ROOT/'history.sqlite')) as db:
                return self.send(dict(forecast_lab.report(db),performance=performance()))
        if self.path=='/health': return self.send(b'ok','text/plain')
        if self.valid() and self.path=='/database':
            return self.send(COVERAGE)
        if self.valid() and self.path in ('/screen.json','/style.css','/ui.js'):
            return self.send((ROOT/self.path[1:]).read_bytes(),{'/style.css':'text/css','/ui.js':'text/javascript','/screen.json':'application/json'}[self.path])
        if self.valid() and self.path in ('/coverage','/games','/scoreboard'):
            from contextlib import closing
            with closing(connect(ROOT/'history.sqlite')) as db:
                if self.path=='/coverage': return self.send(history.coverage(db))
                if self.path=='/scoreboard':
                    summary=scoreboard.summary(db)
                    if PUBLIC_HOST: summary.pop('recent',None)
                    return self.send(summary)
                return self.send([dict(zip(history.FIELDS,r)) for r in db.execute('SELECT * FROM results ORDER BY day DESC')])
        if self.valid() and self.path=='/': return self.send((ROOT/'index.html').read_bytes(),'text/html')
        if self.valid() and self.path=='/manual':
            self.send_response(302)
            self.send_header('Location','/')
            self.end_headers()
            return
        if self.valid() and self.path=='/favicon.ico': return self.send(b'',code=204)
        self.send_error(404)
    def do_POST(self):
        started=time.monotonic()
        self.response_status=500
        try:
            return self.handle_post()
        finally:
            with _perf_lock:
                _latencies.append(((time.monotonic()-started)*1000,self.response_status))

    def handle_post(self):
        if not self.valid() or self.headers.get('X-Local')!='1': return self.send_error(403)
        try:
            size=int(self.headers.get('Content-Length','0'))
            if not 0<size<=20000000: raise ValueError('File too large (max 20 MB).')
            body=self.rfile.read(size)
            if self.path=='/ocr': return self.send(dict(text=ocr(body)))
            if self.path in ('/context','/log','/forecast','/example'):
                from contextlib import closing
                q=json.loads(body)
                if not isinstance(q,dict):raise ValueError()
                with closing(connect(ROOT/'history.sqlite')) as db:
                    if self.path=='/example':
                        key='KXNBAGAME-26DEC18CHISAS-SAS'
                        return self.send(dict(summary='Offline example using recorded data. No live quote or model forecast.',
                            items=[dict(ticker=key,label='San Antonio vs Chicago',status='Example',
                            record=history.report(db,key),context=features.analyze(db,key))]))
                    if self.path=='/log':
                        cut=min(date(str(q.get('cutoff'))),dt.datetime.now(dt.timezone.utc).date())
                        return self.send(players.game_log(db,str(q.get('league')),str(q.get('pid')),str(cut)))
                    ticker=str(q.get('ticker',''))
                    if not history.matchup(ticker):return self.send(dict(summary='Unrecognized matchup.'),code=400)
                    if self.path=='/forecast':
                        try:report=features.forecast(db,ticker)
                        except (OSError,ValueError,KeyError,IndexError,TypeError): report=None
                        return self.send(report or dict(summary='Forecast unavailable. Only outdoor NFL games in the next 7 days are eligible.'))
                    return self.send(features.analyze(db,ticker))
            if self.path in ('/analyze','/import','/ladder','/grade'):
                from links import resolve
                from contextlib import closing
                q=json.loads(body)
                if not isinstance(q,dict): raise ValueError()
                with closing(connect(':memory:' if demo and self.path=='/analyze' else ROOT/'history.sqlite')) as db:
                    if self.path=='/grade':
                        return self.send(dict(items=scoreboard.grade_items(db,q.get('items') or [])))
                    if self.path=='/ladder':
                        lg=str(q.get('league','')); pid=str(q.get('pid','')); col=str(q.get('col',''))
                        side=str(q.get('side','over')); base_line=float(q.get('line',0))
                        cut=str(q.get('day') or (dt.datetime.now(dt.timezone.utc)-dt.timedelta(hours=6)).date().isoformat())
                        step=20.0 if col in ('passyd','passrush') else (10.0 if col in ('rushyd','recyd','rushrec','offsnaps','defsnaps') else (5.0 if col in ('pts','pra','pr','pa','ra','longrush','longrec','load') else (2.0 if col in ('reb','ast','tpa','fga','att','rush','comp','catches','targets','tackles') else 1.0)))
                        lines_out=[]
                        rows=model.fetch_rows(db,lg,pid,col,cut,limit=50)
                        for k in (-2,-1,0,1,2):
                            ln=base_line+k*step
                            if ln<0.5: continue
                            fit=model.fit_leg(db,lg,pid,col,side,ln,cut,rows=rows)
                            promoted=forecast_lab.promoted(db,lg,col,cut,pid,fit.get("opponent"),fit["club"],ln,side)
                            if promoted is not None:
                                fit["model_prob"]=promoted
                            lines_out.append(dict(line=ln,prob=fit['model_prob'],raw_rate=fit['raw_rate'],games=fit['games'],current=(k==0)))
                        return self.send(dict(lines=lines_out))
                    if self.path=='/import':
                        return self.send(resolve(q,db,analyze))
                    if demo: ingest(db,ROOT/'fixture.csv')
                    res=analyze(db,q)
                    if not demo and not PUBLIC_HOST and res.get('legs'):
                        try:
                            d=date(str(q.get('day'))).isoformat() if q.get('day') else (dt.datetime.now(dt.timezone.utc)-dt.timedelta(hours=6)).date().isoformat()
                            scoreboard.record(db,res['legs'],d)
                        except Exception: pass
                    return self.send(res)
            self.send_error(404)
        except ValueError as err:
            self.send(dict(summary=str(err) or 'Check input. Supported images: PNG, JPEG, WEBP, HEIC/HEIF up to 20 MB.'),code=400)
        except (OSError,subprocess.SubprocessError):
            self.send(dict(summary='OCR failed while reading that image. Try PNG, JPEG, WEBP, or HEIC/HEIF up to 20 MB.'),code=400)

if __name__=='__main__':
    players.bootstrap()
    with sqlite3.connect(ROOT/'history.sqlite') as seed:
        history.initialize(seed)
        if '--refresh' in sys.argv:
            history.refresh(seed)
            players.refresh(seed)
            for lg in ('NBA','NFL'):
                try:players.update_availability(seed,lg)
                except Exception as e:print(lg,'availability refresh incomplete',e)
            try:
                g=scoreboard.grade(seed)
                print('Scoreboard graded:',g,'predictions',flush=True)
            except Exception as e:print('Scoreboard grade skipped:',e)
            sys.exit()
        COVERAGE=dict(games=history.coverage(seed),boxes=players.audit(seed),
            injuries=seed.execute('SELECT lg,min(day),max(day) FROM availability GROUP BY lg').fetchall())
    seed.close()
    demo='--demo' in sys.argv
    DB=connect(':memory:' if demo else ROOT/'history.sqlite')
    if demo: ingest(DB,ROOT/'fixture.csv')
    if '--import' in sys.argv:
        if demo: sys.exit('Import separately from demo.')
        print(ingest(DB,sys.argv[sys.argv.index('--import')+1]),'rows loaded')
    elif '--replay' in sys.argv: print(replay(DB))
    else:
        DB.close()
        BIND_HOST=os.environ.get('BIND_HOST','127.0.0.1')
        PORT=int(os.environ.get('PORT','8768'))
        PUBLIC_ORIGIN=(os.environ.get('PUBLIC_ORIGIN') or os.environ.get('RENDER_EXTERNAL_URL','')).rstrip('/')
        PUBLIC_HOST=urlparse(PUBLIC_ORIGIN).netloc if PUBLIC_ORIGIN else ''
        HOST=f'{BIND_HOST}:{PORT}'; ORIGIN=PUBLIC_ORIGIN or f'http://{HOST}'
        print(ORIGIN,'Synthetic demo' if demo else 'Local database',flush=True)
        ThreadingHTTPServer((BIND_HOST,PORT),Handler).serve_forever()

param([string]$start='2026-01-01',[string]$end='2026-12-26',[string]$python='python')
$ErrorActionPreference="Stop"
Set-Location $PSScriptRoot
Invoke-WebRequest 'https://github.com/sportsdataverse/sportsdataverse-data/releases/download/nba_stats_injury_report/injury_report_2027.csv' -OutFile context-injury.csv
$days=& $python -c "import sqlite3,sys;d=sqlite3.connect('history.sqlite');print(*[r[0] for r in d.execute('select distinct day from schedule where lg=? and day between ? and ? order by day desc',('NBA',sys.argv[1],sys.argv[2]))],sep=chr(10))" $start $end
$days | ForEach-Object -Parallel {
    $day=$_
    try {
        $res=Invoke-RestMethod "https://official.nba.com/wp-json/api/v1/get-game-officials?date=$day" -TimeoutSec 12
        foreach($g in $res.nba.Table.rows){
            if($g.game_code -like ($day.Replace('-','')+'/*') -and $g.official3_code){
                @($day,$g.home_team_abbr,$g.away_team_abbr,($g.official1_code,$g.official2_code,$g.official3_code -join ','),[datetime]::UtcNow.ToString('o')) -join '|'
            }
        }
    } catch {Write-Warning $day}
    Start-Sleep -Milliseconds 300
} -ThrottleLimit 3 | Add-Content context-crews.txt

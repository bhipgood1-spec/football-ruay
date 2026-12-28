"""โหลดข้อมูลย้อนหลังของ Football Desk: ผล+ค่าน้ำจาก football-data.co.uk และ xG จาก Understat
เก็บนอก repo ที่ %USERPROFILE%\\powerboost-football-data (มีไฟล์แล้วไม่โหลดซ้ำ)"""
import sys
import time
import urllib.request
from pathlib import Path

import pandas as pd

DATA = Path.home() / "powerboost-football-data"
LEAGUES = {"E0": "ENG-Premier League", "SP1": "ESP-La Liga", "I1": "ITA-Serie A", "D1": "GER-Bundesliga", "F1": "FRA-Ligue 1"}
SEASONS = ["2324", "2425", "2526"]   # ปีแรกใช้อุ่นโมเดล สองปีหลังใช้ทดสอบ


def results():
    DATA.mkdir(exist_ok=True)
    for code in LEAGUES:
        for season in SEASONS:
            path = DATA / ("%s_%s.csv" % (code, season))
            if path.exists():
                continue
            url = "https://www.football-data.co.uk/mmz4281/%s/%s.csv" % (season, code)
            for attempt in range(4):  # เซิร์ฟเวอร์นี้หลุดเป็นบางครั้ง รอแล้วลองใหม่
                try:
                    with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"}), timeout=60) as r:
                        body = r.read()
                    break
                except OSError:
                    if attempt == 3:
                        raise
                    time.sleep(10 * (attempt + 1))
            time.sleep(2)
            assert body.lstrip(b"\xef\xbb\xbf").startswith(b"Div,"), "ไฟล์ไม่ใช่ CSV ที่คาด: " + url
            path.write_bytes(body)
            print("โหลด", path.name, len(body) // 1024, "KB")


def xg():
    path = DATA / "understat_xg.csv"
    if path.exists():
        return
    import soccerdata

    try:
        reader = soccerdata.Understat(leagues=list(LEAGUES.values()), seasons=SEASONS)
        table = reader.read_schedule().reset_index()
    except Exception as e:  # noqa: BLE001  แหล่ง xG ปิดหรือเปลี่ยนรูปแบบ: ทำต่อโดยไม่มี xG และบอกในรายงาน
        print("ดึง xG จาก Understat ไม่ได้ (%s) ใช้ยิงเข้ากรอบแทน" % type(e).__name__)
        return
    table[["league", "season", "date", "home_team", "away_team", "home_goals", "away_goals", "home_xg", "away_xg"]].to_csv(path, index=False)
    print("โหลด xG", len(table), "คู่")


def load():
    """รวมสองแหล่ง จับคู่ด้วยวัน+สกอร์ แล้วเรียนชื่อทีมจากเสียงข้างมาก (สองเว็บสะกดชื่อไม่เหมือนกัน)"""
    frames = []
    for code in LEAGUES:
        for season in SEASONS:
            f = pd.read_csv(DATA / ("%s_%s.csv" % (code, season)), encoding="utf-8-sig", encoding_errors="replace")
            f = f.dropna(subset=["HomeTeam", "AwayTeam", "FTHG", "FTAG"])
            f = f.copy().assign(season=season, league=code)
            frames.append(f)
    m = pd.concat(frames, ignore_index=True)
    m = m.copy()
    m["date"] = pd.to_datetime(m["Date"], dayfirst=True, format="mixed")
    m = m.sort_values(["date", "league", "HomeTeam"]).reset_index(drop=True)
    if not (DATA / "understat_xg.csv").exists():
        m["hxg"], m["axg"] = float("nan"), float("nan")
        return m
    x = pd.read_csv(DATA / "understat_xg.csv")
    x["league"] = x["league"].map({v: k for k, v in LEAGUES.items()})
    x["date"] = pd.to_datetime(x["date"]).dt.normalize()
    x = x.dropna(subset=["home_xg", "away_xg"])
    votes = m.merge(x, left_on=["league", "date", "FTHG", "FTAG"], right_on=["league", "date", "home_goals", "away_goals"])
    names = {}
    for ours, theirs in (("HomeTeam", "home_team"), ("AwayTeam", "away_team")):
        for (league, a, b), n in votes.groupby(["league", ours, theirs]).size().items():
            names.setdefault((league, a), {}).setdefault(b, 0)
            names[(league, a)][b] += n
    alias = {k: max(v, key=v.get) for k, v in names.items()}
    index = {}
    for r in x.itertuples():
        index.setdefault((r.league, r.home_team, r.away_team), []).append((r.date, r.home_xg, r.away_xg))
    home_xg, away_xg = [], []
    for r in m.itertuples():
        found = [c for c in index.get((r.league, alias.get((r.league, r.HomeTeam)), alias.get((r.league, r.AwayTeam))), [])
                 if abs((c[0] - r.date).days) <= 2]
        home_xg.append(found[0][1] if found else float("nan"))
        away_xg.append(found[0][2] if found else float("nan"))
    m["hxg"], m["axg"] = home_xg, away_xg
    return m


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="replace")
    results()
    xg()
    m = load()
    print("คู่ทั้งหมด %d · มี xG %.1f%%" % (len(m), 100 * m["hxg"].notna().mean()))
    print("คอลัมน์ราคา:", [c for c in ("AHh", "AvgAHH", "AvgAHA", "AHCh", "AvgCAHH", "AvgCAHA", "AvgH", "AvgD", "AvgA", "Avg>2.5") if c in m])

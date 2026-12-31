"""แอปสูง/ต่ำ 2.5: ดึงตารางแข่ง ราคา และผลเองจาก football-data.co.uk (ฟรี ไม่ใช้ key) แล้วสร้างหน้า work/football/ou/index.html
ใช้ venv: %USERPROFILE%\\powerboost-football-venv
  ou.py             ดึงข้อมูล คำนวณคู่ที่ยังไม่เตะ เปิดหน้าแอป
  ou.py --serve     เปิดให้มือถือดูผ่าน Wi-Fi บ้านหรือ Tailscale และดึงข้อมูลใหม่ทุก 30 นาที
  ou.py --backtest  ทดสอบย้อนหลังใหม่ (ใช้เวลาหลายนาที)
  ou.py --check     ตรวจตัวเอง ไม่ต่อเน็ต
กติกาที่ตั้งก่อนเห็นผล: 23/24 อุ่นโมเดล · 24/25 หาน้ำหนักผสมโมเดล+ราคาตลาด · 25/26 และ 26/27 ใช้สอบเท่านั้น
ผลสอบ 28 ธ.ค. 2569: โมเดลแพ้ตลาด และผสมแล้วไม่ดีขึ้น แอปจึงใช้ราคาตลาดตัดค่าน้ำเป็นโอกาสหลัก (เปลี่ยนหลังเห็นผลสอบ) โมเดลเป็นความเห็นที่สอง
ไม่วางเดิมพัน ไม่ล็อกอินเว็บใด"""
import datetime as dt
import json
import math
import os
import socket
import sys
import threading
import time
import urllib.request
import webbrowser
from functools import lru_cache
from concurrent.futures import ProcessPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd
from scipy.optimize import brentq, minimize
from scipy.special import gammaln

sys.path.insert(0, str(Path(__file__).parent))
sys.path.append(str(Path(__file__).resolve().parents[1]))
import asian  # noqa: E402
import model  # noqa: E402
from fetch import DATA  # noqa: E402
from ledger import load as load_json, save as save_json  # noqa: E402

PORT = 8768
OUT = Path(__file__).resolve().parents[2] / "work" / "football" / "ou"
URL = "https://football-data.co.uk/"
UK, TH = ZoneInfo("Europe/London"), ZoneInfo("Asia/Bangkok")
SEASONS = ["2324", "2425", "2526", "2627"]  # shortcut: เพิ่มฤดูกาลใหม่ที่นี่ทุกเดือนสิงหาคม
LEAGUES = {"E0": "อังกฤษ พรีเมียร์ลีก", "E1": "อังกฤษ แชมเปียนชิพ", "E2": "อังกฤษ ลีกวัน", "E3": "อังกฤษ ลีกทู", "EC": "อังกฤษ เนชั่นแนลลีก",
           "SC0": "สกอตแลนด์ พรีเมียร์", "SC1": "สกอตแลนด์ แชมเปียนชิพ", "SC2": "สกอตแลนด์ ลีกวัน", "SC3": "สกอตแลนด์ ลีกทู",
           "D1": "เยอรมนี บุนเดสลีกา", "D2": "เยอรมนี บุนเดสลีกา 2", "I1": "อิตาลี เซเรียอา", "I2": "อิตาลี เซเรียบี",
           "SP1": "สเปน ลาลีกา", "SP2": "สเปน ลาลีกา 2", "F1": "ฝรั่งเศส ลีกเอิง", "F2": "ฝรั่งเศส ลีกเดอซ์",
           "N1": "เนเธอร์แลนด์ เอเรดิวิซี", "B1": "เบลเยียม โปรลีก", "P1": "โปรตุเกส ปรีไมราลีกา", "T1": "ตุรกี ซูเปอร์ลีก", "G1": "กรีซ ซูเปอร์ลีก"}
COLUMNS = ["Date", "HomeTeam", "AwayTeam", "FTHG", "FTAG", "HST", "AST", "Avg>2.5", "Avg<2.5"]
BUCKETS = [0.50, 0.55, 0.60, 0.65, 0.70, 1.01]  # ความมั่นใจของฝั่งที่เลือก
# shortcut: รหัสทีมของ ESPN จับคู่จากสกอร์ฤดูกาล 26/27 ทีมเลื่อนชั้นต้องเพิ่มทุกเดือนสิงหาคม · ESPN ไม่มีสกอร์ SC2 และ SC3 สองลีกนี้รอผลจาก football-data
ESPN = json.loads((Path(__file__).parent / "ou_espn.json").read_text(encoding="utf-8"))
LINES = [k / 4 for k in range(6, 19)]  # 1.5 ถึง 4.5
TWO_LINES = {"E2", "E3"}  # เว็บที่เจ้าของใช้มีแค่ 2 เส้นในลีกนี้ ลีกใหญ่มี 3 (ดูจากเว็บ 31 ธ.ค. 2569) · ou.html มีรายการเดียวกัน
RULE = 2  # เพิ่มเลขเมื่อเปลี่ยนวิธีเลือกเส้น แอปจะสอบย้อนหลังใหม่เอง
K = np.arange(16)  # ประตูรวมที่คิด
SHAPE = [0, 1, 2, 4, 5, 6]  # จำนวนประตูที่ระบบเรียนรู้ปรับโอกาสได้ เทียบกับ 3


def download(name, path, max_age):
    """โหลดเมื่อไฟล์เก่ากว่า max_age วินาที · คืนข้อความเตือนเมื่อโหลดไม่ได้แต่ยังมีไฟล์เดิม"""
    if path.exists() and time.time() - path.stat().st_mtime < max_age:
        return None
    for attempt in range(3):
        try:
            with urllib.request.urlopen(urllib.request.Request(URL + name, headers={"User-Agent": "Mozilla/5.0"}), timeout=40) as r:
                body = r.read()
            if not body.lstrip(b"\xef\xbb\xbf").startswith(b"Div,"):
                raise OSError("ไฟล์ไม่ใช่ CSV ที่คาด")
            tmp = path.with_suffix(".tmp")
            tmp.write_bytes(body)
            os.replace(tmp, path)
            time.sleep(0.4)
            return None
        except OSError as e:
            error = e
            time.sleep(3 * (attempt + 1))
    if not path.exists():
        raise SystemExit("โหลด %s ไม่ได้และไม่มีไฟล์เดิม: %s" % (name, error))
    return "โหลด %s ใหม่ไม่ได้ ใช้ไฟล์วันที่ %s" % (name, dt.datetime.fromtimestamp(path.stat().st_mtime).strftime("%d/%m %H:%M"))


def read(path):
    return pd.read_csv(path, encoding="utf-8-sig", encoding_errors="replace")


def refresh():
    DATA.mkdir(exist_ok=True)
    warnings = [download("fixtures.csv", DATA / "fixtures.csv", 3600)]
    for i, code in enumerate(LEAGUES, 1):
        print("\rข้อมูลลีก %d/%d " % (i, len(LEAGUES)), end="", flush=True)
        for season in SEASONS:
            warnings.append(download("mmz4281/%s/%s.csv" % (season, code), DATA / ("%s_%s.csv" % (code, season)),
                                     6 * 3600 if season == SEASONS[-1] else math.inf))
    print()
    return [w for w in warnings if w]


def history():
    frames = []
    for code in LEAGUES:
        for season in SEASONS:
            f = read(DATA / ("%s_%s.csv" % (code, season))).reindex(columns=COLUMNS)
            frames.append(f.dropna(subset=["HomeTeam", "AwayTeam", "FTHG", "FTAG"]).assign(season=season, league=code))
    m = pd.concat(frames, ignore_index=True)
    m["date"] = pd.to_datetime(m["Date"], dayfirst=True, format="mixed")
    return model.prepare(m.sort_values(["date", "league", "HomeTeam"]).reset_index(drop=True))


def logit(p):
    p = np.clip(p, 1e-6, 1 - 1e-6)
    return np.log(p / (1 - p))


def over25(fitted, home, away, elo_h, elo_a):
    lh, la = model.rates(fitted, home, away, elo_h, elo_a)
    return asian.total_outcomes(model.grid(lh, la, fitted["rho"]), 2.5)[1.0], lh, la


def blend(weights, p_model, p_market):
    return 1 / (1 + np.exp(-(weights[0] + weights[1] * logit(p_model) + weights[2] * logit(p_market))))


def usable(over, under):
    return over == over and under == under and over > 1 and under > 1


# ---------- ทดสอบย้อนหลัง ----------
def walk(games):
    """หนึ่งลีก เดินหน้าทีละสัปดาห์ โมเดลเห็นเฉพาะแมตช์ก่อนวันเริ่มสัปดาห์"""
    test = games[games.season != SEASONS[0]]
    week = test.date - pd.to_timedelta((test.date.dt.day_of_week - 4) % 7, unit="D")
    rows = []
    for start, block in test.groupby(week):
        fitted = model.fit(games, start)
        for r in block.to_dict("records"):
            o, u = r["Avg>2.5"], r["Avg<2.5"]
            if usable(o, u):
                rows.append({"date": r["date"], "season": r["season"], "league": r["league"], "home": r["HomeTeam"], "away": r["AwayTeam"],
                             "goals": int(r["FTHG"] + r["FTAG"]), "score": "%d-%d" % (r["FTHG"], r["FTAG"]), "o": o, "u": u,
                             "model": over25(fitted, r["HomeTeam"], r["AwayTeam"], r["elo_h"], r["elo_a"])[0], "market": asian.fair(o, u)[0]})
    return rows


def loss(p, y):
    return -np.mean(y * np.log(p) + (1 - y) * np.log(1 - p))


def graded(t, p):
    """ฝั่งที่ p มองว่าโอกาสมากกว่า: ความมั่นใจ ถูกไหม กำไรต่อ 1 หน่วยที่ราคาเฉลี่ย"""
    over = p >= 0.5
    hit = over == (t.goals > 2)
    return pd.DataFrame({"conf": np.where(over, p, 1 - p), "hit": hit, "profit": np.where(hit, np.where(over, t.o, t.u) - 1, -1.0)}, index=t.index)


def summary(g):
    n = len(g)
    if not n:
        return {"n": 0}
    return {"n": n, "said": float(g.conf.mean()), "hit": float(g.hit.mean()), "roi": float(g.profit.mean()),
            "roi_err": float(2 * g.profit.std() / math.sqrt(n)) if n > 1 else None}


def fit_bias(x, mu, goals, ridge):
    """หาว่าผลจริงเบี่ยงจากราคาตลาดอย่างไร: b = ลีกที่ประตูมาก/น้อยกว่าราคา, w = จำนวนประตูที่ออกบ่อย/น้อยกว่าปัวซอง ข้อมูลน้อย = ปรับน้อย"""
    n, seen = x.shape[1], np.bincount(goals, minlength=len(K))[SHAPE]

    def f(v):
        w = np.zeros(len(K))
        w[SHAPE] = v[n:]
        p = pmf(mu * np.exp(x @ v[:n]), w)
        return (-np.log(p[np.arange(len(goals)), goals]).sum() + (ridge * v * v).sum(),
                np.r_[x.T @ (p @ K - goals), p.sum(0)[SHAPE] - seen] + 2 * ridge * v)
    v = minimize(f, np.zeros(n + len(SHAPE)), jac=True, method="L-BFGS-B").x
    w = np.zeros(len(K))
    w[SHAPE] = v[n:]
    return v[:n], w


def self_learn(m):
    """เรียนจากผลจริงทุกคู่ แล้วสอบแบบเดินหน้าทีละเดือน (เห็นเฉพาะเดือนก่อนหน้า) ใช้ค่าที่เรียนเฉพาะเมื่อชนะราคาตลาดเกิน 2 เท่าของค่าคลาดเคลื่อน"""
    m = m[[usable(o, u) for o, u in zip(m["Avg>2.5"], m["Avg<2.5"])]]
    ps = np.linspace(0.02, 0.98, 2000)
    mu = np.interp(asian.fair(m["Avg>2.5"].to_numpy(float), m["Avg<2.5"].to_numpy(float))[0], ps, [total_mean(p) for p in ps])
    goals = (m.FTHG + m.FTAG).clip(upper=K[-1]).to_numpy(int)
    x = np.column_stack([np.ones(len(m))] + [(m.league == c).to_numpy(float) for c in LEAGUES])
    ridge = np.r_[0.0, [150.0] * len(LEAGUES), [20.0] * len(SHAPE)]
    exam, month = (m.season > SEASONS[1]).to_numpy(), m.date.dt.to_period("M")
    market, learned = pmf(mu), np.zeros((len(m), len(K)))
    for q in month[exam].unique():
        now, before = (month == q).to_numpy(), (month < q).to_numpy()
        b, w = fit_bias(x[before], mu[before], goals[before], ridge)
        learned[now] = pmf(mu[now] * np.exp(x[now] @ b), w)
    at = np.arange(len(m))[exam], goals[exam]
    gain = np.log(learned[at]) - np.log(market[at])
    err = 2 * gain.std() / math.sqrt(len(gain))
    on = bool(gain.mean() > err)
    picks = []
    for p, g, code in zip((learned if on else market)[exam], goals[exam], m.league[exam]):
        pick = safest(offered(code, table_of(p)))
        over = pick["over"] >= 0.5
        picks.append((max(pick["over"], 1 - pick["over"]), asian.settle(int(g), -pick["line"]) * (1 if over else -1)))
    said, r = np.array(picks).T
    b, w = fit_bias(x, mu, goals, ridge)
    return {"rule": RULE, "on": on, "gain": float(gain.mean()), "err": float(err), "trained": len(m), "n": int(exam.sum()), "said": float(said.mean()),
            "hit": float(np.maximum(r, 0).sum() / np.abs(r).sum()), "b": {c: float(b[0] + v) if on else 0.0 for c, v in zip(LEAGUES, b[1:])}, "w": [float(v) if on else 0.0 for v in w]}


def stale(test, now):
    """สอบและเรียนใหม่เองทุก 7 วัน"""
    return test.get("learn", {}).get("rule") != RULE or now - dt.datetime.strptime(test["made"], "%d/%m/%Y %H:%M").replace(tzinfo=TH) > dt.timedelta(days=7)


def backtest():
    m, _ = history()
    with ProcessPoolExecutor() as pool:
        rows = [r for part in pool.map(walk, [g for _, g in m.groupby("league")]) for r in part]
    t = pd.DataFrame(rows).sort_values("date").reset_index(drop=True)
    y = (t.goals > 2).to_numpy(float)
    learn, exam = (t.season == SEASONS[1]).to_numpy(), (t.season > SEASONS[1]).to_numpy()
    weights = minimize(lambda w: loss(blend(w, t.model[learn], t.market[learn]), y[learn]), [0.0, 0.3, 0.7]).x
    t["blend"], t["p"] = blend(weights, t.model, t.market), t.market
    e, ye = t[exam], y[exam]
    g = graded(e, e.p)
    point = lambda p: -(ye * np.log(p) + (1 - ye) * np.log(1 - p))
    gap = (point(e.market) - point(e.blend)).to_numpy()  # บวก = ผสมดีกว่าตลาด
    over = e.model * e.o >= (1 - e.model) * e.u  # ฝั่งที่โมเดลเห็นว่าคุ้มกว่า
    against = graded(e, over.astype(float))[np.maximum(e.model * e.o, (1 - e.model) * e.u) >= 1.05]
    result = {
        "made": dt.datetime.now(TH).strftime("%d/%m/%Y %H:%M"), "weights": [float(w) for w in weights],
        "from": e.date.min().strftime("%d/%m/%Y"), "to": e.date.max().strftime("%d/%m/%Y"), "base_over": float(ye.mean()),
        "loss": {k: float(loss(e[c], ye)) for k, c in (("market", "market"), ("blend", "blend"), ("model", "model"))},
        "accuracy": {k: float(graded(e, e[c]).hit.mean()) for k, c in (("market", "market"), ("blend", "blend"), ("model", "model"))},
        "gap": [float(gap.mean()), float(2 * gap.std() / math.sqrt(len(gap)))],
        "learn": self_learn(m), "all": summary(g), "against": summary(against),
        "seasons": {s: summary(g[e.season == s]) for s in SEASONS[2:]},
        "buckets": [dict(summary(g[(g.conf >= lo) & (g.conf < hi)]), lo=lo, hi=min(hi, 1)) for lo, hi in zip(BUCKETS, BUCKETS[1:])],
        "leagues": {c: summary(g[e.league == c]) for c in LEAGUES},
        "lines": {str(x): [float(np.mean([line_table(total_mean(p), [x])[0]["over"] for p in e.p])), float((e.goals > x).mean())] for x in (1.5, 3.5)},
        "recent": [{"date": r.date.strftime("%d/%m"), "league": r.league, "home": r.home, "away": r.away, "p": round(r.p, 4), "score": r.score,
                    "hit": bool(g.hit[r.Index])} for r in e.tail(60).iloc[::-1].itertuples()]}
    save_json(str(OUT / "backtest.json"), result)
    return result


# ---------- เส้นอื่น ----------
def total_mean(p_over):
    """ประตูรวมเฉลี่ยแบบปัวซองที่ให้โอกาสสูง 2.5 เท่ากับ p_over"""
    return brentq(lambda mu: 1 - math.exp(-mu) * (1 + mu + mu * mu / 2) - p_over, 0.05, 12)


def mean_at(line, p_over):
    """เหมือน total_mean แต่เริ่มจากเส้นใดก็ได้"""
    return brentq(lambda mu: line_table(mu, [line])[0]["over"] - p_over, 0.05, 12)


def pmf(mu, w=0.0):
    """โอกาสของประตูรวม 0-15 แบบปัวซอง w = ค่าปรับที่ระบบเรียนรู้ (0 = ไม่ปรับ) · ou.html มีสูตรเดียวกัน แก้ต้องแก้คู่กัน"""
    z = np.multiply.outer(np.log(mu), K) - gammaln(K + 1) + w
    p = np.exp(z)
    return p / p.sum(-1, keepdims=True)


@lru_cache(maxsize=None)
def settled(line):
    return np.array([asian.settle(int(k), -line) for k in K])


def table_of(p, lines=LINES):
    out = []
    for x in lines:
        win, lose = p @ np.maximum(settled(x), 0), p @ np.maximum(-settled(x), 0)
        out.append({"line": x, "over": float(win / (win + lose))})  # ไม่นับคืนทุน ผลครึ่งนับครึ่ง
    return out


def line_table(mu, lines=LINES, w=0.0):
    return table_of(pmf(mu, w), lines)


def main_line(lines):
    """เส้นหลัก = เส้นที่สูงกับต่ำใกล้ 50/50 ที่สุด แบบเดียวกับที่เว็บราคาตั้ง"""
    return min(lines, key=lambda x: abs(x["over"] - 0.5))


def offered(code, lines):
    """เส้นที่เว็บน่าจะมี เทียบเว็บจริง 32 คู่: เส้นที่แอปเลือกมีในเว็บ 26 คู่ (เดิมคิด 3 เส้นทุกลีก มี 15 คู่)"""
    if code in TWO_LINES:
        near = [x["line"] for x in sorted(lines, key=lambda x: abs(x["over"] - 0.5))[:2]]
        return [x for x in lines if x["line"] in near]
    main = main_line(lines)["line"]
    return [x for x in lines if abs(x["line"] - main) <= 0.25]


def safest(lines):
    """เส้นที่แอปเลือก: ฝั่งที่โอกาสมากสุดในเส้นที่ให้มา ผลสอบอยู่ใน learn ของ backtest.json"""
    return max(lines, key=lambda x: abs(x["over"] - 0.5))


# ---------- คู่ที่ยังไม่เตะ ----------
def espn_total(event):
    """ราคาสูง/ต่ำล่าสุดในข้อมูล ESPN -> (เส้น, สูง, ต่ำ) แบบทศนิยม ไม่มีหรืออ่านไม่ได้ = None"""
    def decimal(american):
        v = 100.0 if american == "EVEN" else float(american)
        return 1 + (v / 100 if v > 0 else 100 / -v)
    try:
        total = event["competitions"][0]["odds"][0]["total"]
        over, under = total["over"]["close"], total["under"]["close"]
        line, o, u = float(over["line"][1:]), decimal(over["odds"]), decimal(under["odds"])
        return (line, o, u) if over["line"][1:] == under["line"][1:] and usable(o, u) else None
    except (KeyError, IndexError, TypeError, ValueError, AttributeError, ZeroDivisionError):
        return None


def espn_day(code, when, days):
    """คู่ทั้งวันของลีกจาก ESPN (นับวันตามเวลานิวยอร์ก) เก็บใน days ไม่ดึงซ้ำ"""
    path = "%s/scoreboard?dates=%s" % (ESPN[code]["slug"], when.astimezone(ZoneInfo("America/New_York")).strftime("%Y%m%d"))
    if path not in days:
        try:
            with urllib.request.urlopen("https://site.api.espn.com/apis/site/v2/sports/soccer/" + path, timeout=20) as r:
                days[path] = json.load(r).get("events", [])
        except (OSError, ValueError) as e:  # ดึงไม่ได้ = ใช้ราคาและตาราง football-data ตามเดิม
            print("ข้อมูล ESPN %s ไม่ได้: %s" % (path, e))
            days[path] = []
    return days[path]


def espn_teams(event):
    return {t["homeAway"]: t["team"]["id"] for t in event["competitions"][0]["competitors"]}


def espn_fixtures(now, days):
    """คู่ใน 2 วันข้างหน้าที่ ESPN มีราคา ใช้เติมช่วงที่ football-data ยังไม่ลงตาราง"""
    for code, league in ESPN.items():
        names = {i: n for n, i in league["teams"].items()}
        for d in range(3):
            for event in espn_day(code, now + dt.timedelta(days=d), days):
                kick = dt.datetime.strptime(event["date"], "%Y-%m-%dT%H:%MZ").replace(tzinfo=dt.timezone.utc).astimezone(UK)
                ids = espn_teams(event)
                if now < kick < now + dt.timedelta(days=2) and event["status"]["type"]["name"] == "STATUS_SCHEDULED" and espn_total(event):
                    yield kick, code, names.get(ids["home"]), names.get(ids["away"]), None, None


def espn_price(code, home, away, kick, days):
    """ราคาที่ใหม่กว่า football-data (ซึ่งลงสัปดาห์ละสองครั้ง) เทียบราคาเว็บที่เจ้าของใช้ 13 คู่ 30 ธ.ค. 2569: ประตูรวมคาดต่าง 0.015 ของเดิมต่าง 0.086"""
    league = ESPN.get(code)
    if not league or home not in league["teams"] or away not in league["teams"]:
        return None
    for event in espn_day(code, kick, days):
        if espn_teams(event) == {"home": league["teams"][home], "away": league["teams"][away]}:
            return espn_total(event)
    return None


def upcoming(m, elo, now, learned):
    f = read(DATA / "fixtures.csv")
    f = f[f.Div.isin(list(LEAGUES))].dropna(subset=["Date", "Time", "HomeTeam", "AwayTeam"])
    fitted, out, skipped, days = {}, {}, set(), {}
    rows = [(dt.datetime.strptime(r["Date"] + " " + r["Time"], "%d/%m/%Y %H:%M").replace(tzinfo=UK), r["Div"], r["HomeTeam"], r["AwayTeam"],
             r.get("Avg>2.5", math.nan), r.get("Avg<2.5", math.nan)) for r in f.to_dict("records")]
    for kick, code, home, away, o, u in rows + list(espn_fixtures(now, days)):
        key = "%s|%s|%s|%s" % (kick.date(), code, home, away)
        if kick <= now or key in out:
            continue
        games = m[m.league == code]
        known = set(games.HomeTeam) | set(games.AwayTeam)
        price = espn_price(code, home, away, kick, days) if kick - now < dt.timedelta(days=2) else None
        average = o is not None and usable(o, u)
        if not (price or average) or home not in known or away not in known:  # ไม่มีราคาหรือไม่รู้จักทีม = ไม่เดา
            skipped.add(key)
            continue
        if code not in fitted:
            fitted[code] = model.fit(games, pd.Timestamp(now.date()))
        p_model, lh, la = over25(fitted[code], home, away, elo[(code, home)], elo[(code, away)])
        if price:
            mu = mean_at(price[0], asian.fair(*price[1:])[0])
        else:
            mu = total_mean(asian.fair(o, u)[0])
        mu *= math.exp(learned["b"][code])
        lines = line_table(mu, w=np.array(learned["w"]))
        p = lines[LINES.index(2.5)]["over"]
        pick = safest(offered(code, lines))
        form = {}
        for side, team in (("home", home), ("away", away)):
            last = games[(games.HomeTeam == team) | (games.AwayTeam == team)].tail(10)
            form[side] = [int(x) for x in last.FTHG + last.FTAG]
        out[key] = {
            "ts": int(kick.timestamp()), "league": code, "home": home, "away": away, "o": o if average else None, "u": u if average else None, "p": p, "model": p_model, "lh": lh, "la": la, "mu": mu, "price": price,
            "lines": lines, "main": main_line(lines)["line"], "line": pick["line"], "lp": pick["over"], "form": form, "data_to": games.date.max().strftime("%d/%m"),
            "made": int(now.timestamp())}
    return out, len(skipped - out.keys())


def settle_live(live, m):
    """ใส่ผลจริงให้คู่ที่บันทึกไว้ก่อนเตะ (หาในไฟล์ผล ลีกและคู่เดียวกัน ห่างไม่เกิน 3 วัน)"""
    for x in live.values():
        if "score" in x:
            continue
        day = pd.Timestamp(dt.datetime.fromtimestamp(x["ts"], UK).date())
        r = m[(m.league == x["league"]) & (m.HomeTeam == x["home"]) & (m.AwayTeam == x["away"]) & ((m.date - day).abs().dt.days <= 3)]
        if len(r):
            goals = int(r.FTHG.iloc[0] + r.FTAG.iloc[0])
            x["score"], x["hit"] = "%d-%d" % (r.FTHG.iloc[0], r.FTAG.iloc[0]), (goals > 2) == (x["p"] >= 0.5)


def build():
    warnings = refresh()
    test = load_json(str(OUT / "backtest.json"))
    now = dt.datetime.now(TH)
    if not test or stale(test, now):
        print("ทดสอบย้อนหลังและเรียนจากผลจริงรอบใหม่...")
        test = backtest()
    m, elo = history()
    path = OUT / "live.json"
    if path.exists() and load_json(str(path)) is None:
        raise SystemExit("อ่าน %s ไม่ได้ หยุดก่อนเขียนทับบันทึกผลจริง" % path)
    live = load_json(str(path), {})
    fresh, skipped = upcoming(m, elo, now, test["learn"])
    live.update(fresh)  # คู่ที่ยังไม่เตะอัปเดตได้ คู่ที่เตะแล้วไม่ถูกแตะ
    settle_live(live, m)
    save_json(str(path), live)
    data = {"made": now.strftime("%d/%m/%Y %H:%M"), "warnings": warnings, "skipped": skipped, "leagues": LEAGUES, "espn": ESPN, "test": test, "site": load_json(str(OUT / "site.json")),
            "live": sorted(live.values(), key=lambda x: x["ts"])}
    page = (Path(__file__).parent / "ou.html").read_text(encoding="utf-8")
    tmp = OUT / "index.tmp"  # มือถืออาจกำลังเปิดหน้านี้อยู่ จึงเขียนเสร็จก่อนแล้วค่อยสลับ
    tmp.write_text(page.replace("/*DATA*/null", json.dumps(data, ensure_ascii=False).replace("<", "\\u003c")), encoding="utf-8")
    os.replace(tmp, OUT / "index.html")
    print("คู่ที่ยังไม่เตะ %d คู่ (ข้าม %d คู่ ข้อมูลไม่พอ)" % (len(fresh), skipped))


# ---------- มือถือ ----------
FILES = {"/": ("text/html; charset=utf-8", lambda: (OUT / "index.html").read_bytes()),
         "/ou_icon.png": ("image/png", (Path(__file__).parent / "ou_icon.png").read_bytes),
         "/ou.webmanifest": ("application/manifest+json", (Path(__file__).parent / "ou.webmanifest").read_bytes)}


class Phone(BaseHTTPRequestHandler):
    """อ่านอย่างเดียว ส่งเฉพาะ 3 ไฟล์ใน FILES และรับเฉพาะเครื่องในบ้านกับ Tailscale"""
    def do_GET(self):
        from play_server import allowed_host, allowed_ip  # ใช้เฉพาะในเครื่อง ชุดที่ขึ้นเว็บไม่มีไฟล์นี้
        kind, body = FILES.get(self.path.split("?")[0], (None, None))
        ok = allowed_ip(self.client_address[0]) and allowed_host(self.headers.get("Host"))
        if not ok or not kind:
            self.send_error(404 if ok else 403)
            return
        data = body()
        self.send_response(200)
        for k, v in (("Content-Type", kind), ("Content-Length", str(len(data))), ("Cache-Control", "no-cache")):
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args):
        pass


def keep_fresh():
    while True:
        try:
            build()
        except (Exception, SystemExit) as e:  # noqa: BLE001  รอบนี้พลาด มือถือยังเห็นหน้าล่าสุด รอบหน้าลองใหม่
            print("อัปเดตรอบนี้ไม่สำเร็จ:", e)
        time.sleep(1800)


def serve():
    from play_server import allowed_ip
    ThreadingHTTPServer.allow_reuse_address = False  # Windows: กันเปิดซ้อนสองหน้าต่างบนพอร์ตเดียวกัน
    try:
        server = ThreadingHTTPServer(("0.0.0.0", PORT), Phone)
    except OSError:
        raise SystemExit("แอปมือถือเปิดอยู่แล้วในอีกหน้าต่าง")
    if not (OUT / "index.html").exists():
        build()
    threading.Thread(target=keep_fresh, daemon=True).start()
    print("เปิดในมือถือด้วยที่อยู่ใดที่อยู่หนึ่ง (เปิดหน้าต่างนี้ค้างไว้)")
    for ip in sorted({x[4][0] for x in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET)}):
        if allowed_ip(ip):
            print("  %s http://%s:%d" % ("ทุกที่ผ่าน Tailscale:" if ip.startswith("100.") else "Wi-Fi บ้าน:", ip, PORT))
    server.serve_forever()


def check():
    for p in (0.3, 0.52, 0.75):
        row = {x["line"]: x["over"] for x in line_table(total_mean(p))}
        assert abs(row[2.5] - p) < 1e-4 and row[1.5] > row[2.5] > row[3.5]
    # ราคา 2.5 เฉลี่ยจริง 30 ธ.ค. 2569 -> เส้นหลักที่เว็บราคาตั้งคืนนั้น
    for p, line in ((0.515, 2.5), (0.558, 2.75), (0.627, 3.0), (0.718, 3.5)):
        assert main_line(line_table(total_mean(p)))["line"] == line
    assert abs(mean_at(3.5, line_table(3.3, [3.5])[0]["over"]) - 3.3) < 1e-6
    quote = lambda o, u, line="2.5": {"competitions": [{"odds": [{"total": {"over": {"close": {"line": "o" + line, "odds": o}}, "under": {"close": {"line": "u2.5", "odds": u}}}}]}]}
    assert np.allclose(espn_total(quote("-125", "EVEN")), (2.5, 1.8, 2.0)) and espn_total(quote("OFF", "+100")) is None
    assert espn_total(quote("-125", "+100", "3.5")) is None and espn_total({"competitions": [{}]}) is None
    now = dt.datetime(2027, 1, 1, 12, tzinfo=UK)
    names, day = ESPN["E0"]["teams"], {}
    for code in ESPN:
        for d in range(3):
            day["%s/scoreboard?dates=%d" % (ESPN[code]["slug"], 20270101 + d)] = []
    event = lambda date, state="STATUS_SCHEDULED": {"date": date, "status": {"type": {"name": state}}, "competitions": [dict(
        quote("-125", "EVEN")["competitions"][0], competitors=[{"homeAway": "home", "team": {"id": names["Leeds"]}}, {"homeAway": "away", "team": {"id": names["Everton"]}}])]}
    day["eng.1/scoreboard?dates=20270101"] = [event("2027-01-01T20:00Z"), event("2027-01-01T11:00Z"), event("2027-01-01T21:00Z", "STATUS_POSTPONED")]
    assert [(k.hour, c, h, a) for k, c, h, a, _, _ in espn_fixtures(now, day)] == [(20, "E0", "Leeds", "Everton")]  # เตะแล้วหรือเลื่อน = ไม่เอา
    pick = safest(offered("SC0", line_table(total_mean(0.697))))  # Dundee United - Celtic: 3 ราคาคือ 3.25 3.5 3.75
    assert pick["line"] == 3.75 and pick["over"] < 0.5
    assert [x["line"] for x in offered("E2", line_table(2.51))] == [2.25, 2.5]  # Bromley - Stevenage ไม่มีเส้น 2
    # ระบบเรียนรู้: ผลเบี่ยงจากราคาจริงต้องจับได้ ผลตรงราคาต้องแทบไม่ปรับ
    rng, one = np.random.default_rng(1), np.ones((20000, 1))
    for true in (1.0, 1.15):
        b, w = fit_bias(one, np.full(20000, 2.6), np.minimum(rng.poisson(2.6 * true, 20000), 15), np.r_[0.0, [20.0] * len(SHAPE)])
        assert abs(pmf(2.6 * math.exp(b[0]), w) @ K - 2.6 * true) < 0.04
    made = {"made": "01/01/2027 12:00", "learn": {"rule": RULE}}
    assert not stale(made, dt.datetime(2027, 1, 8, 11, tzinfo=TH)) and stale(made, dt.datetime(2027, 1, 8, 13, tzinfo=TH)) and stale({"made": "01/01/2027 12:00"}, now)
    assert abs(blend([0, 0, 1], 0.9, 0.6) - 0.6) < 1e-9
    t = pd.DataFrame({"goals": [3, 2, 0], "o": [2.0] * 3, "u": [1.8] * 3})
    g = graded(t, np.array([0.6, 0.6, 0.3]))
    assert list(g.hit) == [True, False, True] and np.allclose(g.profit, [1.0, -1.0, 0.8]) and np.allclose(g.conf, [0.6, 0.6, 0.7])
    m = pd.DataFrame({"league": ["E0"], "HomeTeam": ["A"], "AwayTeam": ["B"], "FTHG": [2], "FTAG": [1], "date": [pd.Timestamp("2026-12-28")]})
    ts = int(dt.datetime(2026, 12, 28, 20, tzinfo=UK).timestamp())
    live = {"x": {"ts": ts, "league": "E0", "home": "A", "away": "B", "p": 0.4}, "y": {"ts": ts, "league": "E0", "home": "B", "away": "A", "p": 0.4}}
    settle_live(live, m)
    assert live["x"]["score"] == "2-1" and live["x"]["hit"] is False and "score" not in live["y"]
    for x in ESPN.values():
        assert len(set(x["teams"].values())) == len(x["teams"])  # สองทีมใช้รหัสเดียวกัน = สกอร์สลับคู่
    server = ThreadingHTTPServer(("127.0.0.1", 0), Phone)
    threading.Thread(target=server.serve_forever, daemon=True).start()

    def status(path, host="localhost"):
        try:
            return urllib.request.urlopen(urllib.request.Request("http://127.0.0.1:%d%s" % (server.server_port, path), headers={"Host": host})).status
        except urllib.error.HTTPError as e:
            return e.code
    assert status("/ou_icon.png") == status("/ou.webmanifest") == 200
    assert status("/live.json") == status("/../../../CLAUDE.md") == 404 and status("/ou_icon.png", "evil.example") == 403
    server.shutdown()
    print("OK")


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="replace")
    if "--check" in sys.argv:
        check()
    elif "--backtest" in sys.argv:
        refresh()
        print(json.dumps({k: v for k, v in backtest().items() if k != "recent"}, ensure_ascii=False, indent=1))
    elif "--serve" in sys.argv:
        serve()
    else:
        build()
        if "--no-open" not in sys.argv:
            webbrowser.open((OUT / "index.html").as_uri())

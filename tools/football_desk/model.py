"""โมเดลประตู: Poisson ถ่วงเวลา + Elo + แก้สกอร์ต่ำแบบ Dixon-Coles ใช้ข้อมูลก่อนวันแข่งเท่านั้น
ค่าทั้งหมดด้านล่างตั้งไว้ก่อนทดสอบ ห้ามปรับหลังเห็นผลแล้วรายงานเฉพาะรอบที่ดี"""
import math

import numpy as np
from scipy.optimize import minimize, minimize_scalar

HALF_LIFE = 180      # น้ำหนักแมตช์เก่าลดครึ่งทุก 180 วัน
CHANCE_WEIGHT = 0.5  # ส่วนผสมของคุณภาพโอกาส (xG หรือยิงเข้ากรอบ) กับประตูจริง
RIDGE = 1.5          # ดึงค่าทีมเข้าหาค่าเฉลี่ย (กันทีมที่มีข้อมูลน้อย)
ELO_K, ELO_HOME, ELO_NEW = 20.0, 60.0, 1450.0
SIZE = 11            # ตารางสกอร์ 0-10


def prepare(matches):
    """เติม Elo ก่อนแข่ง และเป้าหมายของโมเดล (ประตูผสมคุณภาพโอกาส) ทีละแมตช์ตามเวลา"""
    m = matches.sort_values("date").copy()
    elo, rate, rows = {}, {}, []
    for r in m.itertuples():
        h, a = (r.league, r.HomeTeam), (r.league, r.AwayTeam)
        eh, ea = elo.get(h, ELO_NEW if r.season != "2324" else 1500.0), elo.get(a, ELO_NEW if r.season != "2324" else 1500.0)
        goals, shots = rate.get(r.league, (30.0, 100.0))  # ประตูต่อยิงเข้ากรอบ ของแมตช์ก่อนหน้า
        chance = []
        for xg, sot, scored in ((getattr(r, "hxg", math.nan), getattr(r, "HST", math.nan), r.FTHG),
                                (getattr(r, "axg", math.nan), getattr(r, "AST", math.nan), r.FTAG)):
            if xg == xg:
                chance.append(xg)
            elif sot == sot:
                chance.append(sot * goals / shots)
            else:
                chance.append(scored)
        rows.append((eh, ea, (1 - CHANCE_WEIGHT) * r.FTHG + CHANCE_WEIGHT * chance[0],
                     (1 - CHANCE_WEIGHT) * r.FTAG + CHANCE_WEIGHT * chance[1]))
        expected = 1 / (1 + 10 ** ((ea - eh - ELO_HOME) / 400))
        actual = 1.0 if r.FTHG > r.FTAG else 0.0 if r.FTHG < r.FTAG else 0.5
        move = ELO_K * max(1.0, math.log1p(abs(r.FTHG - r.FTAG))) * (actual - expected)
        elo[h], elo[a] = eh + move, ea - move
        if r.HST == r.HST and r.AST == r.AST:
            rate[r.league] = (goals + r.FTHG + r.FTAG, shots + r.HST + r.AST)
    m["elo_h"], m["elo_a"], m["y_h"], m["y_a"] = zip(*rows)
    return m, elo


def fit(train, when):
    """ประมาณพลังรุก/รับของทุกทีมจากแมตช์ก่อนวัน when"""
    train = train[train["date"] < when]
    teams = sorted(set(train.HomeTeam) | set(train.AwayTeam))
    index = {t: i for i, t in enumerate(teams)}
    n = len(teams)
    h = train.HomeTeam.map(index).to_numpy()
    a = train.AwayTeam.map(index).to_numpy()
    w = 0.5 ** ((when - train.date).dt.days.to_numpy() / HALF_LIFE)
    gap = (train.elo_h - train.elo_a).to_numpy() / 400
    yh, ya = train.y_h.to_numpy(float), train.y_a.to_numpy(float)

    def loss(x):
        base, home, beta, att, dfn = x[0], x[1], x[2], x[3:3 + n], x[3 + n:]
        eta_h = base + home + att[h] - dfn[a] + beta * gap
        eta_a = base + att[a] - dfn[h] - beta * gap
        lh, la = np.exp(eta_h), np.exp(eta_a)
        value = np.sum(w * (lh - yh * eta_h + la - ya * eta_a)) + RIDGE * (np.sum(att ** 2) + np.sum(dfn ** 2)) + 5 * beta ** 2
        rh, ra = w * (lh - yh), w * (la - ya)
        grad = np.zeros_like(x)
        grad[0] = rh.sum() + ra.sum()
        grad[1] = rh.sum()
        grad[2] = np.sum((rh - ra) * gap) + 10 * beta
        grad[3:3 + n] = np.bincount(h, rh, n) + np.bincount(a, ra, n) + 2 * RIDGE * att
        grad[3 + n:] = -np.bincount(a, rh, n) - np.bincount(h, ra, n) + 2 * RIDGE * dfn
        return value, grad

    start = np.zeros(3 + 2 * n)
    start[0], start[1] = 0.2, 0.2
    best = minimize(loss, start, jac=True, method="L-BFGS-B").x
    model = {"index": index, "x": best, "n": n}
    lh, la = np.array([rates(model, r.HomeTeam, r.AwayTeam, r.elo_h, r.elo_a) for r in train.itertuples()]).T
    hg, ag = train.FTHG.to_numpy(int), train.FTAG.to_numpy(int)

    def rho_loss(rho):
        return -np.sum(w * np.log(np.clip(tau(hg, ag, lh, la, rho), 1e-9, None)))

    model["rho"] = float(minimize_scalar(rho_loss, bounds=(-0.18, 0.18), method="bounded").x)
    return model


def tau(hg, ag, lh, la, rho):
    return np.where((hg == 0) & (ag == 0), 1 - lh * la * rho,
                    np.where((hg == 0) & (ag == 1), 1 + lh * rho,
                             np.where((hg == 1) & (ag == 0), 1 + la * rho,
                                      np.where((hg == 1) & (ag == 1), 1 - rho, 1.0))))


def rates(model, home_team, away_team, elo_h, elo_a):
    """ประตูคาดหวังของสองทีม ทีมที่ไม่เคยเห็น = ค่าเฉลี่ยลีก (ปรับด้วย Elo)"""
    x, n, index = model["x"], model["n"], model["index"]
    att = lambda t: x[3 + index[t]] if t in index else 0.0
    dfn = lambda t: x[3 + n + index[t]] if t in index else 0.0
    gap = (elo_h - elo_a) / 400
    return (math.exp(x[0] + x[1] + att(home_team) - dfn(away_team) + x[2] * gap),
            math.exp(x[0] + att(away_team) - dfn(home_team) - x[2] * gap))


def grid(lh, la, rho, size=SIZE):
    k = np.arange(size)
    fact = np.array([math.factorial(i) for i in range(size)], float)
    table = np.outer(np.exp(-lh) * lh ** k / fact, np.exp(-la) * la ** k / fact)
    for i, j in ((0, 0), (0, 1), (1, 0), (1, 1)):
        table[i, j] *= float(tau(i, j, lh, la, rho))
    return table / table.sum()


def result_probs(table):
    return float(np.tril(table, -1).sum()), float(np.trace(table)), float(np.triu(table, 1).sum())

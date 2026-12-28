"""Football Desk: รายการของเจ้าของ · วิเคราะห์คู่ที่เจ้าของเลือก · ล็อกรายวัน · ตัดผลราคาต่อเอเชีย · เทียบผล
เพื่อการศึกษาและวัดผลเท่านั้น หน่วย (unit) คงที่ 1 ต่อคู่ ไม่ใช่เงินจริง ระบบไม่ส่งออเดอร์/ไม่วางเงินใด ๆ
ไฟล์:
  work/football/mine/<day>.json          รายการของเจ้าของ (แก้ได้จนถึงเวลาล็อก)
  work/football/ledger/<day>.json        ล็อกแล้ว ห้ามแก้ (เขียนครั้งเดียวด้วยโหมด "x")
  work/football/ledger/<day>.result.json ผลจริง + ตัดผล (แยกไฟล์ ไม่แตะไฟล์ที่ล็อก)
<day> = วันของโปรแกรมแบบไทย (เวลาไทยลบ 12 ชม. เหมือนตารางบอลไทย คู่ตีหนึ่งอยู่ในโปรแกรมเมื่อวาน)"""
import datetime, json, math, os, sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from football_desk.asian import settle, profit, fair  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
FB = os.path.join(ROOT, "work", "football")
TH = datetime.timezone(datetime.timedelta(hours=7))
MAX_MINE = 10
LOCK_BEFORE = 30 * 60
SIDES = ("home", "away", "over", "under")
SIDE_TH = {"home": "เจ้าบ้าน", "away": "ทีมเยือน", "over": "สูง", "under": "ต่ำ"}
DEFAULT_PRICE = 1.90  # ใช้เมื่อไม่มีราคาจริงตอนล็อก (บันทึกว่า "ราคาสมมติ")
WARN = "เพื่อการศึกษาและวัดผลเท่านั้น ไม่ใช่คำแนะนำให้เดิมพัน ไม่รับประกันผล การพนันออนไลน์ผิดกฎหมายในประเทศไทย"


def program_day(ts):
    return (datetime.datetime.fromtimestamp(ts, TH) - datetime.timedelta(hours=12)).date().isoformat()


def load(path, default=None):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def save(path, data, exclusive=False):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    if exclusive:  # ไฟล์ล็อก: มีแล้ว = FileExistsError (ห้ามเขียนทับ)
        with open(path, "x", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=1)
        return
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


def board(path=os.path.join(ROOT, "office", "football.js")):
    t = open(path, encoding="utf-8").read()
    return json.loads(t[t.index("=") + 1:].strip().rstrip(";"))


# ---------- ราคา/เส้นของแต่ละฝั่ง ----------
def lines_of(m):
    """AH (แต้มต่อเจ้าบ้าน + ราคา) และ OU ใกล้ 2.5 ที่สุด จาก Pinnacle · ไม่มี AH ใช้เส้นไทย (ไม่มีราคา)"""
    ah = ou = None
    for x in m.get("lines") or []:
        k, _, rest = x.partition(" ")
        try:
            v, prices = rest.split(": ")
            a, b = (float(q) for q in prices.split(" / "))
            v = float(v)
        except ValueError:
            continue
        if k == "AH" and ah is None:
            ah = (v, a, b)
        if k == "OU" and v >= 1.5 and (ou is None or abs(v - 2.5) < abs(ou[0] - 2.5)):
            ou = (v, a, b)
    if ah is None and m.get("th_hcp") is not None:
        ah = (m["th_hcp"], None, None)
    return ah, ou


def leg(m, side):
    """ฝั่งที่เลือก -> line (มุมของฝั่งนั้น), price, prob ตลาดตัดค่าน้ำ (ถ้ามีราคา 2 ฝั่ง)"""
    ah, ou = lines_of(m)
    if side in ("home", "away"):
        if not ah:
            return None
        line = ah[0] if side == "home" else -ah[0]
        a, b = ah[1], ah[2]
    else:
        if not ou:
            return None
        line, a, b = ou
    pr = (a if side in ("home", "over") else b) if a and b else None
    p = None
    if a and b:
        fa, fb = fair(a, b)
        p = fa if side in ("home", "over") else fb
    return {"line": line, "price": pr, "p": p}


# ---------- รายการของเจ้าของ ----------
def save_mine(day, picks, state, now=None, root=FB):
    """ตรวจและบันทึก · คืน (code, data)"""
    now = now or datetime.datetime.now(datetime.timezone.utc).timestamp()
    if os.path.exists(os.path.join(root, "ledger", day + ".json")):
        return 409, {"error": "ล็อกรายการของวันนี้แล้ว แก้ไม่ได้"}
    if not isinstance(picks, list) or len(picks) > MAX_MINE:
        return 400, {"error": "เลือกได้ไม่เกิน %d คู่ต่อวัน" % MAX_MINE}
    by = {m["id"]: m for m in state.get("matches") or []}
    kicks = [m["ts"] for m in by.values() if m.get("ts") and program_day(m["ts"]) == day]
    if kicks and min(kicks) - LOCK_BEFORE <= now:   # ล็อกทั้งวันตอน 30 นาทีก่อนคู่แรก แม้งานล็อกอัตโนมัติยังไม่รัน
        return 409, {"error": "ล็อกรายการของวันนี้แล้ว (30 นาทีก่อนคู่แรก) แก้ไม่ได้"}
    out, seen = [], set()
    for p in picks:
        if not isinstance(p, dict) or p.get("id") not in by or p.get("side") not in SIDES or p["id"] in seen:
            return 400, {"error": "รายการไม่ถูกต้อง"}
        m = by[p["id"]]
        if program_day(m["ts"]) != day:
            return 400, {"error": "คู่นี้ไม่อยู่ในโปรแกรมวันนี้"}
        if m["ts"] - LOCK_BEFORE <= now:
            return 409, {"error": "ใกล้เวลาเตะแล้ว แก้คู่นี้ไม่ได้"}
        if leg(m, p["side"]) is None:
            return 400, {"error": "คู่นี้ไม่มีราคาสำหรับฝั่ง " + SIDE_TH[p["side"]]}
        seen.add(p["id"])
        out.append({"id": p["id"], "side": p["side"]})
    save(os.path.join(root, "mine", day + ".json"), {"day": day, "picks": out,
                                                    "saved_at": datetime.datetime.fromtimestamp(now, TH).isoformat(timespec="seconds")})
    return 200, {"ok": True, "picks": out}


# ---------- วิเคราะห์คู่ที่เจ้าของเลือก ----------
def analyze(m, side):
    """ช่วงความน่าจะเป็น ความมั่นใจ edge จุดแข็ง/เสี่ยง คำแนะนำ เก็บ/ระวัง/ตัดออก (เขียนเองจากตัวเลข)"""
    lg = leg(m, side)
    out = {"id": m["id"], "side": side, "side_th": SIDE_TH[side], "home": m["home"], "away": m["away"], "league": m["league"],
           "kick": m["kick"], "sources": list(m.get("sources") or ["goal7.cc (เส้นต่อรองไทย)"])}
    if not lg or lg["p"] is None:
        out.update(verdict="ข้อมูลไม่พอ", conf="ต่ำ", range=None, edge=None, line=lg and lg["line"],
                   why=["ไม่มีราคาตลาดสากลของฝั่งนี้ จึงประเมินโอกาสไม่ได้"], risk=["ไม่มีข้อมูลข่าวทีม/ตัวจริง"])
        return out
    books = len(m.get("books") or [])
    agree = m.get("agree")
    conf = "สูง" if books >= 2 and agree == "ตรงกัน" else "กลาง" if books >= 1 and agree != "ต่าง" else "ต่ำ"
    w = {"สูง": 0.03, "กลาง": 0.06, "ต่ำ": 0.10}[conf]
    p = lg["p"]
    edge = p * lg["price"] - 1 if lg["price"] else None
    why, risk = [], ["ยังไม่มีข่าวเจ็บ/แบน/ตัวจริงจากแหล่งทางการ"]
    why.append("ตลาด Pinnacle (ตัดค่าน้ำ) ให้ฝั่ง%s ราว %.0f%% ที่เส้น %+g" % (SIDE_TH[side], p * 100, lg["line"]))
    claude = m.get("side")
    if side in ("home", "away") and claude:
        if claude == side:
            why.append("ตรงกับฝั่งที่ Claude เลือก (คะแนน %s)" % m.get("score"))
        else:
            risk.append("สวนกับฝั่งที่ Claude เลือก (%s)" % SIDE_TH[claude])
    if agree == "ต่าง":
        risk.append("ตลาดไทยกับสากลมองต่างกัน")
    for r in (m.get("reasons") or [])[1:2]:
        if r:
            why.append(r)
    if p >= 0.55 and (claude in (None, side) or side in ("over", "under")) and agree != "ต่าง":
        verdict = "ควรเก็บ"
    elif p < 0.45 or (claude and side in ("home", "away") and claude != side and p < 0.5):
        verdict = "ควรตัดออก"
    else:
        verdict = "ระวัง"
    out.update(verdict=verdict, conf=conf, p=round(p, 4), range=[round(max(0, p - w), 3), round(min(1, p + w), 3)],
               edge=None if edge is None else round(edge, 4), line=lg["line"], price=lg["price"], why=why[:3], risk=risk[:3])
    return out


def compare(mine_an, state):
    """เทียบรายการเจ้าของกับ Claude: คู่ที่อ่อนสุดของคุณ / คู่ที่ Claude เลือกแต่คุณยังไม่เลือก / โอกาสถูกครบ"""
    tiers = state.get("tiers") or {}
    by = {m["id"]: m for m in state.get("matches") or []}
    have = [a for a in mine_an if a.get("p") is not None]
    weakest = min(have, key=lambda a: a["p"]) if have else None
    chosen = {a["id"] for a in mine_an}
    add = []
    for i in tiers.get("top8") or []:
        if i not in chosen and i in by:
            m = by[i]
            add.append({"id": i, "home": m["home"], "away": m["away"], "pick": m.get("pick"), "score": m.get("score"),
                        "why": (m.get("reasons") or [""])[0]})
    allp = [a["p"] for a in have]
    parlay = math.prod(allp) if allp and len(allp) == len(mine_an) else None
    pairs = []
    if weakest and add:
        pairs.append("แทน %s (%s %.0f%%) ด้วย %s vs %s (คะแนน Claude %s)" % (
            weakest["home"] + " vs " + weakest["away"], weakest["side_th"], weakest["p"] * 100, add[0]["home"], add[0]["away"], add[0]["score"]))
    return {"weakest": weakest and weakest["id"], "suggest": add[:3], "pairs": pairs, "parlay": parlay,
            "parlay_note": None if parlay is None else "ถ้ารวมทุกคู่ในใบเดียว โอกาสถูกครบ ≈ %.1f%% (สมมติแต่ละคู่อิสระ โอกาสลดเร็วมากเมื่อเพิ่มคู่)" % (parlay * 100)}


# ---------- ล็อกรายวัน ----------
def entry(m, side):
    lg = leg(m, side) or {}
    return {"id": m["id"], "league": m["league"], "home": m["home"], "away": m["away"], "kick": m["kick"], "ts": m["ts"],
            "af": m.get("af"), "side": side, "line": lg.get("line"), "price": lg.get("price") or DEFAULT_PRICE,
            "assumed_price": not lg.get("price"), "p": lg.get("p"), "score": m.get("score")}


def maybe_lock(state, now=None, root=FB):
    """ถึงเวลาล็อก (30 นาทีก่อนคู่แรกของโปรแกรม) -> เขียน ledger/<day>.json ครั้งเดียว · คืน path หรือ None"""
    now = now or datetime.datetime.now(datetime.timezone.utc).timestamp()
    ms = [m for m in state.get("matches") or [] if m.get("ts")]
    by = {m["id"]: m for m in ms}
    days = sorted({program_day(m["ts"]) for m in ms if m["id"] in set(sum((state.get("tiers") or {}).values(), []))} |
                  {f[:-5] for f in os.listdir(os.path.join(root, "mine")) if f.endswith(".json")} if os.path.isdir(os.path.join(root, "mine")) else
                  {program_day(m["ts"]) for m in ms if m["id"] in set(sum((state.get("tiers") or {}).values(), []))})
    done = None
    for day in days:
        path = os.path.join(root, "ledger", day + ".json")
        if os.path.exists(path):
            continue
        todays = [m for m in ms if program_day(m["ts"]) == day]
        # ล็อกได้ตั้งแต่ 30 นาทีก่อนคู่แรก (ตรงกับเวลาที่ save_mine หยุดรับ) · เรียกจากงาน 30 นาทีและทุกครั้งที่เปิดหน้าต่าง
        if not todays or now < min(m["ts"] for m in todays) - LOCK_BEFORE:
            continue
        # ล็อกช้า (ไม่มีงาน/คนเปิดหน้า) = ไม่นับคู่ที่เตะไปแล้ว กันรายการที่คิดหลังรู้ผล
        claude = {k: [entry(by[i], by[i]["side"]) for i in v if i in by and program_day(by[i]["ts"]) == day and by[i]["ts"] > now]
                  for k, v in (state.get("tiers") or {}).items()}
        mine = [entry(by[p["id"]], p["side"]) for p in (load(os.path.join(root, "mine", day + ".json"), {}) or {}).get("picks", [])
                if p["id"] in by]
        data = {"day": day, "locked_at": datetime.datetime.fromtimestamp(now, TH).isoformat(timespec="seconds"),
                "first_kick": min(m["ts"] for m in todays), "late": now > min(m["ts"] for m in todays), "unit": 1, "claude": claude, "mine": mine, "warning": WARN}
        try:
            save(path, data, exclusive=True)
            done = path
        except FileExistsError:
            pass
    return done


# ---------- ตัดผล (เช้าวันถัดไป) ----------
def grade(e, score):
    """score = [ประตูเจ้าบ้าน, ประตูเยือน] -> ผล (1/0.5/0/-0.5/-1) และ unit"""
    h, a = score
    if e["side"] == "home":
        r = settle(h - a, e["line"])
    elif e["side"] == "away":
        r = settle(a - h, e["line"])
    elif e["side"] == "over":
        r = settle(h + a, -e["line"])
    else:
        r = -settle(h + a, -e["line"])
    return float(r), round(profit(r, e["price"]), 4)


WORD = {1.0: "ได้เต็ม", 0.5: "ได้ครึ่ง", 0.0: "คืนทุน", -0.5: "เสียครึ่ง", -1.0: "เสียเต็ม"}


def summarize(entries):
    n = len(entries)
    g = [e for e in entries if "result" in e]
    win = sum(1 for e in g if e["result"] > 0)
    push = sum(1 for e in g if e["result"] == 0)
    lose = sum(1 for e in g if e["result"] < 0)
    units = round(sum(e["units"] for e in g), 4)
    exp = [e["p"] for e in g if e.get("p") is not None]
    return {"n": n, "graded": len(g), "win": win, "push": push, "lose": lose,
            "rate": round(win / (win + lose), 4) if win + lose else None, "units": units,
            "roi": round(units / len(g), 4) if g else None, "expected": round(sum(exp) / len(exp), 4) if exp else None}


def settle_day(day, results, root=FB, now=None):
    """results = {id: [h, a]} (ผลเต็มเวลา) -> ledger/<day>.result.json (ไม่แก้ไฟล์ล็อก) · คู่ที่ยังไม่มีผลไม่นับ"""
    lk = load(os.path.join(root, "ledger", day + ".json"))
    if not lk:
        return None
    out = {"day": day, "graded_at": datetime.datetime.fromtimestamp(now or datetime.datetime.now().timestamp(), TH).isoformat(timespec="seconds"),
           "lists": {}, "missing": []}
    lists = dict(lk["claude"], mine=lk["mine"])
    for k, es in lists.items():
        rows = []
        for e in es:
            e = dict(e)
            if e["id"] in results and e.get("line") is not None:
                e["result"], e["units"] = grade(e, results[e["id"]])
                e["word"] = WORD[e["result"]]
                e["score_ft"] = results[e["id"]]
            elif e["id"] not in out["missing"]:
                out["missing"].append(e["id"])
            rows.append(e)
        out["lists"][k] = {"rows": rows, "sum": summarize(rows)}
    m, c = out["lists"]["mine"]["sum"], out["lists"].get("top5", {"sum": {"units": 0}})["sum"]
    only_m = [e for e in out["lists"]["mine"]["rows"] if "units" in e and e["id"] not in {x["id"] for x in out["lists"].get("top5", {"rows": []})["rows"]}]
    best = max(only_m, key=lambda e: e["units"], default=None)
    worst = min(only_m, key=lambda e: e["units"], default=None)
    if m["graded"]:
        diff = m["units"] - c["units"]
        why = best if diff > 0 else worst
        out["verdict"] = "วันนี้รายการของคุณ%s Claude top5 %+.2f unit%s" % (
            "ทำได้ดีกว่า" if diff > 0 else "แพ้" if diff < 0 else "เท่ากับ", diff,
            (" เพราะ %s vs %s (%s %s)" % (why["home"], why["away"], SIDE_TH[why["side"]], why["word"])) if why and diff else "")
    save(os.path.join(root, "ledger", day + ".result.json"), out)
    return out


def history(root=FB):
    """สะสมทุกวันที่ตัดผลแล้ว + ตาราง calibration ง่าย ๆ"""
    d = os.path.join(root, "ledger")
    days, acc, cal = [], {}, {}
    for f in sorted(os.listdir(d)) if os.path.isdir(d) else []:
        if not f.endswith(".result.json"):
            continue
        r = load(os.path.join(d, f))
        if not r:
            continue
        days.append({"day": r["day"], "verdict": r.get("verdict"), "lists": {k: v["sum"] for k, v in r["lists"].items()}})
        for k, v in r["lists"].items():
            acc.setdefault(k, []).extend(v["rows"])
        for e in r["lists"].get("top8", {"rows": []})["rows"] + r["lists"]["mine"]["rows"]:
            if e.get("p") is not None and "result" in e and e["result"] != 0:
                b = "%d-%d%%" % (min(9, int(e["p"] * 10)) * 10, min(9, int(e["p"] * 10)) * 10 + 10)
                c = cal.setdefault(b, {"n": 0, "hit": 0, "p": 0.0})
                c["n"] += 1
                c["hit"] += 1 if e["result"] > 0 else 0
                c["p"] += e["p"]
    total = {k: summarize(v) for k, v in acc.items()}
    calib = [{"bucket": b, "n": c["n"], "expected": round(c["p"] / c["n"], 3), "actual": round(c["hit"] / c["n"], 3)} for b, c in sorted(cal.items())]
    note = "เพิ่งเก็บ %d วัน ตัวอย่างน้อยเกินกว่าจะสรุปว่าใครเก่งกว่า (ควรมีหลายร้อยคู่) ห้ามใช้ผลนี้เพิ่มเงินเดิมพัน" % len(days)
    return {"days": days[-30:], "total": total, "calibration": calib, "note": note, "warning": WARN}


def results_from_fixtures(fixtures, ids_by_af):
    """API-Football fixtures (cache) -> {id: [h, a]} เฉพาะคู่ที่จบ 90 นาที (FT) · AET/PEN ใช้สกอร์ 90 นาที"""
    out = {}
    for f in fixtures:
        i = ids_by_af.get((f.get("fixture") or {}).get("id"))
        st = ((f.get("fixture") or {}).get("status") or {}).get("short")
        if not i or st not in ("FT", "AET", "PEN"):
            continue
        s = (f.get("score") or {}).get("fulltime") or f.get("goals") or {}
        if s.get("home") is not None and s.get("away") is not None:
            out[i] = [int(s["home"]), int(s["away"])]
    return out


def status_for(day, state, root=FB):
    """ทุกอย่างที่กระดานต้องใช้ในหน้าต่าง "ของฉัน / ของ Claude / เทียบผล" """
    mine = (load(os.path.join(root, "mine", day + ".json"), {}) or {}).get("picks", [])
    by = {m["id"]: m for m in state.get("matches") or []}
    an = [analyze(by[p["id"]], p["side"]) for p in mine if p["id"] in by]
    lk = os.path.exists(os.path.join(root, "ledger", day + ".json"))
    return {"day": day, "mine": mine, "analysis": an, "compare": compare(an, state), "locked": lk,
            "max": MAX_MINE, "history": history(root), "warning": WARN}


# ---------- ทดสอบ: จำลอง 3 วัน ----------
def check():
    import tempfile
    root = tempfile.mkdtemp()
    # ตัดผลราคาต่อเอเชีย (คำนวณมือ)
    E = lambda side, line, price=1.9: {"side": side, "line": line, "price": price}
    assert grade(E("home", -0.5), [1, 0]) == (1.0, 0.9)
    assert grade(E("home", -0.25), [0, 0]) == (-0.5, -0.5)          # ต่อควบ เสมอ = เสียครึ่ง
    assert grade(E("away", 0.25), [0, 0]) == (0.5, 0.45)            # รองควบ เสมอ = ได้ครึ่ง
    assert grade(E("home", -1.0), [2, 1]) == (0.0, 0.0)             # ต่อลูก ชนะ 1 = คืนทุน
    assert grade(E("home", -0.75), [2, 1]) == (0.5, 0.45)           # ต่อลูกควบครึ่ง ชนะ 1 = ได้ครึ่ง
    assert grade(E("away", 0.75), [2, 1]) == (-0.5, -0.5)
    assert grade(E("over", 2.5), [2, 1]) == (1.0, 0.9) and grade(E("under", 2.5), [2, 1]) == (-1.0, -1.0)
    assert grade(E("over", 2.25), [1, 1]) == (-0.5, -0.5) and grade(E("under", 2.25), [1, 1]) == (0.5, 0.45)
    assert grade(E("over", 3.0), [2, 1]) == (0.0, 0.0)

    def mk(i, ts, ah, side, score=60, ou=None):
        lines = ["AH %g: 1.95 / 1.95" % ah] + (["OU %g: 1.9 / 2.0" % ou] if ou else [])
        return {"id": i, "league": "UEL", "home": "H" + i, "away": "A" + i, "kick": "", "ts": ts, "lines": lines,
                "books": ["pinnacle", "bet365"], "agree": "ตรงกัน", "side": side, "pick": SIDE_TH[side], "score": score, "reasons": ["r"]}
    base = int(datetime.datetime(2026, 12, 10, 18, 0, tzinfo=datetime.timezone.utc).timestamp())
    allres = {}
    for d in range(3):
        t0 = base + d * 86400
        ms = [mk("d%dm%d" % (d, k), t0 + k * 600, [-0.5, 0.25, -1.0, 0.75, -0.25, 0, 1.5, -2][k], "home" if k % 2 == 0 else "away", 80 - k, 2.5)
              for k in range(8)]
        st = {"matches": ms, "tiers": {"top3": [m["id"] for m in ms[:3]], "top5": [m["id"] for m in ms[:5]], "top8": [m["id"] for m in ms]}}
        day = program_day(t0)
        early = t0 - 5 * 3600
        assert save_mine(day, [{"id": ms[6]["id"], "side": "home"}, {"id": ms[1]["id"], "side": "away"}, {"id": ms[0]["id"], "side": "over"}], st, early, root)[0] == 200
        assert save_mine(day, [{"id": "x", "side": "home"}], st, early, root)[0] == 400
        assert save_mine(day, [{"id": ms[0]["id"], "side": "draw"}], st, early, root)[0] == 400
        assert save_mine(day, [{"id": m["id"], "side": "home"} for m in ms] * 2, st, early, root)[0] == 400  # เกิน 10
        assert maybe_lock(st, early, root) is None                       # ยังไม่ถึงเวลา
        p = maybe_lock(st, t0 - LOCK_BEFORE + 1, root)
        assert p and p.endswith(day + ".json")
        before = open(p, encoding="utf-8").read()
        assert save_mine(day, [], st, t0 - 10, root)[0] == 409           # ล็อกแล้วแก้ไม่ได้
        assert save_mine(day, [], st, t0 - LOCK_BEFORE + 1, root)[0] == 409   # ถึงเวลาล็อกแล้วแก้ไม่ได้ แม้ไฟล์ล็อกยังไม่ถูกเขียน
        assert maybe_lock(st, t0 + 99, root) is None                     # ไม่เขียนซ้ำ
        try:
            save(p, {}, exclusive=True)
            raise AssertionError("ไฟล์ล็อกต้องเขียนทับไม่ได้")
        except FileExistsError:
            pass
        res = {m["id"]: [[1, 0], [0, 0], [2, 1], [1, 1], [0, 1], [3, 3], [0, 2], [4, 0]][k] for k, m in enumerate(ms)}
        allres[day] = settle_day(day, res, root)
        assert open(p, encoding="utf-8").read() == before                # ตัดผลแล้วไฟล์ล็อกไม่เปลี่ยน
    # วันแรก คำนวณมือ: top3 = m0 เจ้าบ้าน -0.5 (1-0 ได้เต็ม +0.95) · m1 เยือนต่อ -0.25 (0-0 เสียครึ่ง -0.5) · m2 เจ้าบ้าน -1 (2-1 คืนทุน 0) = 0.45
    r = allres[program_day(base)]
    s3 = r["lists"]["top3"]["sum"]
    assert (s3["win"], s3["push"], s3["lose"]) == (1, 1, 1) and abs(s3["units"] - 0.45) < 1e-9, s3
    mm = r["lists"]["mine"]
    # ของฉัน: m6 เจ้าบ้าน +1.5 (0-2 เสียเต็ม -1) · m1 เยือน -0.25 (0-0 เสียครึ่ง -0.5) · m0 สูง 2.5 (1-0 เสียเต็ม -1) = -2.5
    assert abs(mm["sum"]["units"] - (-2.5)) < 1e-9 and mm["sum"]["n"] == 3, mm["sum"]
    assert "แพ้" in r["verdict"]
    h = history(root)
    assert len(h["days"]) == 3 and abs(h["total"]["top3"]["units"] - 3 * 0.45) < 1e-9 and "ตัวอย่างน้อย" in h["note"]
    assert h["calibration"] and all(0 <= c["actual"] <= 1 for c in h["calibration"])
    # วิเคราะห์ + เทียบ
    st = {"matches": [mk("a", base, -0.5, "home"), mk("b", base, 0.5, "away", 40)], "tiers": {"top3": ["a", "b"], "top5": ["a", "b"], "top8": ["a", "b"]}}
    a = analyze(st["matches"][0], "home")
    assert a["range"][0] < a["p"] < a["range"][1] and a["conf"] == "สูง" and a["edge"] is not None
    assert analyze(dict(st["matches"][0], lines=[], th_hcp=None), "home")["verdict"] == "ข้อมูลไม่พอ"
    c = compare([a], st)
    assert c["suggest"][0]["id"] == "b" and abs(c["parlay"] - a["p"]) < 1e-9
    # กระดานไม่พังเมื่อไม่มีรายการ/ผล
    empty = status_for("2026-01-01", {"matches": []}, tempfile.mkdtemp())
    assert empty["mine"] == [] and empty["history"]["days"] == []
    print("ledger check ผ่าน: จำลอง 3 วัน ล็อกแล้วแก้ไม่ได้ ตัดผล AH ถูก ตารางตรงคำนวณมือ")
    return root


if __name__ == "__main__":
    check()

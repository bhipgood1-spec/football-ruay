"""คณิตราคาต่อรองเอเชีย: ตัดผล โอกาสแต่ละแบบ ความคุ้ม และสเต็ป
line = แต้มต่อของฝั่งที่เลือก (ต่อ 0.75 = -0.75, รอง = +0.75) · odds = ค่าน้ำแบบทศนิยม (รวมทุน)"""
import numpy as np


def parts(line):
    """ราคาควบ (.25/.75) คือแบ่งเงินครึ่งหนึ่งไปสองราคาข้างเคียง"""
    quarter = round(line * 4) % 2 != 0
    return (line - 0.25, line + 0.25) if quarter else (line, line)


def settle(goal_diff, line):
    """ผลของฝั่งที่เลือก: 1 ได้เต็ม, 0.5 ได้ครึ่ง, 0 คืนทุน, -0.5 เสียครึ่ง, -1 เสียเต็ม (goal_diff = ประตูเรา - เขา)"""
    return sum(int(goal_diff + p > 0) - int(goal_diff + p < 0) for p in parts(line)) / 2  # int: ค่าจาก numpy ลบ bool ไม่ได้


def profit(result, odds):
    return result * (odds - 1) if result > 0 else float(result)


def outcomes(grid, line, home=True):
    """grid[i, j] = โอกาสสกอร์เจ้าบ้าน i ทีมเยือน j -> {ผล: โอกาส} ของฝั่งที่เลือก"""
    n = grid.shape[0]
    diff = np.subtract.outer(np.arange(n), np.arange(n))
    if not home:
        diff = -diff
    out = {1.0: 0.0, 0.5: 0.0, 0.0: 0.0, -0.5: 0.0, -1.0: 0.0}
    for d in range(-(n - 1), n):
        out[float(settle(d, line))] += float(grid[diff == d].sum())
    return out


def total_outcomes(grid, line, over=True):
    """สูง/ต่ำ: line คือเส้นประตูรวม เช่น 2.25"""
    n = grid.shape[0]
    total = np.add.outer(np.arange(n), np.arange(n))
    out = {1.0: 0.0, 0.5: 0.0, 0.0: 0.0, -0.5: 0.0, -1.0: 0.0}
    for t in range(2 * n - 1):
        result = settle(t, -line)
        out[float(result if over else -result)] += float(grid[total == t].sum())
    return out


def value(p, odds):
    """กำไรคาดหวังต่อ 1 หน่วยที่ค่าน้ำจริง (รวมค่าน้ำเจ้ามือแล้ว)"""
    return sum(chance * profit(result, odds) for result, chance in p.items())


def effective(p):
    """โอกาส "ถูก" แบบเทียบกับราคาตลาดได้: ไม่นับส่วนที่คืนทุน ผลครึ่งนับครึ่ง"""
    win, lose = p[1.0] + p[0.5] / 2, p[-1.0] + p[-0.5] / 2
    return win / (win + lose) if win + lose else 0.5


def fair(odds_a, odds_b):
    """ตัดค่าน้ำออกจากราคาสองฝั่ง -> โอกาสที่ตลาดมอง"""
    a, b = 1.0 / odds_a, 1.0 / odds_b
    return a / (a + b), b / (a + b)


def parlay(legs):
    """โอกาสที่ทุกคู่ "ได้" (เต็มหรือครึ่ง) พร้อมกัน สมมติว่าแต่ละคู่ไม่เกี่ยวกัน"""
    chance = 1.0
    for p in legs:
        chance *= p[1.0] + p[0.5]
    return chance

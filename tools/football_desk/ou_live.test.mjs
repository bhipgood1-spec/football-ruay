// ตรวจการอ่านสกอร์สด: node ou_live.test.mjs (ไม่ต่อเน็ต)
import assert from "node:assert";
import {readFileSync} from "node:fs";
const page = readFileSync(new URL("ou.html", import.meta.url), "utf8");
const {readScore, usDay, lineResult, nightList, readPrice, reprice, goalsText, waterValue, overChance, offered} = new Function("learned", page.split("// <live>")[1].split("\n").slice(1).join("\n").split("// </live>")[0] + "return {readScore, usDay, lineResult, nightList, readPrice, reprice, goalsText, waterValue, overChance, offered}")({b: {T1: .02}, w: [0, 0, .05]});
const ids = {A: "1", B: "2"};
const event = (h, a, name, state) => [{status: {displayClock: "60'", type: {name, state}}, competitions: [{competitors: [
  {homeAway: "away", score: String(a), team: {id: "2"}}, {homeAway: "home", score: String(h), team: {id: "1"}}]}]}];
const x = {home: "A", away: "B", p: .6}, live = (h, a) => readScore(x, event(h, a, "STATUS_SECOND_HALF", "in"), ids);
live(2, 0); assert.deepEqual(x.now, {score: "2-0", goals: 2, clock: "60'", cancelled: false});
live(2, 1); live(2, 0); assert(x.now.cancelled && x.now.score === "2-0");  // VAR ยกเลิกประตู
live(2, 0); assert(x.now.cancelled);
live(2, 1); assert(!x.now.cancelled && !x.score);  // ยังไม่จบ ห้ามสรุปผล
readScore(x, event(2, 1, "STATUS_FULL_TIME", "post"), ids); assert(x.score === "2-1" && x.hit === true);
const off = {home: "A", away: "B", p: .6}; readScore(off, event(0, 0, "STATUS_POSTPONED", "post"), ids); assert(off.off && !off.score);
const swapped = {home: "B", away: "A", p: .6}; readScore(swapped, event(2, 1, "STATUS_FULL_TIME", "post"), ids); assert(!swapped.score);
assert.equal(usDay(Date.UTC(2026, 11, 28, 20, 45) / 1000), "20261228");
for (const [goals, line, over, want] of [[3, 2.5, true, 1], [2, 2.5, true, -1], [3, 3, true, 0], [3, 3, false, 0], [3, 2.75, true, .5], [3, 2.75, false, -.5], [2, 2.25, true, -.5], [2, 2.25, false, .5], [4, 3.5, false, -1]])
  assert.equal(lineResult(goals, line, over), want, `${goals} ${line} ${over}`);
const at = (d, h) => ({ts: Date.UTC(2027, 0, d, h - 7) / 1000}), late = at(2, 3), round = [at(1, 11), at(1, 19), late, at(2, 13)];  // เวลาไทย
assert.deepEqual(nightList(round, at(1, 20).ts), [round[1], late]);  // คู่ที่เตะแล้วในรอบเดียวกันยังอยู่
assert.deepEqual(nightList(round, at(3, 0).ts), []);
const quote = (o, u, a, b) => ({competitions: [{odds: [{total: {over: {close: {line: "o" + o, odds: a}}, under: {close: {line: "u" + u, odds: b}}}}]}]});
assert.deepEqual(readPrice(quote("2.5", "2.5", "-125", "EVEN")), [2.5, 1.8, 2]);
for (const bad of [quote("2.5", "3.5", "-125", "+100"), quote("2.5", "2.5", "OFF", "+100"), {competitions: [{}]}]) assert.equal(readPrice(bad), null);
// ค่าจาก ou.py ที่ราคาและค่าปรับเดียวกัน
const y = {league: "T1"}; reprice(y, [2.5, 2, 1.74], 7);
assert(Math.abs(y.mu - 2.58664164) < 1e-6 && y.main === 2.5 && y.line === 2.75 && Math.abs(y.lp - 0.40874925) < 1e-6 && Math.abs(y.p - 0.47211636) < 1e-6);
assert.equal(goalsText(2, true), "3+ ลูกได้ · 2 ลูกคืนทุน · 0-1 ลูกเสีย");
assert.equal(goalsText(2.25, true), "3+ ลูกได้ · 2 ลูกเสียครึ่ง · 0-1 ลูกเสีย");
assert.equal(goalsText(3.25, false), "0-2 ลูกได้ · 3 ลูกได้ครึ่ง · 4+ ลูกเสีย");
assert.equal(goalsText(2.5, false), "0-2 ลูกได้ · 3+ ลูกเสีย");
for (const l of [2, 2.25, 2.5]) {  // น้ำที่คุ้มต้องได้ผลคาดหวังศูนย์ ทั้งน้ำดำและน้ำแดง
  const c = overChance(2.6, l, [0, 0, .05]);
  assert(Math.abs(waterValue(2.6, l, c >= .5, String(1 / Math.max(c, 1 - c) - 1))) < 1e-9 && Math.abs(waterValue(2.6, l, c < .5, String(-(1 / Math.max(c, 1 - c) - 1)))) < 1e-9);
}
assert(waterValue(2.6, 2, true, "0.9") > waterValue(2.6, 2, true, "0,8"));
for (const bad of ["0", "1.9", "abc", "0.8x", "-"]) assert.equal(waterValue(2.6, 2, true, bad), null);
const lines251 = [2, 2.25, 2.5, 2.75].map(line => ({line, over: overChance(2.51, line, [])}));
assert.deepEqual(offered("E2", lines251).map(c => c.line), [2.25, 2.5]);  // เว็บไม่มีเส้น 2 ในลีกวัน
assert.deepEqual(offered("E0", lines251).map(c => c.line), [2, 2.25, 2.5]);
console.log("OK");

// เข้ารหัสหน้าแอปและบันทึกก่อนขึ้นเว็บ (รหัสมาจากตัวแปร OU_PASSWORD เท่านั้น ไม่พิมพ์ ไม่บันทึก)
//   node ou_lock.mjs unlock   state.enc -> live.json, backtest.json
//   node ou_lock.mjs lock     live.json, backtest.json -> state.enc และ index.html -> site/index.html
//   node ou_lock.mjs send FILE  (บนคอมเจ้าของ ไม่ใช้รหัส) น้ำจากเว็บ -> site.enc เปิดได้เฉพาะตอนสร้างเว็บ เพราะกุญแจลับอยู่ใน state.enc
//   node ou_lock.mjs check    ตรวจตัวเอง
import assert from "node:assert";
import { createCipheriv, createDecipheriv, generateKeyPairSync, pbkdf2Sync, privateDecrypt, publicEncrypt, randomBytes } from "node:crypto";
import { copyFileSync, existsSync, mkdirSync, readFileSync, statSync, writeFileSync } from "node:fs";
import { deflateSync, inflateSync } from "node:zlib";

const here = new URL("./", import.meta.url), root = new URL("../../", here), out = new URL("work/football/ou/", root), site = new URL("site/", root);
const state = new URL("state.enc", out), NAMES = ["live.json", "backtest.json", "site.key"], sent = new URL("site.enc", out), pub = new URL("site.pub", out);
const key = (password, salt) => pbkdf2Sync(password, salt, 600000, 32, "sha256");  // ต้องตรงกับ ou_lock.html

function seal(data, password) {
  const salt = randomBytes(16), iv = randomBytes(12), c = createCipheriv("aes-256-gcm", key(password, salt), iv);
  return Buffer.concat([salt, iv, c.update(deflateSync(data)), c.final(), c.getAuthTag()]);
}

function unseal(box, password) {
  const d = createDecipheriv("aes-256-gcm", key(password, box.subarray(0, 16)), box.subarray(16, 28), { authTagLength: 16 });
  d.setAuthTag(box.subarray(-16));
  return inflateSync(Buffer.concat([d.update(box.subarray(28, -16)), d.final()]));
}

const newKeys = () => generateKeyPairSync("rsa", { modulusLength: 3072, publicKeyEncoding: { type: "spki", format: "pem" }, privateKeyEncoding: { type: "pkcs8", format: "pem" } });
function sealFor(publicKey, data) {
  const k = randomBytes(32), iv = randomBytes(12), c = createCipheriv("aes-256-gcm", k, iv);
  return Buffer.concat([publicEncrypt({ key: publicKey, oaepHash: "sha256" }, k), iv, c.update(data), c.final(), c.getAuthTag()]);
}
function unsealFor(privateKey, box) {
  const k = privateDecrypt({ key: privateKey, oaepHash: "sha256" }, box.subarray(0, 384)), d = createDecipheriv("aes-256-gcm", k, box.subarray(384, 396), { authTagLength: 16 });
  d.setAuthTag(box.subarray(-16));
  return Buffer.concat([d.update(box.subarray(396, -16)), d.final()]);
}

const action = process.argv[2];
if (action === "check") {
  const box = seal("ทดสอบ", "correct horse");
  assert.equal(unseal(box, "correct horse").toString(), "ทดสอบ");
  assert.throws(() => unseal(box, "wrong"));
  const pair = newKeys(), other = sealFor(pair.publicKey, "ทดสอบ");
  assert.equal(unsealFor(pair.privateKey, other).toString(), "ทดสอบ");
  assert.throws(() => unsealFor(newKeys().privateKey, other));
  console.log("OK");
  process.exit();
}
if (action === "send") {
  const text = readFileSync(process.argv[3], "utf8").replace(/\r?\n/g, "").trim();
  assert(/\d\d:\d\d\|.+~.+\|/.test(text), "ไม่ใช่ข้อมูลน้ำจากเว็บ");
  writeFileSync(sent, sealFor(readFileSync(pub, "utf8"), JSON.stringify({ at: Math.floor(statSync(process.argv[3]).mtimeMs / 1000), text })));
  console.log("เข้ารหัสแล้ว " + text.split("#").length + " แถว");
  process.exit();
}
const password = (process.env.OU_PASSWORD || "").trim();
// ไฟล์ที่เข้ารหัสใครก็โหลดไปเดารหัสได้ รหัสสั้นจึงไม่ปลอดภัย
if (password.length < 12) { console.log("::error::" + (password ? "OU_PASSWORD สั้นกว่า 12 ตัวอักษร" : "ไม่พบ OU_PASSWORD ใน Repository secrets")); process.exit(1); }
if (action === "unlock" && existsSync(state)) {
  let text;
  try { text = unseal(readFileSync(state), password); } catch { console.error("OU_PASSWORD ไม่ตรงกับบันทึกเดิม หยุดก่อนเขียนทับ"); process.exit(1); }
  for (const [name, body] of Object.entries(JSON.parse(text))) writeFileSync(new URL(name, out), body);
  const secret = new URL("site.key", out);
  if (!existsSync(secret)) { const pair = newKeys(); writeFileSync(secret, pair.privateKey); writeFileSync(pub, pair.publicKey); }
  // น้ำเสียหรือกุญแจไม่ตรง ไม่ควรทำให้ทั้งเว็บไม่อัปเดต
  if (existsSync(sent)) try { writeFileSync(new URL("site.json", out), unsealFor(readFileSync(secret, "utf8"), readFileSync(sent))); } catch { console.log("::warning::เปิด site.enc ไม่ได้ ข้ามน้ำจากเว็บ"); }
} else if (action === "lock") {
  writeFileSync(state, seal(JSON.stringify(Object.fromEntries(NAMES.map(n => [n, readFileSync(new URL(n, out), "utf8")]))), password));
  mkdirSync(site, { recursive: true });
  const box = seal(readFileSync(new URL("index.html", out)), password).toString("base64");
  writeFileSync(new URL("index.html", site), readFileSync(new URL("ou_lock.html", here), "utf8").replace("/*BOX*/", box));
  for (const n of ["ou_icon.png", "ou.webmanifest"]) copyFileSync(new URL(n, here), new URL(n, site));
}

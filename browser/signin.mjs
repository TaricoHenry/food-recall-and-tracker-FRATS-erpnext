// FR-089, FR-093, NFR-SEC1, SEC2, SEC3 and SEC5 over the network. Really waits 21 minutes.
import https from "node:https";
import http from "node:http";
import { request } from "playwright-core";
import { finish, go, login, note, open, PASSWORD, press, SITE } from "./lib.mjs";

const url = new URL(SITE), minutes = (n) => new Promise((r) => setTimeout(r, n * 60000));
let address = 0;
/** A visitor from their own address, because five wrong passwords also lock the address they came from. */
const visitor = () => request.newContext({ baseURL: SITE, ignoreHTTPSErrors: true, extraHTTPHeaders: { Accept: "application/json", "X-Forwarded-For": `10.9.${Math.floor(Math.random() * 250)}.${++address}` } });
const signIn = async (who, password = PASSWORD) => {
	const v = await visitor();
	return [v, (await v.post("/api/method/login", { form: { usr: `${who}@fdirt.example`, pwd: password } })).status()];
};

// ---- NFR-SEC5
const plain = await new Promise((ok) => http.get(`http://${url.host}/desk`, (r) => ok(r)).on("error", ok));
note("http is sent to https", plain.statusCode === 307 && plain.headers.location?.startsWith("https://"), plain.headers?.location);
const tls = (version) => new Promise((ok) => https.get(SITE + "/api/method/ping", { minVersion: version, maxVersion: version, rejectUnauthorized: false, ciphers: "DEFAULT@SECLEVEL=0" }, (r) => ok(r.socket.getProtocol())).on("error", () => ok("refused")));
note("TLS 1.2 and 1.3 work", (await tls("TLSv1.2")) === "TLSv1.2" && (await tls("TLSv1.3")) === "TLSv1.3");
note("older TLS is refused", (await tls("TLSv1.1")) === "refused" && (await tls("TLSv1")) === "refused");

// ---- FR-089
const browser = await open();
const stranger = await (await browser.newContext()).newPage();
for (const path of ["/desk", "/desk/stock-board", "/desk/sales-order", "/desk/trace-batch/BATCH-0001", "/desk/query-report/Stock%20by%20Location"]) {
	await stranger.goto(SITE + path);
	await stranger.waitForURL(/login/, { timeout: 8000 }).catch(() => {});
	note(`without signing in, ${path} shows the sign-in page`, /login/.test(stranger.url()));
}
const guest = await visitor();
for (const path of ["/api/resource/Batch", "/api/method/fdirt.api.stock_board", "/api/method/fdirt.recall.trace?batch=BATCH-0001", "/api/method/fdirt.recall.export_report_pdf?report=RPT-0001"]) {
	const r = await guest.get(path);
	note(`without signing in, ${path} is refused`, [401, 403].includes(r.status()), r.status());
}

// ---- FR-093 and NFR-SEC3: every refusal is stored
const [boss] = await signIn("manager");
const stored = async () => (await (await boss.get("/api/method/frappe.client.get_count?doctype=Denied%20Request")).json()).message;
const before = await stored();
let refused = 0, wordy = 0;
for (const who of ["warehouse", "orders", "recall", "executive"]) {
	const [v] = await signIn(who);
	for (const [method, form] of [["services.decide_adjustment", { adjustment: "x", approve: 1 }], ["recall.decide_issue", { issue: "x", decision: "Clear", reason: "x" }], ["services.close_hold", { hold: "x", outcome: "Release", reason: "x" }], ["recall.reverse_recall", { issue: "x" }]]) {
		const r = await v.post(`/api/method/fdirt.${method}`, { form: { ...form, request_id: `s-${Math.random()}` } });
		refused += r.status() === 403;
		wordy += /You are not allowed to/.test(await r.text());
	}
}
note("16 actions outside a role are refused with a reason", refused === 16 && wordy === 16, `${refused} refused, ${wordy} explained`);
note("each one is stored", (await stored()) - before === refused, (await stored()) - before);

// ---- NFR-SEC1 and SEC2, waiting together
const idle = [["stock board", await login(browser, "warehouse"), "/desk/stock-board"], ["dashboard", await login(browser, "recall"), "/desk/recall-dashboard"]];
for (const [, page, path] of idle) await go(page, path);
const busy = await login(browser, "orders");
await go(busy, "/desk/stock-board");
const answers = [];
for (let i = 0; i < 5; i++) answers.push((await signIn("admin", "not-the-password"))[1]);
note("the account locks on the fifth wrong password", (await signIn("admin"))[1] !== 200, answers.join(" "));
console.log("Waiting 21 minutes without touching two of the screens…");
for (let m = 1; m <= 21; m++) {
	await minutes(1);
	if (m % 5 === 0) await busy.evaluate(() => fdirt.get("api.stock_board"));
	if (m === 10) note("it is still locked after 10 minutes", (await signIn("admin"))[1] !== 200);
	if (m === 16) note("it opens again after 15 minutes", (await signIn("admin"))[1] === 200);
}
for (const [name, page] of idle) {
	page.errors.length = 0;
	await press(page, "Flag a batch").catch(() => {});
	const status = await page.evaluate(async () => (await fetch("/api/method/fdirt.api.stock_board", { headers: { Accept: "application/json" } })).status).catch(() => 0);
	await page.goto(SITE + "/desk/stock-board").catch(() => {});
	await page.waitForURL(/login/, { timeout: 10000 }).catch(() => {});
	note(`the ${name} left open for 21 minutes is signed out`, [401, 403].includes(status) && /login/.test(page.url()), `${status} ${page.url()}`);
}
note("the person who kept working is still signed in", await busy.evaluate(async () => (await fetch("/api/method/fdirt.api.stock_board")).status) === 200);
await browser.close();
finish();

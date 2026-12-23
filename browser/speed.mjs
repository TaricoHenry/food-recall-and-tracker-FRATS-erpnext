// NFR-P2 and NFR-P3 as the SRS measures them: one person, in a browser, from the press until the result is on screen.
import { finish, go, login, note, open, press, SITE } from "./lib.mjs";

const data = JSON.parse(process.env.BIG);
const browser = await open(), page = await login(browser, "recall");
const show = (list) => { list.sort((a, b) => a - b); return { p95: list[Math.ceil(list.length * 0.95) - 1], max: list.at(-1), text: `middle ${list[Math.floor(list.length / 2)].toFixed(2)}s, 95th ${list[Math.ceil(list.length * 0.95) - 1].toFixed(2)}s, slowest ${list.at(-1).toFixed(2)}s` }; };

await go(page, "/desk/trace-batch");
const picks = [...data.big, ...data.batches.sort(() => Math.random() - 0.5)].slice(0, 100);
const times = [];
for (const batch of picks) {
	const start = Date.now();
	await page.evaluate((b) => { document.querySelector("#page-trace-batch .fdirt-page").replaceChildren(); frappe.set_route("trace-batch", b); }, batch);
	await page.waitForFunction((b) => { const p = document.querySelector("#page-trace-batch"); return p.innerText.includes(b) && /movement history/i.test(p.querySelector(".fdirt-page").innerText); }, batch, { polling: 20 });
	times.push((Date.now() - start) / 1000);
}
const traces = show(times);
note("100 traces: 95 of 100 under 5 seconds, none over 10 (NFR-P2)", times.length === 100 && traces.p95 < 5 && traces.max < 10, traces.text);

for (const [lines, report] of Object.entries(data.reports)) {
	const exports = [];
	await go(page, "/desk/recall-report/" + report);
	for (let i = 0; i < 5; i++) {
		const start = Date.now();
		const [file] = await Promise.all([page.waitForEvent("download", { timeout: 60000 }), press(page, "Export PDF")]);
		await file.path();
		exports.push((Date.now() - start) / 1000);
	}
	const s = show(exports);
	note(`5 exports of ${lines} lines, each under 10 seconds (NFR-P3)`, s.max < 10, s.text);
}
await browser.close();
finish();

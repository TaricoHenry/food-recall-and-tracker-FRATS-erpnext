// Shared helpers. The checks press the real buttons in Chrome, on the test site.
import { chromium } from "playwright-core";

export const SITE = process.env.SITE_URL, PASSWORD = process.env.DEMO_PASSWORD;
export const GEO = "Georgetown - GFD", LIN = "Linden - GFD";
export const results = [];

export const open = () => chromium.launch({ channel: "chrome", headless: true });

export function note(name, ok, detail = "") {
	results.push([name, ok]);
	console.log(ok ? "ok   " : "FAIL ", name, detail);
}

export function finish() {
	const bad = results.filter((r) => !r[1]);
	console.log(bad.length ? `\n${bad.length} of ${results.length} FAILED` : `\nAll ${results.length} passed.`);
	process.exit(bad.length ? 1 : 0);
}

export async function login(browser, who, mbps = 0) {
	const context = await browser.newContext({ viewport: { width: 1360, height: 900 }, acceptDownloads: true });
	const page = await context.newPage();
	page.setDefaultTimeout(15000);
	page.errors = [];
	page.on("pageerror", (e) => page.errors.push(e.message.slice(0, 200)));
	page.on("response", (r) => r.status() >= 400 && page.errors.push(`${r.status()} ${r.url().replace(SITE, "").slice(0, 140)}`));
	if (mbps) await slow(page, mbps);
	await page.goto(SITE + "/login");
	await page.locator("#login_email").fill(`${who}@fdirt.example`);
	await page.locator("#login_password").fill(PASSWORD);
	await page.locator("#login_password").press("Enter");
	await page.waitForURL(/\/(desk|app)/);
	await settled(page);
	return page;
}

export async function slow(page, mbps) {
	const cdp = await page.context().newCDPSession(page);
	await cdp.send("Network.enable");
	const bytes = (mbps * 1e6) / 8;
	await cdp.send("Network.emulateNetworkConditions", { offline: false, latency: 40, downloadThroughput: bytes, uploadThroughput: bytes });
}

/** The page has loaded and nothing is still being fetched. */
export async function settled(page) {
	await page.waitForFunction(() => window.frappe?.boot && window.fdirt && !frappe.request.ajax_count && document.readyState === "complete");
	await page.waitForTimeout(250);
	await page.waitForFunction(() => !frappe.request.ajax_count);
}

export async function go(page, path) {
	await page.goto(SITE + path, { waitUntil: "domcontentloaded" });
	await settled(page);
	await page.waitForFunction(() => document.querySelector(".fdirt-page, .form-layout, .report-wrapper, .frappe-list, .layout-main"));
	await page.waitForTimeout(300);
}

export const button = (page, text, root = "") => (root ? page.locator(root) : page).getByRole("button", { name: text, exact: true }).locator("visible=true").first();
export const press = (page, text, root) => button(page, text, root).click();

export function row(page, ...texts) {
	let r = page.locator(".fdirt-table tbody tr:visible");
	for (const t of texts) r = r.filter({ hasText: t });
	return r.first();
}
export const pressIn = (r, text) => r.locator("button", { hasText: text }).click();

/** Fill the open dialog, press its button and wait until it closes. Gives back the message shown. */
export async function answer(page, values, before) {
	await page.waitForFunction(() => window.cur_dialog?.display);
	await page.waitForTimeout(300);
	await page.evaluate(async (v) => { for (const k in v) await cur_dialog.set_value(k, v[k]); }, values);
	await page.waitForTimeout(300);
	if (before) await before();
	await page.locator(".modal.show .btn-modal-primary:visible, .modal.show .btn-danger:visible").last().click();
	await page.waitForFunction(() => !window.cur_dialog?.display);
	const said = await page.locator(".es-toast__message").last().innerText({ timeout: 2000 }).catch(() => "");
	await page.evaluate(() => document.querySelectorAll(".es-toast").forEach((x) => x.remove()));
	await settled(page);
	return said.replace(/\s+/g, " ").trim().slice(0, 140);
}

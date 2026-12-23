// Every screen and button, by the people who use them. MBPS=10 RUNS=5 also times each step on a slow line (NFR-P5).
import fs from "node:fs";
import { answer, button, finish, GEO, go, LIN, login, note, open, press, pressIn, row, settled, SITE } from "./lib.mjs";

const MBPS = Number(process.env.MBPS || 0), RUNS = Number(process.env.RUNS || 1), LIMIT = 10;
const browser = await open();
const slowest = {};
let W, M, O, R, L, X, A;

async function step(name, page, act) {
	page.errors.length = 0;
	const start = Date.now();
	try {
		const said = await act();
		const seconds = (Date.now() - start) / 1000;
		slowest[name] = Math.max(slowest[name] || 0, seconds);
		note(name, !page.errors.length && said !== false && (!MBPS || seconds < LIMIT), `${seconds.toFixed(1)}s ${typeof said === "string" ? said : ""} ${page.errors.join(" | ")}`);
	} catch (e) {
		note(name, false, e.message.split("\n")[0].slice(0, 300) + " " + page.errors.join(" | "));
		fs.mkdirSync("shots", { recursive: true });
		await page.screenshot({ path: `shots/${name.replace(/\W+/g, "-")}.png` }).catch(() => {});
		await page.reload().catch(() => {});
		await settled(page).catch(() => {});
	}
}

const download = async (page, start) => {
	const [d] = await Promise.all([page.waitForEvent("download"), start()]);
	const path = await d.path();
	return { name: d.suggestedFilename(), data: fs.readFileSync(path) };
};

async function run() {
	const code = "00" + Date.now().toString().slice(-7);
	let batch, order;
	await step("receive a delivery", W, async () => {
		await go(W, "/desk/stock-board");
		await press(W, "Record a delivery");
		const supplier = await W.evaluate(async () => (await frappe.db.get_value("Supplier", { supplier_name: "East Coast Supplies" }, "name")).message.name);
		return answer(W, { supplier, item: "MLK-005", supplier_batch_code: code, delivery_reference: "UI-" + code, warehouse: GEO, qty: 40, expected_qty: 42, expiry_date: "2027-01-05" });
	});
	batch = await W.evaluate(async (c) => (await fdirt.get("api.stock_board", { text: c })).rows[0].batch, code);
	await step("a missing field is named and nothing closes", W, async () => {
		await press(W, "Record a delivery");
		await W.waitForFunction(() => cur_dialog?.display);
		await W.locator(".modal.show .btn-modal-primary:visible").last().click();
		await W.waitForTimeout(500);
		const text = (await W.locator(".modal.show").allInnerTexts()).join(" ");
		await W.reload();
		await settled(W);
		return /Missing/.test(text) && /Supplier/.test(text);
	});
	await step("stock totals by location and product", W, async () => {
		await go(W, "/desk/stock-board");
		const text = await W.locator(".fdirt-page").innerText();
		return /Totals by location and product/i.test(text) && /Stock by batch/i.test(text) && text.includes(batch);
	});
	await step("send a transfer", W, async () => { await pressIn(row(W, batch, "Georgetown"), "Transfer"); return answer(W, { to_warehouse: LIN, qty: 10 }); });
	await step("confirm arrival, two short", L, async () => { await go(L, "/desk/stock-board"); await pressIn(row(L, batch, "Georgetown", "Linden"), "Confirm arrival"); return answer(L, { qty: "8" }); });
	await step("resolve the difference", M, async () => { await go(M, "/desk/recall-dashboard"); await pressIn(row(M, batch, "Resolve"), "Resolve"); return answer(M, { resolution: "Damaged", reason: "Crushed" }); });
	await step("ask for an adjustment", W, async () => { await go(W, "/desk/stock-board"); await pressIn(row(W, batch, "Georgetown"), "Adjust"); return answer(W, { qty_change: -1, reason: "Recount" }); });
	await step("approve the adjustment", M, async () => { await go(M, "/desk/recall-dashboard"); await pressIn(row(M, batch, "Recount"), "Approve"); return answer(M, {}); });
	await step("withhold damaged stock", W, async () => { await go(W, "/desk/stock-board"); await pressIn(row(W, batch, "Georgetown"), "Withhold"); return answer(W, { hold_type: "Damaged", qty: "2", reason: "Dents" }); });
	await step("release with evidence", M, async () => { await go(M, "/desk/stock-board"); await pressIn(row(M, batch, "Dents"), "Decide"); return answer(M, { outcome: "Release", reason: "Cosmetic", evidence: "Photo" }); });

	await step("write and confirm an order", O, async () => {
		await go(O, "/desk/sales-order/new");
		await O.waitForFunction(() => window.cur_frm?.doc.items?.length);
		await O.evaluate(async (place) => {
			await cur_frm.set_value("customer", (await frappe.db.get_value("Customer", { customer_name: "XYZ Store" }, "name")).message.name);
			await cur_frm.set_value("set_warehouse", place);
			await cur_frm.set_value("delivery_date", frappe.datetime.add_days(frappe.datetime.get_today(), 3));
			await frappe.model.set_value(cur_frm.doc.items[0].doctype, cur_frm.doc.items[0].name, "item_code", "MLK-005");
		}, GEO);
		await settled(O);
		await O.evaluate(() => frappe.model.set_value(cur_frm.doc.items[0].doctype, cur_frm.doc.items[0].name, "qty", 12));
		await press(O, "Save");
		await O.waitForFunction(() => !cur_frm.is_new());
		await settled(O);
		await press(O, "Submit");
		await O.waitForTimeout(400);
		await press(O, "Yes", ".modal.show");
		await O.waitForFunction(() => cur_frm.doc.docstatus === 1);
		await settled(O);
		order = await O.evaluate(() => cur_frm.doc.name);
		return `${order} ${await O.evaluate(() => cur_frm.doc.fdirt_status)}`;
	});
	await step("dispatch part of it, choosing the batch", O, async () => {
		await press(O, "Dispatch");
		return answer(O, {}, async () => {
			await O.locator(`.fdirt-qty[data-batch="${batch}"]`).waitFor();
			for (const box of await O.locator(".fdirt-qty:visible").all()) await box.fill("");
			await O.locator(`.fdirt-qty[data-batch="${batch}"]`).fill("5");
		});
	});
	await step("lower the quantity", O, async () => { await go(O, "/desk/sales-order/" + order); await press(O, "Change quantity"); return answer(O, { qty: 9 }); });
	await step("record a return", O, async () => { await go(O, "/desk/sales-order/" + order); await press(O, "Record return"); return answer(O, { reason: "Late" }, () => O.locator(".fdirt-qty:visible").first().fill("1")); });
	await step("flag the batch, and the other screens hear of it", W, async () => {
		await go(M, "/desk/recall-dashboard");
		const live = await M.evaluate(() => frappe.realtime?.socket?.connected);
		await go(W, "/desk/recall-dashboard");
		await press(W, "Flag a batch");
		const said = await answer(W, { batch, warehouse: GEO, reason: "Odd smell" });
		await M.locator(".fdirt-page").getByText("Odd smell").first().waitFor({ timeout: 8000 });
		if (!live) throw new Error("The live connection is not open");
		return said;
	});
	await step("the order asks for other stock and gets it", O, async () => {
		await go(O, "/desk/sales-order/" + order);
		await press(O, "Reallocate");
		await settled(O);
		return O.evaluate(async (n) => !(await frappe.db.get_value("Sales Order", n, "fdirt_reallocate")).message.fdirt_reallocate, order);
	});
	await step("the dispatch window shows why the batch is blocked", O, async () => {
		await go(O, "/desk/sales-order/" + order);
		await press(O, "Dispatch");
		await O.waitForFunction(() => cur_dialog?.display);
		await O.locator(".modal.show .fdirt-table").first().waitFor();
		const text = (await O.locator(".modal.show .fdirt-table").allInnerTexts()).join(" ");
		await O.keyboard.press("Escape");
		return text.includes(batch) && /on hold/i.test(text);
	});
	await step("clearing asks for evidence", M, async () => {
		await go(M, "/desk/trace-batch/" + batch);
		await press(M, "Decide");
		await M.waitForFunction(() => cur_dialog?.display);
		await M.evaluate(async () => { await cur_dialog.set_value("decision", "Clear"); await cur_dialog.set_value("reason", "Fine"); });
		await M.waitForTimeout(300);
		await M.locator(".modal.show .btn-modal-primary:visible").last().click();
		await M.waitForTimeout(500);
		const text = (await M.locator(".modal.show").allInnerTexts()).join(" ");
		return /Missing/.test(text) && /Evidence that it is safe/.test(text);
	});
	await step("confirm the recall", M, async () => { await go(M, "/desk/trace-batch/" + batch); await press(M, "Decide"); return answer(M, { decision: "Confirm Recall", reason: "Lab" }); });
	await step("search, trace and add a note", R, async () => {
		await go(R, "/desk/trace-batch");
		await R.locator(".fdirt-page input:visible, .page-form input:visible").first().fill(code);
		await R.keyboard.press("Enter");
		await R.getByText(batch).first().waitFor();
		await go(R, "/desk/trace-batch/" + batch);
		await press(R, "Add note");
		return answer(R, { note: "Called the supplier" });
	});
	await step("make the recall report", R, async () => {
		await press(R, "Make recall report");
		await R.waitForFunction(() => window.cur_frm?.doctype === "Recall Report" && document.querySelector(".fdirt-report"));
		await settled(R);
		return (await R.locator(".fdirt-report").innerText()).includes("Called the supplier");
	});
	await step("add a note to the draft", R, async () => {
		await press(R, "Add note");
		await answer(R, { note: "Shop was phoned" });
		await R.locator(".fdirt-report").getByText("Shop was phoned").first().waitFor();
	});
	await step("confirm the report", R, async () => { await press(R, "Confirm report"); await R.waitForFunction(() => cur_frm.doc.status === "Confirmed"); await settled(R); });
	await step("export the PDF", R, async () => { const f = await download(R, () => press(R, "Export PDF")); return f.data.subarray(0, 4).toString() === "%PDF" && f.name; });
	await step("a failed export says so, and trying again works", R, async () => {
		await R.route(/export_report_pdf/, (r) => r.abort());
		await press(R, "Export PDF");
		await R.locator(".modal.show").last().waitFor();
		const text = await R.locator(".modal.show").last().innerText();
		await R.unroute(/export_report_pdf/);
		await R.locator(".modal.show .btn-modal-close:visible, .modal.show .close:visible").last().click();
		await R.waitForTimeout(500);
		const f = await download(R, () => press(R, "Export PDF"));
		return /could not|failed|try again/i.test(text) && f.data.length > 5000;
	});
	await step("reverse the recall", M, async () => { await go(M, "/desk/trace-batch/" + batch); await press(M, "Reverse recall"); return answer(M, { review: "Counted", reason: "Clean" }); });
	await step("the executive can look but has no buttons that change stock", X, async () => {
		await go(X, "/desk/recall-dashboard");
		const names = (await X.locator(".fdirt-page button:visible, .page-head button:visible").allInnerTexts()).join(" ");
		return !/Flag|Approve|Resolve|Decide|Record/.test(names);
	});
	await step("warehouse staff see no customer names", W, async () => {
		await go(W, "/desk/recall-dashboard");
		const a = await W.locator(".fdirt-page").innerText();
		await go(W, "/desk/trace-batch/" + batch);
		return !/Supermarket|XYZ|Daily Needs|Grocery/.test(a + (await W.locator(".fdirt-page").innerText()));
	});
	await step("create and change a product, a supplier and a customer", M, async () => {
		for (const [type, values, field] of [["Item", { item_code: "UI-" + code, item_name: "Screen test", stock_uom: "Case" }, "item_name"], ["Supplier", { supplier_name: "Screen " + code }, "supplier_name"], ["Customer", { customer_name: "Screen " + code }, "customer_name"]]) {
			await go(M, `/desk/${type.toLowerCase()}/new`);
			await M.waitForFunction((t) => window.cur_frm?.doctype === t, type);
			await M.evaluate(async (v) => { for (const k in v) await cur_frm.set_value(k, v[k]); }, values);
			await press(M, "Save");
			await M.waitForFunction(() => !cur_frm.is_new());
			await settled(M);
			await M.evaluate((f) => cur_frm.set_value(f, "Changed on screen"), field);
			await press(M, "Save");
			await M.waitForFunction(() => !cur_frm.is_dirty());
			await settled(M);
		}
	});
	const reports = await M.evaluate(async () => (await frappe.db.get_list("Report", { filters: { module: "FDIRT" }, limit: 50 })).map((r) => r.name).sort());
	note("there are 12 reports", reports.length === 12, reports.length);
	for (const name of reports) {
		await step(`report: ${name}`, M, async () => {
			await go(M, "/desk/query-report/" + encodeURIComponent(name));
			await M.waitForFunction(() => frappe.query_report?.data);
			await settled(M);
			const text = await M.locator(".layout-main").first().innerText();
			for (const kind of ["CSV", "Excel"]) {
				const got = await M.evaluate(async ([n, f]) => {
					const q = frappe.query_report;
					const body = new URLSearchParams({ report_name: n, file_format_type: f, filters: JSON.stringify(q.get_filter_values()), visible_idx: "[]", csv_delimiter: ",", csv_quoting: 2, csv_decimal_sep: ".", include_indentation: 0, include_filters: 1, export_in_background: 0 });
					const r = await fetch("/api/method/frappe.desk.query_report.export_query", { method: "POST", headers: { "X-Frappe-CSRF-Token": frappe.csrf_token }, body });
					const b = new Uint8Array(await r.arrayBuffer());
					return [r.status, String.fromCharCode(...b.slice(0, 400))];
				}, [name, kind]);
				if (got[0] !== 200 || (kind === "CSV" ? !got[1].includes("Made by") : !got[1].startsWith("PK"))) throw new Error(`${kind}: ${got[0]} ${got[1].slice(0, 120)}`);
			}
			return /Showing/.test(text);
		});
	}
	await step("export a report from its menu", M, async () => {
		await M.locator(".page-head .menu-btn-group button:visible").first().click();
		await M.locator(".dropdown-menu:visible, [role=menu]:visible").getByText("Export", { exact: true }).locator("visible=true").first().click();
		await M.waitForFunction(() => cur_dialog?.display);
		const f = await download(M, () => M.locator(".modal.show .btn-modal-primary:visible").last().click());
		return f.data.length > 100 && f.name;
	});
	await step("the administrator adds a person and gives them a role at one location", A, async () => {
		const email = `new${code}@fdirt.example`;
		for (const [path, type, values] of [["user", "User", { email, first_name: "New", send_welcome_email: 0 }], ["location-assignment", "Location Assignment", { user: email, role: "GFD Warehouse Staff", all_locations: 0, warehouse: LIN }]]) {
			await go(A, `/desk/${path}/new`);
			await A.waitForFunction((t) => window.cur_frm?.doctype === t, type);
			await A.evaluate(async (v) => { for (const k in v) await cur_frm.set_value(k, v[k]); }, values);
			await press(A, "Save");
			await A.waitForFunction(() => !cur_frm.is_new());
			await settled(A);
		}
		return A.evaluate(() => `${cur_frm.doc.role} at ${cur_frm.doc.warehouse}`);
	});

}

for (let i = 1; i <= RUNS; i++) {
	if (RUNS > 1) console.log(`\nRun ${i} of ${RUNS} at ${MBPS || "full"} Mbps`);
	const start = Date.now();
	const people = {};
	for (const who of ["warehouse", "manager", "orders", "recall", "linden", "executive", "admin"]) {
		const t = Date.now();
		people[who] = await login(browser, who, MBPS);
		note(`sign in as ${who}`, !MBPS || Date.now() - t < LIMIT * 1000, `${((Date.now() - t) / 1000).toFixed(1)}s`);
	}
	({ warehouse: W, manager: M, orders: O, recall: R, linden: L, executive: X, admin: A } = people);
	await run();
	for (const p of Object.values(people)) await p.context().close();
	console.log(`(${Math.round((Date.now() - start) / 1000)}s)`);
}
if (MBPS) console.log("\nSlowest steps:", Object.entries(slowest).sort((a, b) => b[1] - a[1]).slice(0, 5).map(([n, s]) => `${n} ${s.toFixed(1)}s`).join(", "));
await browser.close();
finish();

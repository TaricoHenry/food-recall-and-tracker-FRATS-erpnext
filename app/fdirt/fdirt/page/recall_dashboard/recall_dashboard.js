frappe.pages["recall-dashboard"].on_page_load = (wrapper) => {
	const page = fdirt.page(wrapper, __("Food Recall Tracker"));
	wrapper.fdirt_refresh = () => fdirt.get("api.dashboard").then((d) => draw(page, d, wrapper.fdirt_refresh));
	if (fdirt.can("flag")) page.set_primary_action(__("Flag a batch"), () => fdirt.flag({}, wrapper.fdirt_refresh));
	if (fdirt.can("receive")) page.add_inner_button(__("Record a delivery"), () => fdirt.receive(wrapper.fdirt_refresh));
	if (fdirt.can("order")) page.add_inner_button(__("New order"), () => frappe.new_doc("Sales Order"));
};
frappe.pages["recall-dashboard"].on_page_show = (wrapper) => wrapper.fdirt_refresh();

function draw(page, d, refresh) {
	const { esc, num, date, status, table, section, button, link, trace_link } = fdirt;
	const can = d.can;
	const product = (r) => `${esc(r.item_name)}<div>${can.trace ? trace_link(r.batch) : esc(r.batch)}</div>`;
	const batch = (r) => (can.trace ? trace_link(r.batch) : esc(r.batch));
	const parts = [];
	const add = (title, rows, columns, empty) => (rows.length || empty) && parts.push(section(title, table(columns, rows, empty), rows.length));

	add(__("Held and recalled batches"), d.issues, [
		[__("Batch"), product],
		[__("Status"), (r) => status(r.status) + (r.hold_status === "Pending Attention" && r.status === "Suspected" ? `<div>${__("The hold failed at a location")}</div>` : "")],
		[__("Found at"), (r) => esc(r.location)],
		[__("Reason"), (r) => esc(r.reason)],
		[__("Flagged"), (r) => date(r.raised_on)],
		["", (r, i) => (can.decide_recall && r.status !== "Confirmed Recall" ? button(__("Decide"), "decide", i) : "")],
	], __("No batch is on hold or recalled."));

	const order_link = (r) => (can.trace && frappe.model.can_read("Sales Order") ? link("Sales Order", r.order) : esc(r.order));
	add(__("Orders that need other stock"), d.needs, [
		[__("Order"), (r) => `${order_link(r)}${frappe.model.can_read("Customer") ? `<div>${esc(r.customer)}</div>` : ""}`],
		[__("Product"), (r) => `${esc(r.item_name)}<div class="text-muted">${esc(r.location)}</div>`],
		[__("Due"), (r) => date(r.delivery_date)],
		[__("Outstanding"), (r) => num(r.outstanding), "n"],
		[__("Secured"), (r) => num(r.secured), "n"],
		[__("Short"), (r) => num(r.short), "n"],
		[__("Why"), (r) => esc(r.reason)],
		["", (r, i) => (can.order ? button(__("Reallocate"), "reallocate", i) : "")],
	], __("Every open order has stock behind it."));

	add(__("Batches missing an expiry date"), d.corrections, [
		[__("Batch"), product],
		[__("Supplier"), (r) => esc(r.supplier_name)],
		[__("Received"), (r) => date(r.received)],
		["", (r, i) => (can.correct_dates ? button(__("Correct dates"), "dates", i) : "")],
	]);
	add(__("Adjustments waiting for approval"), d.adjustments, [
		[__("Batch"), batch],
		[__("Location"), (r) => esc(r.location)],
		[__("Change"), (r) => `${r.qty_change > 0 ? "+" : ""}${num(r.qty_change)}`, "n"],
		[__("Reason"), (r) => esc(r.reason)],
		["", (r, i) => (can.approve_adjustment ? button(__("Approve"), "approve", i) + button(__("Reject"), "reject", i) : "")],
	]);
	add(__("Transfer differences to resolve"), d.discrepancies, [
		[__("Batch"), batch],
		[__("Going to"), (r) => esc(r.location)],
		[__("Sent"), (r) => num(r.qty_sent), "n"],
		[__("Missing"), (r) => num(r.qty_missing), "n"],
		["", (r, i) => (can.resolve_discrepancy ? button(__("Resolve"), "resolve", i) : "")],
	]);
	add(__("Transfers on the way"), d.transfers.filter((t) => !t.discrepancy), [
		[__("Batch"), product],
		[__("From"), (r) => esc(r.origin)],
		[__("To"), (r) => esc(r.destination)],
		[__("In transit"), (r) => `${num(r.remaining)} ${esc(r.stock_uom)}`, "n"],
		["", (r) => (can.confirm_transfer ? button(__("Confirm arrival"), "arrive", r.name) : "")],
	]);
	add(__("Expired, or expiring within 30 days"), d.expiring, [
		[__("Batch"), product],
		[__("Expiry date"), (r) => date(r.expiry_date)],
		[__("Status"), (r) => status(r.status)],
		[__("On hand"), (r) => `${num(r.on_hand)} ${esc(r.uom)}`, "n"],
	]);
	add(__("Locations"), d.locations, [
		[__("Location"), (r) => esc(r.location)],
		[__("Batches in stock"), (r) => r.batches, "n"],
		[__("With stock to sell"), (r) => r.available, "n"],
		[__("With stock withheld"), (r) => r.held, "n"],
	], __("No stock has been received yet."));

	page.body_el.html(parts.join(""));
	fdirt.wire(page.body_el, {
		decide: (i) => fdirt.decide(d.issues[i], refresh),
		reallocate: (i) => fdirt.reallocate(d.needs[i].order, refresh),
		dates: (i) => fdirt.correct_dates(d.corrections[i], refresh),
		approve: (i) => fdirt.decide_adjustment(d.adjustments[i], true, refresh),
		reject: (i) => fdirt.decide_adjustment(d.adjustments[i], false, refresh),
		resolve: (i) => fdirt.resolve(d.discrepancies[i], refresh),
		arrive: (name) => fdirt.confirm_transfer(d.transfers.find((t) => t.name === name), refresh),
	});
}

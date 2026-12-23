// Shared by every Food Recall Tracker screen: tables, status labels and the action dialogs.
frappe.provide("fdirt");

(function () {
	const esc = (v) => frappe.utils.escape_html(v == null ? "" : String(v));
	fdirt.esc = esc;
	fdirt.num = (v) => String(Math.round((parseFloat(v) || 0) * 1000) / 1000);
	fdirt.date = (v) => (v ? frappe.datetime.str_to_user(String(v).slice(0, 10)) : "");
	fdirt.time = (v) => (v ? frappe.datetime.str_to_user(String(v).slice(0, 19)) : "");
	fdirt.can = (action) => !!((frappe.boot.fdirt || {}).can || {})[action];

	const TONE = { Available: "green", "In Transit": "blue", Expired: "red", Recalled: "red", "Confirmed Recall": "red", Fully: "green", Draft: "gray", Cancelled: "gray", Cleared: "gray", Reversed: "gray" };
	fdirt.status = (s) => `<span class="indicator-pill ${TONE[s] || TONE[String(s).split(" ")[0]] || "orange"} no-indicator-dot">${esc(__(s))}</span>`;
	fdirt.cap = (s) => (s ? esc(String(s)[0].toUpperCase() + String(s).slice(1)) : "");
	fdirt.link = (doctype, name, text) => `<a href="${frappe.utils.get_form_link(doctype, name)}">${esc(text || name)}</a>`;
	fdirt.trace_link = (batch, text) => `<a href="/desk/trace-batch/${encodeURIComponent(batch)}">${esc(text || batch)}</a>`;

	// columns: [heading, row => html, "n" for numbers]
	fdirt.table = (columns, rows, empty) => {
		if (!rows.length) return `<p class="fdirt-empty">${esc(empty || __("Nothing here."))}</p>`;
		const cls = (c) => (c[2] === "n" ? ' class="n"' : "");
		return `<div class="fdirt-scroll"><table class="fdirt-table"><thead><tr>${columns.map((c) => `<th${cls(c)}>${esc(c[0])}</th>`).join("")}</tr></thead>
			<tbody>${rows.map((r, i) => `<tr>${columns.map((c) => `<td${cls(c)}>${c[1](r, i) ?? ""}</td>`).join("")}</tr>`).join("")}</tbody></table></div>`;
	};
	fdirt.section = (title, body, count) => `<section class="fdirt-section"><h3>${esc(title)}${count ? ` <span class="fdirt-count">${count}</span>` : ""}</h3>${body}</section>`;

	// Buttons in tables: fdirt.button("Confirm", "confirm", index) + fdirt.wire(root, {confirm: i => ...})
	fdirt.button = (label, act, key) => `<button class="btn btn-default btn-xs" data-act="${esc(act)}" data-key="${esc(key)}">${esc(label)}</button>`;
	fdirt.wire = (root, acts) => {
		$(root).off("click.fdirt").on("click.fdirt", "[data-act]", function () {
			const fn = acts[this.dataset.act];
			if (fn) fn(this.dataset.key);
		});
	};

	fdirt.get = (method, args) => frappe.call({ method: `fdirt.${method}`, type: "GET", args }).then((r) => r.message);

	// ---------------------------------------------------------------- dialogs
	fdirt.request_id = () => (window.crypto && crypto.randomUUID ? crypto.randomUUID() : `${Date.now()}-${frappe.utils.get_random(20)}`);
	fdirt.places = (all) => ((frappe.boot.fdirt || {}).locations || []).filter((p) => all || p.mine).map((p) => ({ value: p.value, label: p.label }));
	const place = (fieldname, label, all, extra) => ({ fieldtype: "Select", fieldname, label, reqd: 1, options: [{ value: "", label: "" }, ...fdirt.places(all)], ...extra });
	const text = (fieldname, label, extra) => ({ fieldtype: "Small Text", fieldname, label, reqd: 1, ...extra });
	const batch = (extra) => ({ fieldtype: "Link", options: "Batch", fieldname: "batch", label: __("Batch"), reqd: 1, ...extra });

	/** One dialog, one request ID: pressing the button twice can't record the work twice. */
	fdirt.ask = ({ title, intro, fields, method, label, args, done, danger, collect, size }) => {
		const request_id = fdirt.request_id();
		const d = new frappe.ui.Dialog({
			title,
			size,
			fields: [...(intro ? [{ fieldtype: "HTML", fieldname: "intro", options: `<p class="fdirt-intro">${intro}</p>` }] : []), ...fields],
			primary_action_label: label,
			primary_action(values) {
				const extra = collect ? collect(d) : {};
				if (extra === false) return;
				d.disable_primary_action();
				frappe
					.call({ method: `fdirt.${method}`, args: { ...values, ...args, ...extra, request_id }, freeze: true })
					.then((r) => {
						d.hide();
						const m = r.message || {};
						frappe.show_alert({ message: esc(m.message || __("Saved.")), indicator: m.duplicate ? "orange" : "green" }, 9);
						done && done(m);
					})
					.always(() => d.enable_primary_action());
			},
		});
		if (danger) d.get_primary_btn().removeClass("btn-primary").addClass("btn-danger");
		d.show();
		return d;
	};
	const fixed = (value) => (value ? { default: value, read_only: 1 } : {});

	fdirt.receive = (done, given = {}) => {
		const d = fdirt.ask({
			title: __("Record a delivery"),
			label: __("Record delivery"),
			method: "services.receive_delivery",
			size: "large",
			done,
			fields: [
				{ fieldtype: "Link", options: "Supplier", fieldname: "supplier", label: __("Supplier"), reqd: 1, get_query: () => ({ filters: { disabled: 0 } }) },
				{ fieldtype: "Link", options: "Item", fieldname: "item", label: __("Product"), reqd: 1, default: given.item, get_query: () => ({ filters: { disabled: 0 } }), onchange: () => unit() },
				{ fieldtype: "Data", fieldname: "supplier_batch_code", label: __("Supplier batch code"), reqd: 1, description: __("Exactly as printed, with any leading zeros.") },
				{ fieldtype: "Data", fieldname: "delivery_reference", label: __("Delivery reference"), reqd: 1 },
				place("warehouse", __("Location"), false, { default: given.warehouse }),
				{ fieldtype: "Column Break" },
				{ fieldtype: "Date", fieldname: "received_date", label: __("Received date"), reqd: 1, default: frappe.datetime.get_today() },
				{ fieldtype: "Float", fieldname: "qty", label: __("Quantity received"), reqd: 1, precision: 3 },
				{ fieldtype: "Float", fieldname: "expected_qty", label: __("Quantity expected"), precision: 3, description: __("Only if it differs.") },
				{ fieldtype: "Data", fieldname: "uom", label: __("Unit"), reqd: 1, read_only: 1 },
				{ fieldtype: "Date", fieldname: "expiry_date", label: __("Expiry date") },
				{ fieldtype: "Date", fieldname: "best_before", label: __("Best-before date") },
				{ fieldtype: "Section Break" },
				text("notes", __("Notes"), { reqd: 0 }),
			],
			collect: (dlg) => (dlg.get_value("expected_qty") ? {} : { expected_qty: "" }),
		});
		const unit = () => {
			const item = d && d.get_value("item");
			if (!item) return;
			fdirt.get("api.product", { item }).then((p) => {
				if (!p) return;
				d.set_value("uom", p.stock_uom);
				d.set_df_property("expiry_date", "description", p.fdirt_expiry_required ? __("Required. Without it the batch is held.") : __("Not required for this product."));
			});
		};
		if (given.item) unit();
	};

	fdirt.transfer = (row, done) =>
		fdirt.ask({
			title: __("Transfer stock"),
			label: __("Send transfer"),
			method: "services.send_transfer",
			done,
			intro: row.batch ? __("{0} can be moved from {1}.", [`${fdirt.num(row.status === "Available" ? row.available : row.on_hand)} ${esc(row.stock_uom)}`, esc(row.location)]) : "",
			fields: [
				batch(fixed(row.batch)),
				place("from_warehouse", __("From"), false, fixed(row.warehouse)),
				place("to_warehouse", __("To"), true),
				{ fieldtype: "Float", fieldname: "qty", label: __("Quantity"), reqd: 1, precision: 3 },
				text("reason", __("Reason"), { reqd: row.status === "On Hold" ? 1 : 0, description: __("Needed when a manager moves held stock.") }),
			],
		});

	fdirt.confirm_transfer = (t, done) =>
		fdirt.ask({
			title: __("Confirm arrival at {0}", [t.destination]),
			label: __("Confirm arrival"),
			method: "services.confirm_transfer",
			args: { transfer: t.name },
			done,
			intro: __("{0} {1} of {2} ({3}) left {4}. Enter what arrived. If some is missing, a manager will resolve the rest.", [fdirt.num(t.remaining), esc(t.stock_uom), esc(t.item_name), esc(t.batch), esc(t.origin)]),
			// Data, not Float: an empty box must not be read as "nothing arrived".
			fields: [{ fieldtype: "Data", fieldname: "qty", label: __("Quantity received"), reqd: 1, default: fdirt.num(t.remaining) }],
		});

	fdirt.resolve = (d, done) =>
		fdirt.ask({
			title: __("Resolve {0}", [d.name]),
			label: __("Resolve difference"),
			method: "services.resolve_discrepancy",
			args: { discrepancy: d.name },
			done,
			intro: __("{0} of batch {1} did not arrive at {2}.", [fdirt.num(d.qty_missing), esc(d.batch), esc(d.location)]),
			fields: [
				{ fieldtype: "Select", fieldname: "resolution", label: __("What happened"), reqd: 1, options: ["", "Arrived Late", "Returned to Source", "Damaged", "Lost"] },
				text("reason", __("Reason")),
			],
		});

	fdirt.adjust = (row, done) =>
		fdirt.ask({
			title: __("Request a stock adjustment"),
			label: __("Send for approval"),
			method: "services.request_adjustment",
			done,
			intro: __("Stock changes only after a manager approves."),
			fields: [
				batch(fixed(row.batch)),
				place("warehouse", __("Location"), false, fixed(row.warehouse)),
				{ fieldtype: "Float", fieldname: "qty_change", label: __("Change"), reqd: 1, precision: 3, description: __("Use a minus sign to take stock off, for example -3.") },
				text("reason", __("Reason")),
			],
		});

	fdirt.decide_adjustment = (a, approve, done) =>
		fdirt.ask({
			title: approve ? __("Approve {0}", [a.name]) : __("Reject {0}", [a.name]),
			label: approve ? __("Approve change") : __("Reject change"),
			method: "services.decide_adjustment",
			args: { adjustment: a.name, approve: approve ? 1 : 0 },
			done,
			intro: __("{0} for batch {1} at {2}. Reason given: {3}", [`${a.qty_change > 0 ? "+" : ""}${fdirt.num(a.qty_change)}`, esc(a.batch), esc(a.location), esc(a.reason)]),
			fields: [text("note", __("Note"), { reqd: approve ? 0 : 1 })],
		});

	fdirt.withhold = (row, done) =>
		fdirt.ask({
			title: __("Withhold stock at one location"),
			label: __("Withhold stock"),
			method: "services.hold_stock",
			done,
			intro: __("Use this for damaged or quarantined stock. If the whole batch may be unsafe, flag the batch instead."),
			fields: [
				batch(fixed(row.batch)),
				place("warehouse", __("Location"), false, fixed(row.warehouse)),
				{ fieldtype: "Select", fieldname: "hold_type", label: __("Why"), reqd: 1, options: ["", "Damaged", "Quarantined", "Unsafe", "Under Investigation"] },
				{ fieldtype: "Data", fieldname: "qty", label: __("Quantity"), description: __("Leave empty to withhold all of it.") },
				text("reason", __("Reason")),
			],
		});

	fdirt.close_hold = (h, done) =>
		fdirt.ask({
			title: __("Decide on {0}", [h.name]),
			label: __("Save decision"),
			method: "services.close_hold",
			args: { hold: h.name },
			done,
			intro: __("{0} of batch {1} at {2}: {3}", [h.whole_location ? __("All stock") : fdirt.num(h.qty), esc(h.batch), esc(h.location), esc(h.reason)]),
			fields: [
				{ fieldtype: "Select", fieldname: "outcome", label: __("Outcome"), reqd: 1, options: ["", "Release", "Dispose", "Return to Supplier"] },
				text("reason", __("Reason")),
				text("evidence", __("Evidence"), { description: __("For example a lab result, photo or inspection reference.") }),
			],
		});

	fdirt.remove = (row, done) =>
		fdirt.ask({
			title: __("Remove blocked stock"),
			label: __("Remove stock"),
			method: "services.remove_stock",
			danger: 1,
			done,
			intro: __("{0} {1} of {2} at {3} is {4}. This takes it out of stock for good; the history stays.", [fdirt.num(row.on_hand), esc(row.stock_uom), esc(row.batch), esc(row.location), esc(row.status)]),
			fields: [
				batch(fixed(row.batch)),
				place("warehouse", __("Location"), true, fixed(row.warehouse)),
				{ fieldtype: "Float", fieldname: "qty", label: __("Quantity"), reqd: 1, precision: 3, default: row.on_hand },
				{ fieldtype: "Select", fieldname: "outcome", label: __("Outcome"), reqd: 1, options: ["", "Dispose", "Return to Supplier"] },
				text("reason", __("Reason")),
			],
		});

	fdirt.flag = (row, done) =>
		fdirt.ask({
			title: __("Flag a suspected batch"),
			label: __("Flag and hold batch"),
			method: "recall.flag_batch",
			danger: 1,
			done,
			intro: __("The batch is held at every location straight away, until a manager reviews it."),
			fields: [batch(fixed(row.batch)), place("warehouse", __("Where the problem was found"), true, { default: row.warehouse }), text("reason", __("Reason"))],
		});

	fdirt.decide = (issue, done) =>
		fdirt.ask({
			title: __("Decide on {0}", [issue.name]),
			label: __("Save decision"),
			method: "recall.decide_issue",
			args: { issue: issue.name },
			done,
			intro: __("Batch {0}. Reason given: {1}", [esc(issue.batch), esc(issue.reason)]),
			fields: [
				{ fieldtype: "Select", fieldname: "decision", label: __("Decision"), reqd: 1, options: [{ value: "", label: "" }, { value: "Confirm Recall", label: __("Confirm the recall") }, { value: "Clear", label: __("Clear the batch") }] },
				place("warehouse", __("Where you decided"), true, { reqd: 0 }),
				text("reason", __("Reason")),
				text("evidence", __("Evidence that it is safe"), { reqd: 0, depends_on: "eval:doc.decision=='Clear'", mandatory_depends_on: "eval:doc.decision=='Clear'", description: __("For example a lab result, photo or inspection reference.") }),
			],
		});

	fdirt.reverse = (issue, done) =>
		fdirt.ask({
			title: __("Reverse recall {0}", [issue.name]),
			label: __("Reverse recall"),
			method: "recall.reverse_recall",
			danger: 1,
			args: { issue: issue.name },
			done,
			intro: __("The original recall stays in the history. The batch can be sold again if nothing else blocks it."),
			fields: [text("review", __("Review of the affected stock")), text("reason", __("Reason"))],
		});

	fdirt.correct_dates = (b, done) =>
		fdirt.ask({
			title: __("Correct dates of {0}", [b.batch]),
			label: __("Save dates"),
			method: "services.correct_batch_dates",
			args: { batch: b.batch },
			done,
			fields: [
				{ fieldtype: "Date", fieldname: "expiry_date", label: __("Expiry date"), default: b.expiry_date },
				{ fieldtype: "Date", fieldname: "best_before", label: __("Best-before date"), default: b.best_before },
				text("reason", __("Reason")),
			],
		});

	fdirt.note = (name, done, report) =>
		fdirt.ask({ title: __("Add an investigation note"), label: __("Save note"), method: "recall.add_note", args: { batch: name, report }, done, fields: [text("note", __("Note"))] });

	fdirt.report = (name, done) => frappe.call({ method: "fdirt.recall.generate_report", args: { batch: name }, freeze: true }).then((r) => {
		done && done();
		frappe.set_route("Form", "Recall Report", r.message.name);
	});

	// ---------------------------------------------------------------- orders
	const typed = (d, selector) => d.$wrapper.find(selector).toArray().map((el) => ({ el, qty: el.value.trim() })).filter((x) => x.qty && parseFloat(x.qty) !== 0);

	fdirt.dispatch = (order, done) =>
		fdirt.get("orders.dispatch_options", { order }).then((o) => {
			const body = o.lines
				.map((l) => {
					const rows = l.batches.filter((b) => b.status !== "In Transit");
					return `<h4 class="fdirt-line">${esc(l.item_name)} <span class="text-muted">${__("{0} {1} outstanding at {2}", [fdirt.num(l.outstanding), esc(l.uom), esc(l.location)])}</span></h4>${fdirt.table(
						[
							[__("Batch"), (b) => `${esc(b.batch)}<div class="text-muted">${esc(b.code)}</div>`],
							[__("Expiry"), (b) => fdirt.date(b.expiry_date)],
							[__("Received"), (b) => fdirt.date(b.received)],
							[__("Status"), (b) => fdirt.status(b.status) + (b.status === "Available" ? "" : `<div class="text-muted">${fdirt.cap(b.why)}</div>`)],
							[__("Free for this order"), (b) => fdirt.num(b.available), "n"],
							[__("Send"), (b) => (b.available ? `<input class="form-control input-xs fdirt-qty" inputmode="decimal" aria-label="${__("Quantity of {0} to send", [esc(b.batch)])}" data-line="${esc(l.line)}" data-batch="${esc(b.batch)}" data-warehouse="${esc(l.warehouse)}" value="${b.suggested ? fdirt.num(b.suggested) : ""}">` : ""), "n"],
						],
						rows,
						__("There is no stock of this product here.")
					)}`;
				})
				.join("");
			fdirt.ask({
				title: __("Dispatch {0} to {1}", [o.order, o.customer]),
				label: __("Record dispatch"),
				method: "orders.dispatch_order",
				args: { order },
				size: "extra-large",
				done,
				intro: __("The batches that should leave first are filled in. Change the quantities to match what is really being sent."),
				fields: [{ fieldtype: "HTML", fieldname: "lines", options: body }],
				collect: (d) => {
					const lines = typed(d, ".fdirt-qty").map(({ el, qty }) => ({ line: el.dataset.line, batch: el.dataset.batch, warehouse: el.dataset.warehouse, qty }));
					if (!lines.length) {
						frappe.msgprint(__("Enter a quantity for at least one batch."));
						return false;
					}
					return { lines: JSON.stringify(lines) };
				},
			});
		});

	fdirt.record_return = (rows, done) => {
		const notes = [...new Set(rows.map((r) => r.dispatch))];
		const body = (note) => fdirt.table(
			[
				[__("Product"), (r) => esc(r.item_name)],
				[__("Batch"), (r) => esc(r.batch)],
				[__("Sent"), (r) => `${fdirt.num(r.qty)} ${esc(r.uom)}`, "n"],
				[__("Came back"), (r) => `<input class="form-control input-xs fdirt-qty" inputmode="decimal" aria-label="${__("Quantity of {0} returned", [esc(r.batch)])}" data-line="${esc(r.line)}">`, "n"],
			],
			rows.filter((r) => r.dispatch === note)
		);
		const d = fdirt.ask({
			title: __("Record a customer return"),
			label: __("Record return"),
			method: "orders.record_return",
			done,
			intro: __("Returned stock is quarantined until a manager decides what to do with it."),
			fields: [
				{ fieldtype: "Select", fieldname: "delivery_note", label: __("Dispatch"), reqd: 1, options: notes, default: notes[0], onchange: () => d && d.fields_dict.lines.$wrapper.html(body(d.get_value("delivery_note"))) },
				{ fieldtype: "HTML", fieldname: "lines", options: body(notes[0]) },
				text("reason", __("Reason")),
			],
			collect: (dlg) => {
				const lines = typed(dlg, ".fdirt-qty").map(({ el, qty }) => ({ line: el.dataset.line, qty }));
				if (!lines.length) {
					frappe.msgprint(__("Enter the quantity that came back."));
					return false;
				}
				return { lines: JSON.stringify(lines) };
			},
		});
	};

	fdirt.change_quantity = (frm) =>
		fdirt.ask({
			title: __("Change an ordered quantity"),
			label: __("Change quantity"),
			method: "orders.change_quantity",
			args: { order: frm.doc.name },
			done: () => frm.reload_doc(),
			intro: __("Lowering a quantity frees its reserved stock. Raising it reserves more if there is any."),
			fields: [
				{ fieldtype: "Select", fieldname: "line", label: __("Product"), reqd: 1, options: frm.doc.items.map((r) => ({ value: r.name, label: `${r.item_name} (${fdirt.num(r.qty)} ${r.stock_uom})` })), default: frm.doc.items[0].name },
				{ fieldtype: "Float", fieldname: "qty", label: __("New quantity"), reqd: 1, precision: 3 },
			],
		});

	fdirt.reallocate = (order, done) =>
		frappe.call({ method: "fdirt.orders.reallocate", args: { order }, freeze: true }).then((r) => {
			frappe.show_alert({ message: esc(r.message.message), indicator: r.message.unallocated ? "orange" : "green" }, 9);
			done && done();
		});

	fdirt.page = (wrapper, title) => {
		const page = frappe.ui.make_app_page({ parent: wrapper, title, single_column: true });
		page.body_el = $('<div class="fdirt-page"></div>').appendTo(page.main);
		return page;
	};

	// A recall somewhere else: fetch again, unless the person is in the middle of a form.
	const fresh = frappe.utils.debounce(() => {
		const page = frappe.pages[(frappe.get_route() || [])[0]];
		if (page && page.fdirt_refresh && !(window.cur_dialog && cur_dialog.display)) page.fdirt_refresh();
	}, 500);
	$(document).on("app_ready", () => frappe.realtime.on("fdirt_recall", fresh));
})();

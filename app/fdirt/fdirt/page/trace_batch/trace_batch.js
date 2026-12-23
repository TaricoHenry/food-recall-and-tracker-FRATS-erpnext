frappe.pages["trace-batch"].on_page_load = (wrapper) => {
	const page = fdirt.page(wrapper, __("Trace a batch"));
	const { esc, num, date, time, status, table, section, button, link, trace_link } = fdirt;
	const text = page.add_field({ fieldname: "text", label: __("Supplier, product, SKU or batch code"), fieldtype: "Data" });
	let turn = 0;
	page.page_form.find(".frappe-control").css("max-width", "320px").css("flex", "1 1 320px");
	text.$input.on("input", frappe.utils.debounce(() => {
		if (frappe.get_route()[1]) frappe.set_route("trace-batch");
		else search();
	}, 300));

	const search = () => {
		const mine = ++turn;
		page.set_title(__("Trace a batch"));
		page.clear_primary_action();
		page.clear_inner_toolbar();
		return fdirt.get("recall.search_batches", { text: text.get_value() || "" }).then((rows) => {
			if (mine !== turn) return;
			page.body_el.html(section(text.get_value() ? __("Matching batches") : __("Newest batches"), table([
				[__("Batch"), (r) => trace_link(r.name)],
				[__("Supplier batch code"), (r) => esc(r.code)],
				[__("Product"), (r) => `${esc(r.item_name)}<div class="text-muted">${esc(r.item)}</div>`],
				[__("Supplier"), (r) => esc(r.supplier_name)],
				[__("Expiry"), (r) => date(r.expiry_date)],
				[__("Status"), (r) => status(r.status)],
				[__("On hand"), (r) => `${num(r.on_hand)} ${esc(r.stock_uom)}`, "n"],
			], rows, __("No batch matches. Check the code, or try the product or supplier name.")), rows.length));
		});
	};

	const show = (name) => {
		const mine = ++turn;
		return fdirt.get("recall.trace", { batch: name }).then((d) => mine === turn && draw(name, d));
	};

	function draw(name, d) {
		const b = d.batch, can = d.can, again = () => show(name);
		const open = d.issues.find((x) => ["Suspected", "Pending Attention"].includes(x.status));
		const recalled = d.issues.find((x) => x.status === "Confirmed Recall");
		page.set_title(`${b.item_name}, ${name}`);
		page.clear_primary_action();
		page.clear_inner_toolbar();
		if (can.report) page.set_primary_action(__("Make recall report"), () => fdirt.report(name));
		if (can.flag && !b.issue) page.add_inner_button(__("Flag batch"), () => fdirt.flag({ batch: name }, again));
		if (can.decide_recall && open) page.add_inner_button(__("Decide"), () => fdirt.decide({ ...open, batch: name }, again));
		if (can.reverse_recall && recalled) page.add_inner_button(__("Reverse recall"), () => fdirt.reverse(recalled, again));
		if (can.correct_dates) page.add_inner_button(__("Correct dates"), () => fdirt.correct_dates({ batch: name, ...b }, again));
		if (can.note) page.add_inner_button(__("Add note"), () => fdirt.note(name, again));

		const may_open = (doctype) => frappe.model.can_read(doctype);
		const ref = (doctype, value) => (value && may_open(doctype) ? link(doctype, value) : esc(value));
		const fact = (label, value) => `<div><dt>${esc(label)}</dt><dd>${value || "&ndash;"}</dd></div>`;
		const phone = d.sees_contacts ? [[__("Contact"), (r) => esc(r.phone)]] : [];
		const parts = [];
		if (d.missing.length) parts.push(`<div class="fdirt-warn" role="status"><b>${__("Some records are missing. A gap below doesn't mean nobody was affected.")}</b><ul>${d.missing.map((m) => `<li>${esc(m)}</li>`).join("")}</ul></div>`);
		parts.push(`<dl class="fdirt-facts">
			${fact(__("Status"), status(b.status) + (b.why ? `<div class="text-muted">${fdirt.cap(b.why)}</div>` : ""))}
			${fact(__("Supplier"), b.supplier ? link("Supplier", b.supplier, b.supplier_name) : "")}
			${fact(__("Supplier batch code"), esc(b.code))}${fact(__("SKU"), ref("Item", b.item))}
			${fact(__("Expiry date"), date(b.expiry_date))}${fact(__("Best before"), date(b.best_before))}
			${fact(__("On hand"), `${num(d.total_on_hand)} ${esc(b.stock_uom)}`)}
			${fact(__("Supplied"), d.customers === 1 ? __("{0} {1} to 1 customer", [num(d.total_supplied), esc(b.stock_uom)]) : __("{0} {1} to {2} customers", [num(d.total_supplied), esc(b.stock_uom), d.customers]))}</dl>`);
		parts.push(section(__("Remaining stock by location"), table([
			[__("Location"), (r) => esc(r.location)],
			[__("Status"), (r) => status(r.status) + (r.why ? `<div class="text-muted">${fdirt.cap(r.why)}</div>` : "")],
			[__("On hand"), (r) => num(r.on_hand), "n"], [__("Held"), (r) => num(r.held), "n"], [__("Reserved"), (r) => num(r.reserved), "n"], [__("Available"), (r) => num(r.available), "n"],
			["", (r, i) => (can.remove_stock && !["Available", "In Transit"].includes(r.status) ? button(__("Remove"), "remove", i) : "")],
		], d.locations, __("No stock of this batch remains."))));
		parts.push(section(__("Customers already supplied"), table([
			[__("Customer"), (r) => esc(r.customer_name)], ...phone,
			[__("Order"), (r) => ref("Sales Order", r.order)], [__("Order status"), (r) => (r.order_status ? status(r.order_status) : "")],
			[__("Dispatch"), (r) => ref("Delivery Note", r.dispatch)], [__("Date"), (r) => date(r.dispatched_on)], [__("From"), (r) => esc(r.location)],
			[__("Supplied"), (r) => num(r.qty), "n"], [__("Returned"), (r) => num(r.returned || 0), "n"],
		], d.supplied, d.missing.length ? __("No dispatch is recorded, but some records are missing.") : __("No customer has been sent this batch.")), d.supplied.length));
		parts.push(section(__("Open orders reserved against this batch"), table([
			[__("Customer"), (r) => esc(r.customer_name)], ...phone,
			[__("Order"), (r) => ref("Sales Order", r.order)], [__("Status"), (r) => status(r.order_status)], [__("Location"), (r) => esc(r.location)],
			[__("Reserved"), (r) => num(r.qty), "n"], ["", (r) => (r.reallocate ? __("Needs other stock") : "")],
		], d.outstanding, __("None. Nothing here has been counted as supplied."))));
		parts.push(section(__("Movement history"), table([
			[__("Date"), (r) => time(r.happened_on)], [__("Movement"), (r) => esc(__(r.kind))], [__("Quantity"), (r) => num(r.qty), "n"],
			[__("From"), (r) => esc(r.origin)], [__("To"), (r) => esc(r.destination)],
			[__("Record"), (r) => `${ref(r.voucher_type, r.voucher_no)}${r.reference ? `<div class="text-muted">${esc(r.reference)}</div>` : ""}`], [__("By"), (r) => esc(r.user_name)],
		], d.movements, __("Missing. No movements are recorded for this batch.")), d.movements.length));
		if (d.issues.length) parts.push(section(__("Issues and decisions"), table([
			[__("Issue"), (r) => link("Batch Issue", r.name)], [__("Status"), (r) => status(r.status)],
			[__("Flagged"), (r) => `${esc(r.raised_by_name)}, ${esc(r.location)}<div class="text-muted">${time(r.raised_on)}</div>${esc(r.reason)}`],
			[__("Decision"), (r) => (r.decision ? `${esc(__(r.decision))}: ${esc(r.decided_by_name)}, ${esc(r.decision_location_name)}<div class="text-muted">${time(r.decided_on)}</div>${esc(r.decision_reason)}${r.evidence ? `<div class="text-muted">${__("Evidence")}: ${esc(r.evidence)}</div>` : ""}` : __("Waiting for a manager"))],
		], d.issues)));
		if (d.reversals.length) parts.push(section(__("Reversals"), table([
			[__("Reversal"), (r) => esc(r.name)], [__("Recall"), (r) => esc(r.batch_issue)], [__("By"), (r) => esc(r.reversed_by_name)], [__("When"), (r) => time(r.reversed_on)], [__("Review"), (r) => esc(r.review)], [__("Reason"), (r) => esc(r.reason)],
		], d.reversals)));
		if (d.holds.length) parts.push(section(__("Withheld at one location"), table([
			[__("Hold"), (r) => link("Stock Hold", r.name)], [__("Location"), (r) => esc(r.location)], [__("Quantity"), (r) => (r.whole_location ? __("All") : num(r.qty)), "n"], [__("Why"), (r) => esc(__(r.hold_type))], [__("Status"), (r) => status(r.status)], [__("Reason"), (r) => esc(r.reason)],
		], d.holds)));
		if (d.notes.length || can.note) parts.push(section(__("Investigation notes"), table([
			[__("Note"), (r) => esc(r.note).replace(/\n/g, "<br>")], [__("By"), (r) => esc(r.noted_by_name)], [__("When"), (r) => time(r.noted_on)],
			["", (r) => (can.archive ? button(__("Archive"), "archive", r.name) : "")],
		], d.notes, __("No notes yet."))));
		page.body_el.html(parts.join(""));
		fdirt.wire(page.body_el, {
			remove: (i) => fdirt.remove({ ...d.locations[i], batch: name, stock_uom: b.stock_uom }, again),
			archive: (note) => frappe.confirm(__("Archive this note? It is hidden here but kept in the system."), () => frappe.call({ method: "fdirt.recall.archive", args: { doctype: "Investigation Note", name: note } }).then(again)),
		});
	}

	wrapper.fdirt_refresh = () => {
		const name = frappe.get_route()[1];
		return name ? show(name) : search();
	};
};
frappe.pages["trace-batch"].on_page_show = (wrapper) => wrapper.fdirt_refresh();

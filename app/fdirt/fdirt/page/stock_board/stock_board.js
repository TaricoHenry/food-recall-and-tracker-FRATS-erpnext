frappe.pages["stock-board"].on_page_load = (wrapper) => {
	const page = fdirt.page(wrapper, __("Stock"));
	const { esc, num, date, status, table, section, button, trace_link, can } = fdirt;
	const where = page.add_field({ fieldname: "warehouse", label: __("Location"), fieldtype: "Select", options: [{ value: "", label: __("All locations") }, ...fdirt.places(true)], change: () => refresh() });
	const text = page.add_field({ fieldname: "text", label: __("Product, batch or supplier"), fieldtype: "Data" });
	text.$input.on("input", frappe.utils.debounce(() => refresh(), 300));
	let turn = 0;

	const refresh = (wrapper.fdirt_refresh = () => {
		const mine = ++turn;
		return fdirt.get("api.stock_board", { warehouse: where.get_value() || "", text: text.get_value() || "" }).then((d) => mine === turn && draw(d));
	});

	const actions = (r, i) => {
		if (r.in_transit) return "";
		const out = [];
		const recalled = r.status === "Recalled";
		if (can("transfer") && !recalled && (r.available > 0 || (r.status === "On Hold" && can("move_held")))) out.push(button(__("Transfer"), "transfer", i));
		if (can("request_adjustment")) out.push(button(__("Adjust"), "adjust", i));
		if (can("hold_stock") && r.status === "Available") out.push(button(__("Withhold"), "withhold", i));
		if (can("remove_stock") && !["Available"].includes(r.status)) out.push(button(__("Remove"), "remove", i));
		return out.join("");
	};

	function draw(d) {
		const parts = [
			section(__("Totals by location and product"), table([
				[__("Location"), (r) => esc(r.location)],
				[__("Product"), (r) => `${esc(r.item_name)}<div class="text-muted">${esc(r.item)}</div>`],
				[__("Batches"), (r) => r.batches, "n"],
				[__("On hand"), (r) => `${num(r.on_hand)} ${esc(r.stock_uom)}`, "n"],
				[__("Held"), (r) => num(r.held), "n"],
				[__("Reserved"), (r) => num(r.reserved), "n"],
				[__("Available"), (r) => `<b>${num(r.available)}</b>`, "n"],
			], d.totals, __("No stock matches."))),
			section(__("Stock by batch"), table([
				[__("Product"), (r) => `${esc(r.item_name)}<div class="text-muted">${esc(r.item)}</div>`],
				[__("Batch"), (r) => `${can("trace") ? trace_link(r.batch) : esc(r.batch)}<div class="text-muted">${esc(r.code)}</div>`],
				[__("Location"), (r) => esc(r.location)],
				[__("Status"), (r) => status(r.status) + (r.why && !r.in_transit ? `<div class="text-muted">${fdirt.cap(r.why)}</div>` : "")],
				[__("Expiry"), (r) => `<span class="fdirt-nowrap">${date(r.expiry_date)}</span>`],
				[__("On hand"), (r) => `${num(r.on_hand)} ${esc(r.stock_uom)}`, "n"],
				[__("Held"), (r) => num(r.held), "n"],
				[__("Reserved"), (r) => num(r.reserved), "n"],
				[__("Available"), (r) => `<b>${num(r.available)}</b>`, "n"],
				["", actions],
			], d.rows, __("No stock matches.")), d.rows.length),
		];
		if (d.transfers.length) parts.push(section(__("Transfers on the way"), table([
			[__("Product"), (r) => esc(r.item_name)],
			[__("Batch"), (r) => esc(r.batch)],
			[__("From"), (r) => esc(r.origin)],
			[__("To"), (r) => esc(r.destination)],
			[__("In transit"), (r) => `${num(r.remaining)} ${esc(r.stock_uom)}`, "n"],
			["", (r, i) => (r.discrepancy ? __("Waiting for a manager ({0})", [esc(r.discrepancy)]) : can("confirm_transfer") ? button(__("Confirm arrival"), "arrive", i) : "")],
		], d.transfers), d.transfers.length));
		if (d.holds.length) parts.push(section(__("Stock withheld at one location"), table([
			[__("Batch"), (r) => esc(r.batch)],
			[__("Location"), (r) => esc(r.location)],
			[__("Quantity"), (r) => (r.whole_location ? __("All") : num(r.qty)), "n"],
			[__("Why"), (r) => `${esc(__(r.hold_type))}<div class="text-muted">${esc(r.reason)}</div>`],
			[__("Since"), (r) => date(r.raised_on)],
			["", (r, i) => (can("release_hold") ? button(__("Decide"), "hold", i) : "")],
		], d.holds), d.holds.length));
		page.body_el.html(parts.join(""));
		fdirt.wire(page.body_el, {
			transfer: (i) => fdirt.transfer(d.rows[i], refresh),
			adjust: (i) => fdirt.adjust(d.rows[i], refresh),
			withhold: (i) => fdirt.withhold(d.rows[i], refresh),
			remove: (i) => fdirt.remove(d.rows[i], refresh),
			arrive: (i) => fdirt.confirm_transfer(d.transfers[i], refresh),
			hold: (i) => fdirt.close_hold(d.holds[i], refresh),
		});
	}

	if (can("receive")) page.set_primary_action(__("Record a delivery"), () => fdirt.receive(refresh, { warehouse: where.get_value() }));
	if (can("transfer")) page.add_inner_button(__("Transfer stock"), () => fdirt.transfer({}, refresh));
	if (can("flag")) page.add_inner_button(__("Flag a batch"), () => fdirt.flag({}, refresh));
};
frappe.pages["stock-board"].on_page_show = (wrapper) => wrapper.fdirt_refresh();

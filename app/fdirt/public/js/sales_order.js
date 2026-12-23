frappe.ui.form.on("Sales Order", {
	setup(frm) {
		frm.set_query("item_code", "items", () => ({ filters: { disabled: 0, is_stock_item: 1 } }));
		frm.set_query("customer", () => ({ filters: { disabled: 0 } }));
		frm.set_query("set_warehouse", () => ({ filters: { fdirt_location: 1, disabled: 0 } }));
		frm.set_query("warehouse", "items", () => ({ filters: { fdirt_location: 1, disabled: 0 } }));
	},
	refresh(frm) {
		// ERPNext adds billing, production and stock buttons that this system doesn't use.
		// ERPNext shows the series again on a new order, so hide it after its own refresh.
		setTimeout(() => {
			frm.toggle_display("naming_series", false);
			fdirt_buttons(frm);
		}, 0);
		frm.set_intro("");
		if (frm.is_new()) frm.set_intro(__("Save the order as a draft, then submit it to confirm it. Confirming reserves the stock."));
	},
});

function fdirt_buttons(frm) {
	const box = frm.get_field("fdirt_progress").$wrapper.empty();
	if (frm.is_new()) return;
	frm.clear_custom_buttons();
	frm.page.clear_inner_toolbar();
	if (frm.doc.docstatus === 0) return;
	fdirt.get("api.order_view", { order: frm.doc.name }).then((d) => {
		if (!d) return;
		frm.clear_custom_buttons();
		frm.page.clear_inner_toolbar();
		const { esc, num, date, status, table, section, trace_link, link } = fdirt;
		const active = ["Pending", "Partially Dispatched"].includes(frm.doc.fdirt_status);
		const again = () => frm.reload_doc();
		if (active && d.can_dispatch) frm.add_custom_button(__("Dispatch"), () => fdirt.dispatch(frm.doc.name, again)).removeClass("btn-default").addClass("btn-primary");
		if (active && d.can_order) {
			frm.add_custom_button(__("Change quantity"), () => fdirt.change_quantity(frm));
			frm.add_custom_button(__("Reallocate"), () => fdirt.reallocate(frm.doc.name, again));
		}
		const sent = d.dispatches.filter((x) => !x.is_return);
		if (sent.length && d.can_return) frm.add_custom_button(__("Record return"), () => fdirt.record_return(sent, again));
		if (frm.doc.fdirt_reallocate) frm.set_intro(__("Some of the stock reserved for this order can no longer be sent. Choose Reallocate to use other batches."), "orange");
		box.html(
			section(__("Progress"), table([
				[__("Product"), (r) => esc(r.item_name)], [__("Location"), (r) => esc(r.location)],
				[__("Ordered"), (r) => `${num(r.ordered)} ${esc(r.uom)}`, "n"], [__("Reserved"), (r) => num(r.reserved), "n"], [__("Unallocated"), (r) => num(r.unallocated), "n"],
				[__("Dispatched"), (r) => num(r.dispatched), "n"], [__("Outstanding"), (r) => num(r.outstanding), "n"],
			], d.lines)) +
			section(__("Reserved batches"), table([
				[__("Product"), (r) => esc(r.item_name)], [__("Batch"), (r) => trace_link(r.batch)], [__("Location"), (r) => esc(r.location)], [__("Expiry"), (r) => date(r.expiry_date)], [__("Status"), (r) => status(r.status)], [__("Quantity"), (r) => num(r.qty), "n"],
			], d.reservations, __("Nothing is reserved."))) +
			section(__("Dispatches and returns"), table([
				[__("Record"), (r) => link("Delivery Note", r.dispatch)], [__("Type"), (r) => (r.is_return ? __("Return") : __("Dispatch"))], [__("Date"), (r) => date(r.posting_date)], [__("Product"), (r) => esc(r.item_name)], [__("Batch"), (r) => trace_link(r.batch)], [__("From"), (r) => esc(r.location)], [__("Quantity"), (r) => num(Math.abs(r.qty)), "n"], [__("By"), (r) => esc(r.user_name)],
			], d.dispatches, __("Nothing has been dispatched yet.")))
		);
	});
}

frappe.ui.form.on("Item", {
	refresh(frm) {
		setTimeout(() => {
			frm.clear_custom_buttons();
			if (frm.is_new()) return;
			if (fdirt.can("trace")) frm.add_custom_button(__("See its batches"), () => frappe.set_route("List", "Batch", { item: frm.doc.name }));
			if (fdirt.can("receive")) frm.add_custom_button(__("Record a delivery"), () => fdirt.receive(null, { item: frm.doc.name }));
		}, 0);
	},
});

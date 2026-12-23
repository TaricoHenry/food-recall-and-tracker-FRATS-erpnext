frappe.ui.form.on("Recall Report", {
	refresh(frm) {
		if (frm.is_new()) return;
		frm.disable_save();
		fdirt.get("recall.view_report", { report: frm.doc.name }).then((html) => frm.get_field("preview").$wrapper.html(`<div class="fdirt-report">${html}</div>`));
		if (frm.doc.status === "Draft" && !frm.doc.archived && fdirt.can("report")) {
			frm.set_intro(__("Check this draft against the records and add notes if you need to, then confirm it."), "blue");
			frm.add_custom_button(__("Add note"), () => fdirt.note(frm.doc.batch, () => frm.reload_doc(), frm.doc.name));
			frm.add_custom_button(__("Confirm report"), () => frappe.call({ method: "fdirt.recall.confirm_report", args: { report: frm.doc.name }, freeze: true }).then(() => frm.reload_doc())).removeClass("btn-default").addClass("btn-primary");
		}
		frm.add_custom_button(__("Export PDF"), () => fdirt_pdf(frm));
		if (fdirt.can("archive") && !frm.doc.archived) {
			frm.add_custom_button(__("Archive"), () => frappe.confirm(__("Archive this report? It is hidden from the list but kept in the system."), () => frappe.call({ method: "fdirt.recall.archive", args: { doctype: "Recall Report", name: frm.doc.name } }).then(() => frm.reload_doc())));
		}
	},
});

// Only offer the file once all of it has arrived, so a failure never looks like a success (FR-087).
async function fdirt_pdf(frm) {
	frappe.dom.freeze(__("Making the PDF"));
	try {
		const r = await fetch(`/api/method/fdirt.recall.export_report_pdf?report=${encodeURIComponent(frm.doc.name)}`, { headers: { Accept: "application/pdf, application/json" } });
		if (!r.ok || !(r.headers.get("content-type") || "").includes("pdf")) throw new Error();
		const url = URL.createObjectURL(await r.blob());
		const a = Object.assign(document.createElement("a"), { href: url, download: `${frm.doc.name}-${frm.doc.batch}.pdf` });
		document.body.append(a);
		a.click();
		a.remove();
		setTimeout(() => URL.revokeObjectURL(url), 60000);
		frappe.show_alert({ message: __("PDF downloaded."), indicator: "green" });
	} catch {
		frappe.msgprint({ title: __("Export failed"), indicator: "red", message: __("The PDF could not be made, so nothing was saved. The report itself is unchanged. Please try again.") });
	} finally {
		frappe.dom.unfreeze();
	}
}

import React from "react";

export default function OrderInvoice({invoice, canUpload, canUnlink, canSaveWithProject, busy, onChange}) {
  const unlink = invoice && canUnlink && <button type="button" disabled={busy} onClick={() => onChange(null)}>
    Unlink invoice
  </button>;
  return <section className="projectSection incomingOrderInvoice" aria-label="Invoice">
    <h4>Invoice</h4>
    {invoice ? <p><a href={invoice.url} download>{invoice.name}</a>
      {invoice.project_id ? " · Project file" : " · Standalone file"}</p> : <p>No invoice attached.</p>}
    {canUpload && <form className="formGrid" onSubmit={event => {
      event.preventDefault();
      onChange(new FormData(event.currentTarget));
    }}>
      <label className="full">Invoice file<input type="file" name="file" required disabled={busy}
        accept=".pdf,.png,.jpg,.jpeg,.webp"/></label>
      {canSaveWithProject && <label className="full incomingInvoiceProject">
        <input type="checkbox" name="attach_to_project" value="1" disabled={busy}/>
        <span>Also save under the linked project</span>
      </label>}
      <div className="formActions full incomingInvoiceActions">
        {unlink}
        <button type="submit" disabled={busy}>{invoice ? "Replace invoice link" : "Upload invoice"}</button>
      </div>
    </form>}
    {!canUpload && unlink && <div className="formActions incomingInvoiceActions">{unlink}</div>}
  </section>;
}

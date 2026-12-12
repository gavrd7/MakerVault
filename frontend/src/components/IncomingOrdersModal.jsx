import React, {useEffect, useRef, useState} from "react";
import {apiFetch} from "../api";
import {createSubmissionId} from "../utils/submissionId";
import {Badge, Modal} from "./Common";
import "./incomingOrders.css";
import OrderInvoice from "./OrderInvoice";

const ROOT = "/api/inventory/orders/";
const states = {ordered: "Ordered", partially_received: "Partially received", received: "Received", cancelled: "Cancelled"};
const types = [["board", "Board"], ["component", "Component"], ["tool", "Tool"], ["other", "Other stock"]];
const newLine = () => ({item_type: "component", board_id: "", component_id: "", bom_item_id: "", name: "", quantity: "1", unit_price: "0"});
const day = () => {
  const now = new Date();
  return new Date(now.getTime() - now.getTimezoneOffset() * 60_000).toISOString().slice(0, 10);
};
const errorMessage = error => Object.values(error.fields || {}).flat().join(" ") || error.message;
const cost = (value, currency) => `${currency} ${value}`;
const pendingKey = orderId => `makervault:incoming-stock:${orderId}`;

function pendingFor(orderId) {
  try {
    const pending = JSON.parse(sessionStorage.getItem(pendingKey(orderId)) || "null");
    return pending?.request_id && ["receive", "return"].includes(pending?.action) ? pending : null;
  } catch {
    return null;
  }
}
function forgetPending(orderId) {
  try { sessionStorage.removeItem(pendingKey(orderId)); } catch { /* confirmed result still applies */ }
}

export default function IncomingOrdersModal({inventory, boards, components, projects, config, onClose, onInventoryChanged}) {
  const canAdd = !!config?.permissions?.add_inventory;
  const canEdit = !!config?.permissions?.change_inventory;
  const [rows, setRows] = useState([]);
  const [couriers, setCouriers] = useState([]);
  const [page, setPage] = useState(1);
  const [next, setNext] = useState(false);
  const [order, setOrder] = useState(null);
  const [editor, setEditor] = useState(null);
  const [movement, setMovement] = useState(null);
  const [pendingBody, setPendingBody] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [loading, setLoading] = useState(true);
  const inFlight = useRef(false);

  useEffect(() => {
    let live = true;
    setLoading(true);
    apiFetch(`${ROOT}?page=${page}`).then(data => {
      if (live) {setRows(data.rows); setNext(data.has_next); setCouriers(data.tracking_couriers || []);}
    }).catch(err => { if (live) setError(errorMessage(err)); })
      .finally(() => { if (live) setLoading(false); });
    return () => {live = false;};
  }, [page]);

  async function run(work) {
    if (inFlight.current) return;
    inFlight.current = true;
    setBusy(true); setError(""); setNotice("");
    try {await work();}
    catch (err) {setError(errorMessage(err));}
    finally {inFlight.current = false; setBusy(false);}
  }

  function accept(data) {
    if (!data?.order?.id) throw new Error("MakerVault could not confirm the order update. Reopen the order to check.");
    setOrder(data.order);
    const pending = pendingFor(data.order.id);
    if (pending && data.order.movements?.some(move => move.request_id === pending.request_id)) {
      forgetPending(data.order.id);
      setPendingBody(null);
      setNotice("The previous stock movement was recorded.");
    } else setPendingBody(pending);
    setRows(current => current.some(row => row.id === data.order.id)
      ? current.map(row => row.id === data.order.id ? data.order : row) : [data.order, ...current]);
  }

  function back() {
    if (busy) return;
    setError(""); setNotice("");
    if (editor || movement) { setEditor(null); setMovement(null); }
    else if (order) {setOrder(null); setPendingBody(null);}
    else onClose();
  }

  function openEditor(existing) {
    setNotice(""); setError("");
    setEditor(existing || {
      supplier: "", reference: "", ordered_on: day(), expected_on: "", currency: config?.currency || "GBP",
      shipping: "0", fees: "0", project_id: "", lines: [newLine()],
    });
  }

  function saveOrder(input) {
    run(async () => {
      accept(await apiFetch(order ? `${ROOT}${order.id}/` : ROOT, {method: order ? "PATCH" : "POST", body: input}));
      setEditor(null);
    });
  }

  function confirmCancellation(current, line) {
    const scope = line ? line.name : `${current.supplier}${current.reference ? ` · ${current.reference}` : ""}`;
    return window.confirm(`Cancel the unreceived balance of ${scope}? Already received stock and receipt history will stay.`);
  }

  async function recordCancellation(current, line) {
    accept(await apiFetch(`${ROOT}${current.id}/cancel/`, {
      method: "POST", body: line ? {line_id: line.id} : {},
    }));
    setNotice(line ? "Outstanding line quantity cancelled." : "Outstanding order quantities cancelled.");
  }

  function cancel(line) {
    if (confirmCancellation(order, line)) run(() => recordCancellation(order, line));
  }

  function openListedOrder(row, shortcut) {
    run(async () => {
      const data = await apiFetch(`${ROOT}${row.id}/`);
      const current = data.order;
      if (shortcut === "cancel" && current.incoming_quantity > 0 && !pendingFor(current.id)) {
        if (confirmCancellation(current)) await recordCancellation(current);
        return;
      }
      accept(data);
      // Resolve any unacknowledged receipt before offering another order action.
      if (shortcut === "receive" && !pendingFor(current.id)) {
        const line = current.lines.find(item => item.incoming_quantity > 0);
        if (line) setMovement({line, wholeOrder: true});
      }
    });
  }

  function changeInvoice(body) {
    run(async () => {
      accept(await apiFetch(`${ROOT}${order.id}/invoice/`, {method: body ? "POST" : "DELETE", body}));
      setNotice(body ? "Invoice saved to Files." : "Invoice unlinked. The file is still in Files.");
    });
  }

  function postMovement(body) {
    run(async () => {
      // Resume the exact command after a dropped response, even after
      // closing and reopening this order in the same browser tab.
      const previous = pendingFor(order.id);
      if (previous && previous.request_id !== body.request_id)
        throw new Error("Resolve the previous inventory movement before submitting another.");
      try { sessionStorage.setItem(pendingKey(order.id), JSON.stringify(body)); }
      catch { throw new Error("The browser could not save a receipt retry reference. No inventory change was sent."); }
      setPendingBody(body);
      let data;
      try {
        data = await apiFetch(`${ROOT}${order.id}/move/`, {method: "POST", body});
      } catch (err) {
        if (err.status >= 400 && err.status < 500 && err.status !== 408) {
          // Application validation/permission failure; the transaction did not commit.
          forgetPending(order.id);
          setPendingBody(null);
        }
        throw err;
      }
      if (!data?.movement?.id || data.movement.request_id !== body.request_id || data.order?.id !== order.id)
        throw new Error("MakerVault could not confirm the movement. Retry the same request or reopen this order.");
      forgetPending(order.id);
      setPendingBody(null);
      accept(data);
      const nextLine = movement?.wholeOrder && data.order.lines.find(line => line.incoming_quantity > 0);
      setMovement(nextLine ? {line: nextLine, wholeOrder: true} : null);
      try { await onInventoryChanged(); }
      catch { setNotice("Stock was updated. Refresh Inventory to see the new quantities."); return; }
      setNotice(body.action === "receive" ? "Receipt recorded." : "Return recorded.");
    });
  }

  const title = pendingBody ? "Pending stock movement" : editor ? (order ? "Edit stock order" : "New stock order") :
    movement ? (movement.receipt ? "Return received stock" : movement.wholeOrder ? "Mark order as received" : "Receive stock") : order ? "Stock order" : "Incoming stock";
  return <Modal title={title} onClose={back} wide mobileForm className="incomingOrdersModal">
    {error && <p className="formError" role="alert">{error}</p>}
    {notice && <p role="status">{notice}</p>}
    {pendingBody ? <section>
      <p>MakerVault has not confirmed this {pendingBody.action === "receive" ? "receipt" : "return"} for {pendingBody.quantity} item(s). Retry the unchanged request to avoid counting stock twice.</p>
      <div className="formActions"><button type="button" disabled={busy} onClick={() => {
        setMovement(null); setOrder(null); setPendingBody(null); setError("");
      }}>Back to orders</button>
        <button type="button" className="primary" disabled={busy} onClick={() => postMovement(pendingBody)}>Retry same movement</button></div>
    </section> : editor ? <OrderEditor value={editor} setValue={setEditor} boards={boards} components={components}
      projects={projects} couriers={couriers} busy={busy} onSave={saveOrder} onBack={back}/>
      : movement ? <MovementEditor key={`${movement.line.id}:${movement.line.incoming_quantity}`} order={order} {...movement} inventory={inventory}
        canAdd={canAdd} canEdit={canEdit} busy={busy} onSave={postMovement} onBack={back}/>
      : order ? <OrderDetail order={order} inventory={inventory} canAdd={canAdd} canEdit={canEdit} busy={busy}
        onBack={back} onEdit={() => openEditor(order)} onCancel={cancel} onMove={setMovement}
        invoiceSection={<OrderInvoice key={order.invoice?.id || "no-invoice"} invoice={order.invoice}
          canUpload={canEdit && !!config?.permissions?.add_file} canUnlink={canEdit}
          canSaveWithProject={!!order.project_id && !!config?.permissions?.change_project}
          busy={busy} onChange={changeInvoice}/>}/>
      : <>
        <p>Incoming purchases are separate from inventory until you receive them. Orders do not reserve stock.</p>
        {canAdd && <button type="button" className="primary incomingNewOrder" onClick={() => openEditor(null)}>New stock order</button>}
        {loading ? <p role="status">Loading stock orders…</p> : rows.length === 0 && <p>No stock orders recorded.</p>}
        <div className="incomingOrderRows">{rows.map(row => <div className="cameraSourceRow incomingOrderLine" key={row.id}>
          <div className="cameraSourceIdentity">
            <strong>{row.supplier}{row.reference ? ` · ${row.reference}` : ""}</strong>
            <small>{states[row.state]} · {row.incoming_quantity} incoming · {cost(row.total, row.currency)}</small>
            {row.expected_on && <small>Expected {row.expected_on}</small>}
          </div>
          <div className="incomingLineActions incomingOrderListActions">
            <button type="button" disabled={busy} onClick={() => openListedOrder(row)}>Review</button>
            {(canAdd || canEdit) && row.incoming_quantity > 0 && <button type="button" className="incomingReceived" disabled={busy}
              aria-label={`Receive order: ${row.supplier}${row.reference ? ` · ${row.reference}` : ""}`}
              onClick={() => openListedOrder(row, "receive")}>Receive</button>}
            {canEdit && row.incoming_quantity > 0 && <button type="button" className="dangerButton" disabled={busy}
              aria-label={`Cancel order: ${row.supplier}${row.reference ? ` · ${row.reference}` : ""}`}
              onClick={() => openListedOrder(row, "cancel")}>Cancel</button>}
          </div>
        </div>)}</div>
        {(page > 1 || next) && <nav className="formActions" aria-label="Stock order pages">
          <button type="button" disabled={loading || page === 1} onClick={() => setPage(page - 1)}>Previous</button>
          <span>Page {page}</span>
          <button type="button" disabled={loading || !next} onClick={() => setPage(page + 1)}>Next</button>
        </nav>}
      </>}
  </Modal>;
}

function OrderEditor({value, setValue, boards, components, projects, couriers, busy, onSave, onBack}) {
  const received = !!value.movements?.length || value.lines.some(line => line.cancelled_quantity > 0);
  const [bom, setBom] = useState([]);
  const [bomError, setBomError] = useState("");
  const field = (name, value) => setValue(form => ({...form, [name]: value}));
  const line = (index, patch) => setValue(form => ({...form, lines: form.lines.map((row, i) => i === index ? {...row, ...patch} : row)}));
  useEffect(() => {
    setBom([]); setBomError("");
    if (!value.project_id || received) return;
    let live = true;
    apiFetch(`/api/projects/${value.project_id}/`).then(data => { if (live) setBom(data.project?.bom || []); })
      .catch(err => { if (live) setBomError(errorMessage(err)); });
    return () => {live = false;};
  }, [value.project_id, received]);

  function submit(event) {
    event.preventDefault();
    const expected_on = value.expected_on || null;
    const delivery = {expected_on, tracking_courier: value.tracking_courier || "", tracking_number: value.tracking_number || ""};
    if (received) {onSave(delivery); return;}
    onSave({supplier: value.supplier, reference: value.reference, ordered_on: value.ordered_on, ...delivery,
      currency: value.currency, shipping: value.shipping, fees: value.fees, project_id: value.project_id || null,
      lines: value.lines.map(row => ({
        item_type: row.item_type, board_id: row.board_id || null, component_id: row.component_id || null,
        bom_item_id: row.bom_item_id || null, name: row.name || "", quantity: row.quantity, unit_price: row.unit_price,
      }))});
  }

  return <form className="formGrid" onSubmit={submit}>
    {!received && <>
      <label>Supplier<input required maxLength={255} value={value.supplier} onChange={e => field("supplier", e.target.value)}/></label>
      <label>Order reference<input maxLength={160} value={value.reference} onChange={e => field("reference", e.target.value)}/></label>
      <label>Date ordered<input type="date" required value={value.ordered_on} onChange={e => field("ordered_on", e.target.value)}/></label>
    </>}
    <label>Expected delivery<input type="date" value={value.expected_on || ""} min={value.ordered_on} onChange={e => field("expected_on", e.target.value)}/></label>
    <label>Courier (optional)<input maxLength={80} list="incoming-tracking-couriers" value={value.tracking_courier || ""} onChange={e => field("tracking_courier", e.target.value)}/></label>
    <datalist id="incoming-tracking-couriers">{couriers.map(name => <option key={name} value={name}/>)}</datalist>
    <label>Tracking number (optional)<input maxLength={128} value={value.tracking_number || ""} onChange={e => field("tracking_number", e.target.value)}/></label>
    {!received && <>
      <label>Currency<input required maxLength={3} pattern="[A-Za-z]{3}" value={value.currency} onChange={e => field("currency", e.target.value)}/></label>
      <label>Shipping<input required type="number" min="0" step="0.01" value={value.shipping} onChange={e => field("shipping", e.target.value)}/></label>
      <label>Tax and fees<input required type="number" min="0" step="0.01" value={value.fees} onChange={e => field("fees", e.target.value)}/></label>
      <label>Link project (optional)<select value={value.project_id || ""} onChange={e => setValue(form =>
        ({...form, project_id: e.target.value, lines: form.lines.map(row => ({...row, bom_item_id: ""}))}))}>
        <option value="">No project</option>{projects.map(row => <option key={row.id} value={row.id}>{row.name}</option>)}
      </select></label>
      {bomError && <p className="full" role="alert">Could not load linked BOM: {bomError}</p>}
      {value.lines.map((row, index) => <fieldset className="formGrid full" key={index}>
        <legend>Order line {index + 1}</legend>
        <label>Item type<select aria-label="Item type" value={row.item_type} onChange={e => line(index, {
          item_type: e.target.value, board_id: "", component_id: "", bom_item_id: "",
        })}>{types.map(([kind, label]) => <option key={kind} value={kind}>{label}</option>)}</select></label>
        {row.item_type === "board" && <label>Board<select required value={row.board_id || ""} onChange={e => line(index, {board_id: e.target.value, bom_item_id: ""})}>
          <option value="">Select board…</option>{boards.map(item => <option key={item.id} value={item.id}>{item.display_name || item.name}</option>)}
        </select></label>}
        {row.item_type === "component" && <label>Component<select required value={row.component_id || ""} onChange={e => line(index, {component_id: e.target.value, bom_item_id: ""})}>
          <option value="">Select component…</option>{components.map(item => <option key={item.id} value={item.id}>{item.name}</option>)}
        </select></label>}
        <label>Item name<input maxLength={255} required={!["component", "board"].includes(row.item_type)}
          value={row.name} onChange={e => line(index, {name: e.target.value})}/></label>
        <label>Quantity<input required type="number" min="1" step="1" value={row.quantity} onChange={e => line(index, {quantity: e.target.value})}/></label>
        <label>Unit price<input required type="number" min="0" step="0.0001" value={row.unit_price} onChange={e => line(index, {unit_price: e.target.value})}/></label>
        {value.project_id && <label>BOM requirement (optional)<select value={row.bom_item_id || ""} onChange={e => line(index, {bom_item_id: e.target.value})}>
          <option value="">No requirement</option>{bom.filter(item => (!item.board_id || item.board_id === row.board_id) &&
            (!item.component_id || item.component_id === row.component_id)).map(item => <option key={item.id} value={item.id}>{item.name}</option>)}
        </select></label>}
        {value.lines.length > 1 && <button type="button" onClick={() => setValue(form => ({...form, lines: form.lines.filter((_, i) => i !== index)}))}>Remove line {index + 1}</button>}
      </fieldset>)}
      <div className="full"><button type="button" onClick={() => setValue(form => ({...form, lines: [...form.lines, newLine()]}))}>Add order line</button></div>
    </>}
    <div className="formActions full"><button type="button" disabled={busy} onClick={onBack}>Back</button>
      <button className="primary" disabled={busy}>Save stock order</button></div>
  </form>;
}

function OrderDetail({order, inventory, canAdd, canEdit, busy, onBack, onEdit, onCancel, onMove, invoiceSection}) {
  const returned = new Map();
  for (const move of order.movements.filter(move => move.action === "return")) for (const row of move.inventory) {
    returned.set(row.receipt_delta_id, (returned.get(row.receipt_delta_id) || 0) + row.quantity);
  }
  return <>
    <h3>{order.supplier}{order.reference && ` · ${order.reference}`}</h3>
    <div className="badgeRow"><Badge>{states[order.state]}</Badge></div>
    <p>Ordered {order.ordered_on}{order.expected_on && ` · Expected ${order.expected_on}`}</p>
    {(order.tracking_courier || order.tracking_number) && <div className="incomingOrderTracking">
      <span>Tracking: {order.tracking_courier && `${order.tracking_courier} `}{order.tracking_number}</span>
      {order.tracking_url && <a className="buttonLink" href={order.tracking_url} target="_blank"
        rel="noopener noreferrer">Open courier tracking</a>}
    </div>}
    <p>Total {cost(order.total, order.currency)} · Shipping {order.shipping} · Tax/fees {order.fees}</p>
    <p>{order.incoming_quantity} incoming · {order.received_quantity} received · {order.returned_quantity} returned{order.cancelled_quantity > 0 ? ` · ${order.cancelled_quantity} cancelled` : ""}</p>
    <section className="projectSection">
      <h4>Order lines</h4>
      <div className="incomingOrderRows">{order.lines.map(line => <div className="cameraSourceRow incomingOrderLine" key={line.id}>
        <div className="cameraSourceIdentity"><strong>{line.name}</strong>
          <small>{line.quantity} × {cost(line.unit_price, order.currency)} · {line.incoming_quantity} incoming
            {line.received_quantity > 0 ? ` · ${line.received_quantity} received` : ""}
            {line.cancelled_quantity > 0 ? ` · ${line.cancelled_quantity} cancelled` : ""}</small>
        </div>
        {(canAdd || canEdit) && line.incoming_quantity > 0 && <div className="incomingLineActions">
          <button type="button" className="incomingReceived" disabled={busy} aria-label={`Mark as received: ${line.name}`} onClick={() => onMove({line})}>Mark as received</button>
          {canEdit && <button type="button" className="dangerButton" disabled={busy} aria-label={`Mark as cancelled: ${line.name}`} onClick={() => onCancel(line)}>Mark as cancelled</button>}
        </div>}
      </div>)}</div>
    </section>
    {!!order.movements.length && <section className="projectSection">
      <h4>Receipt and return history</h4>
      {order.movements.map(move => <section key={move.id}>
        <p>{move.action === "receive" ? "Received" : "Returned"} {move.quantity} on {move.occurred_on}</p>
        {move.inventory.map(row => {
          const line = order.lines.find(item => item.id === move.line_id);
          const stock = inventory.find(item => item.id === row.inventory_id);
          const available = Math.floor(Number(stock?.available_quantity || 0));
          const max = Math.min(available, row.quantity - (returned.get(row.id) || 0));
          return <div className="cameraSourceRow" key={row.id}>
            <div className="cameraSourceIdentity"><strong>{row.label}</strong><small>{row.quantity} units</small></div>
            {move.action === "receive" && canEdit && max > 0 && line &&
              <button type="button" onClick={() => onMove({line, receipt: {...row, max}})}>Return from {row.label}</button>}
          </div>;
        })}
      </section>)}
    </section>}
    {invoiceSection}
    <div className="formActions incomingOrderFooter">
      <button type="button" disabled={busy} onClick={onBack}>Back</button>
      {canEdit && order.state !== "cancelled" && <button type="button" disabled={busy} onClick={onEdit}>Edit order</button>}
      {(canAdd || canEdit) && order.incoming_quantity > 0 && <button type="button" className="incomingReceived" disabled={busy}
        onClick={() => onMove({line: order.lines.find(line => line.incoming_quantity > 0), wholeOrder: true})}>Mark order as received</button>}
      {canEdit && order.incoming_quantity > 0 && <button type="button" className="dangerButton" disabled={busy} onClick={() => onCancel()}>Mark order as cancelled</button>}
    </div>
  </>;
}

function MovementEditor({order, line, receipt, wholeOrder, inventory, canAdd, canEdit, busy, onSave, onBack}) {
  const [quantity, setQuantity] = useState(() => wholeOrder ? String(Math.min(500, line.incoming_quantity)) : "1");
  const [location, setLocation] = useState("");
  const [target, setTarget] = useState(canAdd ? "" : "choose");
  const [date, setDate] = useState(day());
  const [localError, setLocalError] = useState("");
  const retry = useRef(null);
  const groupStock = inventory.filter(stock => stock.item_type === line.item_type && Number(stock.quantity) > 1 && Number.isInteger(Number(stock.quantity)) &&
    stock.status === "available" && !stock.project_id && !stock.serial_number &&
    (stock.board_id || null) === line.board_id && (stock.component_id || null) === line.component_id &&
    (line.board_id || line.component_id || stock.custom_name?.toLowerCase() === line.name.toLowerCase()));

  function submit(event) {
    event.preventDefault();
    if (!receipt && target === "choose") return;
    const body = {action: receipt ? "return" : "receive", line_id: line.id, quantity: Number(quantity), date,
      ...(receipt ? {receipt_delta_id: receipt.id} : target ? {inventory_id: target} : {location})};
    const fingerprint = JSON.stringify(body);
    try {
      if (retry.current?.fingerprint !== fingerprint) retry.current = {fingerprint, id: createSubmissionId()};
    } catch {
      setLocalError("This browser could not create a secure receipt reference. No inventory change was sent.");
      return;
    }
    onSave({...body, request_id: retry.current.id});
  }

  return <form className="formGrid" onSubmit={submit}>
    <p className="full">{line.name}{receipt ? ` · Returning from ${receipt.label}` : ` · ${line.incoming_quantity} still incoming`}</p>
    {wholeOrder && <p className="full">Confirm the quantity for each outstanding line. You can stop between lines; confirmed receipts are kept.</p>}
    {localError && <p role="alert" className="full">{localError}</p>}
    <label>Quantity<input required type="number" min="1" max={receipt ? receipt.max : Math.min(500, line.incoming_quantity)} step="1" value={quantity} onChange={e => setQuantity(e.target.value)}/></label>
    <label>{receipt ? "Return date" : "Receipt date"}<input required type="date" min={order.ordered_on} max={day()} value={date} onChange={e => setDate(e.target.value)}/></label>
    {!receipt && <label className="full">Receive into<select value={target} onChange={e => setTarget(e.target.value)}>
      {!canAdd && <option value="choose">Choose grouped stock…</option>}
      {canAdd && <option value="">Inventory</option>}
      {canEdit && groupStock.map(row => <option key={row.id} value={row.id}>{row.inventory_id} · {row.location || "No location"}</option>)}
    </select></label>}
    {!receipt && !target && <label className="full">Storage location (optional)<input maxLength={255} value={location} onChange={e => setLocation(e.target.value)}/></label>}
    <p className="full">{receipt ? "Returns remove only eligible unallocated stock; they do not reopen the incoming balance." :
      "Confirming adds the received quantity to Inventory. It does not reserve stock for a project."}</p>
    <div className="formActions full"><button type="button" disabled={busy} onClick={onBack}>Back</button>
      <button className="primary" disabled={busy || target === "choose" && !receipt}>{receipt ? "Confirm return" : "Confirm receipt"}</button></div>
  </form>;
}

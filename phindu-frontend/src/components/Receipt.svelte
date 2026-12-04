<script>
  import { createEventDispatcher, onMount } from "svelte";
  import { X, Printer, Trash2 } from "lucide-svelte";

  export let sale = null;
  export let items = [];
  export let change = null;
  export let amountTendered = null;
  export let shopName = "PHINDU";
  export let customerName = null;
  export let canVoid = false;
  export let alreadyVoided = false;

  const dispatch = createEventDispatcher();

  let printedAt = "";

  onMount(() => {
    printedAt = new Date().toLocaleString();
  });

  function close() {
    dispatch("close");
  }

  function print() {
    window.print();
  }

  function requestVoid() {
    dispatch("void", sale);
  }

  function handleKeydown(e) {
    if (e.key === "Escape") close();
  }

  function fmt(n) {
    return Number(n || 0).toLocaleString(undefined, {
      minimumFractionDigits: 2,
      maximumFractionDigits: 2,
    });
  }

  // Guard so a stray null item can't blank the whole list.
  $: safeItems = Array.isArray(items) ? items.filter(Boolean) : [];

  $: lineTotal = (it) =>
    Number(it?.selling_price || 0) * Number(it?.qty || 0);

  $: itemsSubtotal = safeItems.reduce((s, it) => s + lineTotal(it), 0);

  $: balance = Number(sale?.total_amount || 0) - Number(sale?.amount_paid || 0);

  $: showBalance =
    !alreadyVoided &&
    sale?.payment_status &&
    sale.payment_status !== "paid";
</script>

<svelte:window on:keydown={handleKeydown} />

<div class="receipt-overlay" role="dialog" aria-modal="true" tabindex="-1">
  <div class="receipt-modal">
    <!-- Top action bar (screen only) -->
    <div class="receipt-actions no-print">
      <h3>Sale Receipt</h3>
      <button class="close-btn" on:click={close} type="button" aria-label="Close">
        <X size={20} strokeWidth={2} />
      </button>
    </div>

    <!-- Printable receipt -->
    <div class="receipt" id="receipt-print-area">
      <header class="receipt-header">
        <h2>{shopName}</h2>
        <p class="receipt-meta">Sale Receipt</p>
      </header>

      <section class="receipt-info">
        <div class="info-row">
          <span class="label">Date</span>
          <strong class="value">{printedAt}</strong>
        </div>
        {#if sale?.id}
          <div class="info-row">
            <span class="label">Sale ID</span>
            <strong class="value mono">{String(sale.id).slice(0, 8).toUpperCase()}</strong>
          </div>
        {/if}
        {#if customerName}
          <div class="info-row">
            <span class="label">Customer</span>
            <strong class="value">{customerName}</strong>
          </div>
        {/if}
        <div class="info-row">
          <span class="label">Status</span>
          <strong
            class="value status-{alreadyVoided
              ? 'voided'
              : sale?.payment_status || 'paid'}"
          >
            {#if alreadyVoided}
              Voided
            {:else if sale?.payment_status === "unpaid"}
              Credit (unpaid)
            {:else if sale?.payment_status === "partial"}
              Partial payment
            {:else}
              Paid
            {/if}
          </strong>
        </div>
      </section>

      <section class="receipt-items-section">
        <table class="receipt-items">
          <colgroup>
            <col class="col-item" />
            <col class="col-qty" />
            <col class="col-num" />
            <col class="col-num" />
          </colgroup>
          <thead>
            <tr>
              <th class="col-item">Item</th>
              <th class="col-qty">Qty</th>
              <th class="col-num">Price</th>
              <th class="col-num">Total</th>
            </tr>
          </thead>
          <tbody>
            {#each safeItems as it}
              <tr>
                <td class="col-item">{it.name}</td>
                <td class="col-qty">
                  <span class="qty-badge">×{it.qty}</span>
                </td>
                <td class="col-num">MWK {fmt(it.selling_price)}</td>
                <td class="col-num strong">MWK {fmt(lineTotal(it))}</td>
              </tr>
            {/each}
          </tbody>
        </table>
      </section>

      <section class="receipt-totals">
        <div class="total-row">
          <span class="label">Subtotal</span>
          <strong class="value">MWK {fmt(itemsSubtotal || sale?.total_amount)}</strong>
        </div>
        {#if showBalance}
          <div class="total-row">
            <span class="label">Paid</span>
            <strong class="value">MWK {fmt(sale?.amount_paid)}</strong>
          </div>
          <div class="total-row">
            <span class="label">Balance</span>
            <strong class="value">MWK {fmt(balance)}</strong>
          </div>
        {/if}
        {#if amountTendered != null && amountTendered > 0}
          <div class="total-row">
            <span class="label">Cash given</span>
            <strong class="value">MWK {fmt(amountTendered)}</strong>
          </div>
          <div class="total-row change">
            <span class="label">Change</span>
            <strong class="value">MWK {fmt(change)}</strong>
          </div>
        {/if}
        <div class="total-row grand">
          <span class="label">Total</span>
          <strong class="value">MWK {fmt(sale?.total_amount ?? itemsSubtotal)}</strong>
        </div>
      </section>

      {#if alreadyVoided && sale?.void_reason}
        <div class="voided-stamp">
          <strong>VOIDED</strong>
          <span>{sale.void_reason}</span>
        </div>
      {/if}

      <footer class="receipt-footer">
        <p>Thank you for your business!</p>
        <p class="small">Powered by PHINDU</p>
      </footer>
    </div>

    <!-- Bottom action bar (screen only) -->
    <div class="receipt-actions no-print bottom">
      {#if canVoid && !alreadyVoided}
        <button class="btn btn-danger" on:click={requestVoid} type="button">
          <Trash2 size={16} strokeWidth={2} /> Void
        </button>
      {:else}
        <span></span>
      {/if}
      <div class="action-right">
        <button class="btn btn-secondary" on:click={close} type="button">Close</button>
        <button class="btn btn-primary" on:click={print} type="button">
          <Printer size={16} strokeWidth={2} /> Print
        </button>
      </div>
    </div>
  </div>
</div>

<style>
  /* ── Overlay ────────────────────────────────────────────────────────── */
  .receipt-overlay {
    position: fixed;
    inset: 0;
    background: rgba(0, 0, 0, 0.5);
    display: flex;
    align-items: center;
    justify-content: center;
    z-index: 1500;
    padding: 1rem;
  }

  .receipt-modal {
    background: var(--surface, #fff);
    border-radius: 12px;
    max-width: 480px;
    width: 100%;
    max-height: 92vh;
    overflow: hidden;
    display: flex;
    flex-direction: column;
    box-shadow: 0 20px 40px -10px rgba(0, 0, 0, 0.3);
    min-width: 0;
  }

  /* ── Action bars ───────────────────────────────────────────────────── */
  .receipt-actions {
    display: flex;
    justify-content: space-between;
    align-items: center;
    padding: 0.75rem 1rem;
    border-bottom: 1px solid var(--border, #e5e7eb);
    gap: 0.5rem;
    flex-shrink: 0;
  }
  .receipt-actions.bottom {
    border-bottom: none;
    border-top: 1px solid var(--border, #e5e7eb);
  }
  .receipt-actions h3 {
    margin: 0;
    font-size: 0.95rem;
    font-weight: 600;
    color: var(--text, #111827);
  }
  .action-right {
    display: flex;
    gap: 0.5rem;
  }

  .close-btn {
    background: none;
    border: none;
    cursor: pointer;
    padding: 0.35rem;
    border-radius: 6px;
    color: var(--text-light, #6b7280);
    line-height: 0;
  }
  .close-btn:hover {
    background: var(--background, #f9fafb);
  }

  /* ── Receipt body ──────────────────────────────────────────────────── */
  /* The receipt itself scrolls if it gets tall, while the top and bottom
     action bars stay reachable. This is what stops the buttons from being
     pushed off-screen on mobile when there are many items. */
  .receipt {
    padding: 1.25rem 1.25rem 1.5rem;
    font-family: "SF Mono", ui-monospace, Menlo, Consolas, monospace;
    font-size: 0.85rem;
    color: #111827;
    font-variant-numeric: tabular-nums;
    overflow-y: auto;
    min-height: 0;
    overflow-x: hidden;
  }

  /* ── Header ────────────────────────────────────────────────────────── */
  .receipt-header {
    text-align: center;
    margin-bottom: 1rem;
    padding-bottom: 0.75rem;
    border-bottom: 2px dashed #d1d5db;
  }
  .receipt-header h2 {
    margin: 0 0 0.25rem;
    font-size: 1.15rem;
    font-weight: 700;
    text-transform: uppercase;
    letter-spacing: 0.06em;
    overflow-wrap: break-word;
  }
  .receipt-meta {
    margin: 0;
    font-size: 0.72rem;
    color: #6b7280;
    text-transform: uppercase;
    letter-spacing: 0.08em;
  }

  /* ── Info block ────────────────────────────────────────────────────── */
  .receipt-info {
    display: flex;
    flex-direction: column;
    gap: 0.3rem;
    margin-bottom: 1rem;
    font-size: 0.8rem;
  }
  .info-row {
    display: grid;
    grid-template-columns: auto 1fr;
    gap: 0.75rem;
    align-items: baseline;
  }
  .info-row .label {
    color: #6b7280;
    white-space: nowrap;
  }
  .info-row .value {
    text-align: right;
    font-weight: 600;
    overflow-wrap: break-word;
    min-width: 0;
  }
  .mono {
    font-family: inherit;
  }
  .status-paid { color: #166534; }
  .status-unpaid { color: #b45309; }
  .status-partial { color: #b45309; }
  .status-voided { color: #991b1b; }

  /* ── Items table ───────────────────────────────────────────────────── */
  /* table-layout: fixed with explicit col widths means a long product
     name wraps inside its cell and can never push the qty / price / total
     columns out of alignment. Price and total are nowrap, so "MWK
     12,345.00" can never fall onto a second line and collide with the
     row below. */
  .receipt-items-section {
    margin-bottom: 0.85rem;
  }
  .receipt-items {
    width: 100%;
    border-collapse: collapse;
    table-layout: fixed;
    font-size: 0.8rem;
  }
  .receipt-items .col-item { width: 44%; }
  .receipt-items .col-qty  { width: 12%; }
  .receipt-items .col-num  { width: 22%; }

  .receipt-items th {
    text-align: left;
    font-size: 0.68rem;
    font-weight: 700;
    color: #6b7280;
    text-transform: uppercase;
    letter-spacing: 0.05em;
    border-bottom: 1px solid #e5e7eb;
    padding: 0.35rem 0;
  }
  .receipt-items th.col-qty,
  .receipt-items td.col-qty {
    text-align: center;
  }
  .receipt-items th.col-num,
  .receipt-items td.col-num {
    text-align: right;
    white-space: nowrap;
  }
  .receipt-items td {
    padding: 0.4rem 0;
    border-bottom: 1px dashed #f3f4f6;
    vertical-align: top;
    overflow-wrap: break-word;
    word-break: break-word;
  }
  .receipt-items td.col-qty,
  .receipt-items td.col-num {
    word-break: normal;
  }
  .receipt-items td.col-num.strong {
    font-weight: 600;
  }
  .qty-badge {
    display: inline-block;
    padding: 0.05rem 0.35rem;
    background: #f3f4f6;
    color: #374151;
    border-radius: 4px;
    font-size: 0.72rem;
    font-weight: 700;
    line-height: 1.3;
    white-space: nowrap;
  }

  /* ── Totals block ──────────────────────────────────────────────────── */
  /* grid-template-columns: 1fr auto aligns every label left and every
     value right, no matter how long the value is. This is what stops
     "MWK 12,345.00" from shoving the label off to the left. */
  .receipt-totals {
    padding-top: 0.6rem;
    border-top: 2px dashed #d1d5db;
    display: flex;
    flex-direction: column;
    gap: 0.35rem;
    margin-bottom: 1rem;
  }
  .total-row {
    display: grid;
    grid-template-columns: 1fr auto;
    gap: 0.75rem;
    align-items: baseline;
    font-size: 0.82rem;
  }
  .total-row .label {
    color: #374151;
    min-width: 0;
    overflow-wrap: break-word;
  }
  .total-row .value {
    font-weight: 600;
    text-align: right;
    white-space: nowrap;
  }
  .total-row.change .value {
    color: #166534;
  }
  .total-row.grand {
    margin-top: 0.35rem;
    padding-top: 0.5rem;
    border-top: 1px solid #e5e7eb;
    font-size: 0.95rem;
  }
  .total-row.grand .value {
    font-weight: 800;
    font-size: 1rem;
  }

  /* ── Voided stamp ──────────────────────────────────────────────────── */
  .voided-stamp {
    display: flex;
    flex-direction: column;
    align-items: center;
    gap: 0.15rem;
    padding: 0.6rem;
    border: 2px solid #dc2626;
    border-radius: 8px;
    margin-bottom: 1rem;
    color: #991b1b;
    text-align: center;
    overflow-wrap: break-word;
  }
  .voided-stamp strong {
    font-size: 1.1rem;
    letter-spacing: 0.15em;
    font-weight: 800;
  }
  .voided-stamp span {
    font-size: 0.78rem;
    font-style: italic;
  }

  /* ── Footer ────────────────────────────────────────────────────────── */
  .receipt-footer {
    text-align: center;
    padding-top: 0.6rem;
    border-top: 2px dashed #d1d5db;
    color: #6b7280;
  }
  .receipt-footer p {
    margin: 0.25rem 0;
    font-size: 0.78rem;
  }
  .receipt-footer .small {
    font-size: 0.68rem;
    text-transform: uppercase;
    letter-spacing: 0.08em;
  }

  /* ── Buttons ───────────────────────────────────────────────────────── */
  .btn {
    display: inline-flex;
    align-items: center;
    gap: 0.35rem;
    padding: 0.55rem 1rem;
    border-radius: 8px;
    border: none;
    cursor: pointer;
    font-weight: 500;
    font-size: 0.9rem;
    white-space: nowrap;
  }
  .btn-primary {
    background: var(--primary, #0f6b3e);
    color: white;
  }
  .btn-primary:hover {
    background: var(--primary-dark, #0a4f2e);
  }
  .btn-secondary {
    background: var(--surface, #fff);
    border: 1px solid var(--border, #e5e7eb);
    color: var(--text, #111827);
  }
  .btn-secondary:hover {
    background: var(--background, #f9fafb);
  }
  .btn-danger {
    background: var(--danger, #dc2626);
    color: white;
    border: 1px solid var(--danger, #dc2626);
  }
  .btn-danger:hover {
    background: #b91c1c;
    border-color: #b91c1c;
  }

  /* ── Mobile ────────────────────────────────────────────────────────── */
  @media (max-width: 480px) {
    .receipt-overlay {
      padding: 0;
      align-items: flex-end;
    }
    .receipt-modal {
      border-radius: 16px 16px 0 0;
      max-height: 94dvh;
    }
    .receipt {
      padding: 1rem;
      font-size: 0.82rem;
    }
    .receipt-actions {
      padding: 0.65rem 0.85rem;
    }
    .receipt-actions.bottom {
      flex-wrap: wrap;
    }
    .action-right {
      flex: 1;
      justify-content: flex-end;
    }
    .receipt-items .col-item { width: 40%; }
    .receipt-items .col-qty  { width: 14%; }
    .receipt-items .col-num  { width: 23%; }
  }

  /* ── Print ─────────────────────────────────────────────────────────── */
  @media print {
    .no-print {
      display: none !important;
    }
    .receipt-overlay {
      position: static;
      background: transparent;
      padding: 0;
      display: block;
    }
    .receipt-modal {
      box-shadow: none;
      border-radius: 0;
      max-width: none;
      max-height: none;
      overflow: visible;
    }
    .receipt {
      padding: 0;
      overflow: visible;
      font-size: 11pt;
    }
    /* Hide the rest of the app during print, keep only the receipt. */
    :global(body *) {
      visibility: hidden;
    }
    #receipt-print-area,
    #receipt-print-area * {
      visibility: visible;
    }
    #receipt-print-area {
      position: absolute;
      left: 0;
      top: 0;
      width: 100%;
    }
  }
</style>

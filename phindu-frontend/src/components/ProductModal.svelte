<script>
  import { createEventDispatcher, onMount } from "svelte";
  import { X, Package, TrendingUp, PackagePlus, Clock, Calculator } from "lucide-svelte";
  import API from "../api/api";
  import PriceHistoryModal from "./PriceHistoryModal.svelte";
  import RestockHistoryModal from "./RestockHistoryModal.svelte";
  import RestockModal from "./RestockModal.svelte";

  export let product = null;
  const dispatch = createEventDispatcher();

  let parents = [];
  let loadingParents = true;
  let isVariantMode = false;
  let showHistoryModal = false;
  let showRestockHistoryModal = false;
  let showRestockModal = false;

  let restockPrediction = null;

  // ── Categories ──
  let categories = [];
  let loadingCategories = true;
  let useNewCategory = false;
  let newCategoryName = "";

  // ── Locations (retail / wholesale) ──
  let locations = [];
  let loadingLocations = true;
  let defaultLocationId = null;

  // ── Pack sizes (existing product only) ──
  // For editing, pack sizes live on the product and are edited separately
  // (future step). Here we only let the user pick an existing pack when
  // recording an opening intake.
  let existingPacks = [];
  let selectedPackId = null;

  // ── New-intake entry (create mode or add stock) ──
  let packsReceived = null;       // number of packs received
  let totalOrderCost = null;      // total order cost for the intake
  let intakeNote = "";

  // ── Price tiers ──
  let retailPrice = 0;
  let wholesalePrice = 0;
  let showWholesale = false;

  // ── Legacy fields (kept for compatibility) ──
  let form = {
    name: "",
    category: "",
    type: "variant",
    unit: "piece",
    selling_price: 0,
    purchase_price: 0,
    stock_qty: 0,
    parent_id: null,
    low_stock_threshold: 5,
  };

  if (product) {
    form = {
      name: product.name || "",
      category: product.category || "",
      type: product.type || "variant",
      unit: product.unit || "piece",
      selling_price: product.selling_price || 0,
      purchase_price: product.purchase_price || 0,
      stock_qty: product.stock_qty || 0,
      parent_id: product.parent_id || null,
      low_stock_threshold: product.low_stock_threshold || 5,
    };
    isVariantMode = !!product.parent_id;

    // Seed prices from existing tiers if present
    existingPacks = product.pack_sizes || [];
    const tiers = product.price_tiers || [];
    const retailTier = tiers.find((t) => t.tier === "retail" && !t.pack_size_id);
    const wholesaleTier = tiers.find((t) => t.tier === "wholesale" && !t.pack_size_id);
    if (retailTier) retailPrice = retailTier.price || 0;
    else if (product.selling_price) retailPrice = product.selling_price;
    if (wholesaleTier) {
      wholesalePrice = wholesaleTier.price || 0;
      showWholesale = true;
    }
  }

  // ── Derived: base quantity of the selected pack (pieces per pack) ──
  $: selectedPack = existingPacks.find((p) => p.id === selectedPackId) || null;
  $: basePerPack = selectedPack ? selectedPack.base_quantity : 1;

  // ── Derived: computed unit cost from intake fields (read-only) ──
  $: computedUnitCost =
    packsReceived > 0 && totalOrderCost >= 0
      ? totalOrderCost / (packsReceived * basePerPack)
      : 0;

  // ── Derived: total base units that will be added ──
  $: computedBaseQty =
    packsReceived > 0 ? packsReceived * basePerPack : 0;

  // ── Derived: is this a parent-only product (no price/stock)? ──
  $: isParentProduct = !product && !isVariantMode && !form.parent_id && false;

  onMount(async () => {
    // Load parents
    try {
      const res = await API.get("/products/?parents_only=true");
      parents = res.data.filter((p) => !product || p.id !== product.id);
    } catch (err) {
      console.error("Failed to load parents", err);
    } finally {
      loadingParents = false;
    }

    // Load categories
    try {
      const res = await API.get("/products/categories");
      categories = res.data || [];
    } catch (err) {
      console.error("Failed to load categories", err);
      categories = [];
    } finally {
      loadingCategories = false;
    }

    // Load locations (retail / wholesale)
    try {
      const res = await API.get("/inventory/locations");
      locations = res.data || [];
      const def = locations.find((l) => l.is_default) || locations[0];
      defaultLocationId = def ? def.id : null;
    } catch (err) {
      console.error("Failed to load locations", err);
      locations = [];
    } finally {
      loadingLocations = false;
    }

    // Restock prediction (existing product only)
    if (product && product.id) {
      try {
        const predRes = await API.get(`/products/${product.id}/restock-prediction`);
        restockPrediction = predRes.data;
      } catch (err) {
        console.error("Failed to load restock prediction", err);
      }
    }
  });

  function handleSubmit() {
    const payload = { ...form };

    // Category handling
    if (useNewCategory) {
      const trimmed = newCategoryName.trim();
      if (!trimmed) {
        alert("Please enter a category name");
        return;
      }
      payload.category = trimmed;
    }

    // Validation: variant requires a selling price > 0
    if (payload.parent_id) {
      if (!retailPrice || retailPrice <= 0) {
        alert("Variant requires a retail selling price > 0");
        return;
      }
    }
    if (payload.parent_id === "") payload.parent_id = null;

    // Keep legacy fields in sync with the new inputs for backward compat.
    payload.selling_price = retailPrice || 0;
    payload.purchase_price = computedUnitCost || 0;
    payload.stock_qty = computedBaseQty || 0;

    // Build the new structured payload expected by ProductCreate.
    // Pack sizes: if a pack is selected and this is a create, send it.
    const packSizesForPayload = [];
    const priceTiersForPayload = [];

    // If the user selected a pack (create mode), or defined one previously,
    // include it so the backend can wire the intake/tier correctly.
    if (!product && selectedPackId) {
      const p = existingPacks.find((p) => p.id === selectedPackId);
      if (p) {
        packSizesForPayload.push({
          name: p.name,
          base_quantity: p.base_quantity,
        });
      }
    }

    if (retailPrice > 0) {
      priceTiersForPayload.push({
        tier: "retail",
        price: retailPrice,
        pack_size_id: null,
      });
    }
    if (showWholesale && wholesalePrice > 0) {
      priceTiersForPayload.push({
        tier: "wholesale",
        price: wholesalePrice,
        pack_size_id: null,
      });
    }

    payload.pack_sizes = packSizesForPayload;
    payload.price_tiers = priceTiersForPayload;

    // Intake data for create mode (wired by Products.svelte -> API intake)
    payload._intake = {
      packs_received: packsReceived || 0,
      total_order_cost: totalOrderCost || 0,
      pack_size_id: selectedPackId || null,
      location_id: defaultLocationId,
      note: intakeNote || null,
    };

    dispatch("save", payload);
  }

  function close() {
    dispatch("close");
  }

  function handleKeydown(e) {
    if (
      e.key === "Escape" &&
      !showHistoryModal &&
      !showRestockHistoryModal &&
      !showRestockModal
    ) {
      close();
    }
  }

  function toggleVariantMode() {
    isVariantMode = !isVariantMode;
    if (!isVariantMode) form.parent_id = null;
  }

  function openHistory() {
    showHistoryModal = true;
  }
  function closeHistory() {
    showHistoryModal = false;
  }
  function openRestockHistory() {
    showRestockHistoryModal = true;
  }
  function closeRestockHistory() {
    showRestockHistoryModal = false;
  }
  function openRestock() {
    showRestockModal = true;
  }
  function closeRestock() {
    showRestockModal = false;
  }

  async function handleRestockSaved(event) {
    showRestockModal = false;
    if (event.detail?.product) {
      form.stock_qty = event.detail.product.stock_qty;
    }
    if (product && product.id) {
      try {
        const predRes = await API.get(`/products/${product.id}/restock-prediction`);
        restockPrediction = predRes.data;
      } catch {
        /* ignore */
      }
    }
    dispatch("restocked", event.detail);
  }

  function predictionClass(pred) {
    if (!pred || pred.days_until_restock === null) return "";
    const d = pred.days_until_restock;
    if (d <= 3) return "critical";
    if (d <= 7) return "soon";
    return "ok";
  }

  function predictionText(pred) {
    if (!pred) return "";
    if (pred.days_until_restock === null) return "Not enough data yet";
    const d = pred.days_until_restock;
    if (d < 0) return `Overdue by ${Math.abs(d)} days`;
    if (d === 0) return "Restock today";
    if (d === 1) return "Restock tomorrow";
    return `Restock in ~${d} days`;
  }

  function onCategorySelect(e) {
    const val = e.target.value;
    if (val === "__new__") {
      useNewCategory = true;
      form.category = "";
    } else {
      useNewCategory = false;
      form.category = val;
    }
  }

  // Format unit cost for display
  $: unitCostDisplay =
    computedUnitCost > 0
      ? computedUnitCost.toLocaleString(undefined, {
          minimumFractionDigits: 2,
          maximumFractionDigits: 2,
        })
      : "—";
</script>

<svelte:window on:keydown={handleKeydown} />

<div class="modal-overlay" role="dialog" aria-modal="true" tabindex="-1">
  <div class="modal">
    <div class="modal-header">
      <h2>{product ? "Edit Product" : "Add Product"}</h2>
      <button class="close-btn" on:click={close} type="button" aria-label="Close">
        <X size={20} strokeWidth={2} />
      </button>
    </div>

    <form on:submit|preventDefault={handleSubmit}>
      <!-- ── Identity ── -->
      <div class="form-group">
        <label for="p-name">Name</label>
        <input
          id="p-name"
          bind:value={form.name}
          placeholder="e.g., Sugar, Rice, Cooking Oil"
          required
        />
      </div>

      <div class="form-group">
        <label for="p-category">Category</label>
        {#if loadingCategories}
          <p class="hint">Loading categories...</p>
        {:else if !useNewCategory}
          <select
            id="p-category"
            value={form.category || ""}
            on:change={onCategorySelect}
          >
            <option value="">— No category —</option>
            {#each categories as cat}
              <option value={cat.name}>
                {cat.name} ({cat.count})
              </option>
            {/each}
            <option value="__new__">＋ New category…</option>
          </select>
        {:else}
          <div class="new-cat-row">
            <input
              type="text"
              bind:value={newCategoryName}
              placeholder="New category name"
              autofocus
            />
            <button
              type="button"
              class="btn-cancel-new"
              on:click={() => {
                useNewCategory = false;
                newCategoryName = "";
              }}
            >
              Cancel
            </button>
          </div>
        {/if}
      </div>

      {#if !product}
        <div class="form-group checkbox-group">
          <label class="checkbox-label">
            <input type="checkbox" checked={isVariantMode} on:change={toggleVariantMode} />
            <span>This is a variant of an existing product</span>
          </label>
        </div>
      {/if}

      {#if isVariantMode}
        <div class="form-group">
          <label for="p-parent">Parent Product</label>
          {#if loadingParents}
            <p class="hint">Loading parents...</p>
          {:else if parents.length === 0}
            <p class="hint">No parent products yet. Create a parent first.</p>
          {:else}
            <select id="p-parent" bind:value={form.parent_id} required>
              <option value={null}>-- Select parent --</option>
              {#each parents as p}
                <option value={p.id}>{p.name}</option>
              {/each}
            </select>
            <p class="hint">
              <Package size={12} strokeWidth={2} /> Variants are grouped under their parent in
              listings.
            </p>
          {/if}
        </div>
      {/if}

      <div class="form-row">
        <div class="form-group">
          <label for="p-type">Type</label>
          <select id="p-type" bind:value={form.type}>
            <option value="variant">Variant (piece)</option>
            <option value="bulk">Bulk (weight)</option>
          </select>
        </div>

        <div class="form-group">
          <label for="p-unit">Unit</label>
          <input id="p-unit" bind:value={form.unit} placeholder="piece / kg / g" />
        </div>
      </div>

      <!-- ── Pack + Intake (create mode only) ── -->
      {#if !product}
        <div class="section-divider">
          <span>Stock &amp; Pack</span>
        </div>

        <div class="form-group">
          <label for="p-pack">Pack Size</label>
          <select id="p-pack" bind:value={selectedPackId}>
            <option value={null}>Single pieces (no pack)</option>
            {#each existingPacks as pk}
              <option value={pk.id}>
                {pk.name} ({pk.base_quantity} {form.unit || "units"})
              </option>
            {/each}
          </select>
          <p class="hint">
            Choose how you receive this product. A carton of 12 means one pack = 12 pieces.
          </p>
        </div>

        <div class="form-row">
          <div class="form-group">
            <label for="p-packs-received">
              Quantity Received <span class="label-hint">(packs)</span>
            </label>
            <input
              id="p-packs-received"
              type="number"
              min="0"
              step="1"
              bind:value={packsReceived}
              placeholder="e.g., 5"
            />
          </div>

          <div class="form-group">
            <label for="p-total-cost">
              Total Order Cost <span class="label-hint">(all packs)</span>
            </label>
            <input
              id="p-total-cost"
              type="number"
              min="0"
              step="0.01"
              bind:value={totalOrderCost}
              placeholder="e.g., 60000"
            />
          </div>
        </div>

        <div class="unit-cost-card">
          <div class="unit-cost-head">
            <Calculator size={16} strokeWidth={2} />
            <span>Calculated Unit Cost</span>
          </div>
          <div class="unit-cost-value">
            {unitCostDisplay}
            <span class="per-unit">per {form.unit || "unit"}</span>
          </div>
          {#if computedBaseQty > 0}
            <p class="hint">
              Adds {computedBaseQty} {form.unit || "units"} to stock.
            </p>
          {/if}
        </div>
      {/if}

      <!-- ── Selling prices (retail / wholesale) ── -->
      <div class="section-divider">
        <span>Selling Prices</span>
      </div>

      <div class="form-group">
        <label for="p-retail">
          Retail Price <span class="label-hint">(per {form.unit || "unit"})</span>
        </label>
        <input
          id="p-retail"
          type="number"
          step="0.01"
          min="0"
          bind:value={retailPrice}
        />
      </div>

      <div class="form-group checkbox-group">
        <label class="checkbox-label">
          <input type="checkbox" bind:checked={showWholesale} />
          <span>Also set a wholesale price</span>
        </label>
      </div>

      {#if showWholesale}
        <div class="form-group">
          <label for="p-wholesale">
            Wholesale Price <span class="label-hint">(per {form.unit || "unit"})</span>
          </label>
          <input
            id="p-wholesale"
            type="number"
            step="0.01"
            min="0"
            bind:value={wholesalePrice}
          />
        </div>
      {/if}

      <div class="form-group">
        <label for="p-threshold">Low Stock Alert At</label>
        <input id="p-threshold" type="number" min="0" bind:value={form.low_stock_threshold} />
      </div>

      <!-- ── Edit-mode-only: quick actions + prediction ── -->
      {#if product}
        {#if restockPrediction && restockPrediction.method !== "no_data"}
          <div class="prediction-hint {predictionClass(restockPrediction)}">
            <Clock size={14} strokeWidth={2} />
            <strong>{predictionText(restockPrediction)}</strong>
            {#if restockPrediction.confidence === "high"}
              <span class="confidence-tag">high confidence</span>
            {:else if restockPrediction.confidence === "medium"}
              <span class="confidence-tag">medium confidence</span>
            {:else if restockPrediction.confidence === "low"}
              <span class="confidence-tag">estimated</span>
            {/if}
          </div>
        {/if}

        <div class="quick-actions">
          <button type="button" class="action-card" on:click={openRestock}>
            <PackagePlus size={18} strokeWidth={2} />
            <span>Restock</span>
          </button>
          <button type="button" class="action-card" on:click={openRestockHistory}>
            <Package size={18} strokeWidth={2} />
            <span>Restocks</span>
          </button>
          <button type="button" class="action-card" on:click={openHistory}>
            <TrendingUp size={18} strokeWidth={2} />
            <span>Prices</span>
          </button>
        </div>
      {/if}

      <div class="modal-actions">
        <button type="button" class="btn btn-secondary" on:click={close}>Cancel</button>
        <button type="submit" class="btn btn-primary">Save</button>
      </div>
    </form>
  </div>
</div>

{#if showHistoryModal && product}
  <PriceHistoryModal productId={product.id} on:close={closeHistory} />
{/if}

{#if showRestockHistoryModal && product}
  <RestockHistoryModal productId={product.id} on:close={closeRestockHistory} />
{/if}

{#if showRestockModal && product}
  <RestockModal product={product} on:saved={handleRestockSaved} on:close={closeRestock} />
{/if}

<style>
  .modal-overlay {
    position: fixed;
    inset: 0;
    background: rgba(0, 0, 0, 0.5);
    display: flex;
    align-items: center;
    justify-content: center;
    z-index: 1000;
    padding: 1rem;
  }

  .modal {
    background: var(--surface, #fff);
    border-radius: 12px;
    padding: 1.5rem;
    max-width: 520px;
    width: 100%;
    max-height: 90vh;
    overflow-y: auto;
    box-shadow: 0 20px 25px -5px rgba(0, 0, 0, 0.15);
  }

  .modal-header {
    display: flex;
    justify-content: space-between;
    align-items: center;
    margin-bottom: 1rem;
    gap: 0.5rem;
  }

  .modal-header h2 {
    margin: 0;
    font-size: 1.15rem;
    font-weight: 600;
    color: var(--text, #111827);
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

  .form-group {
    margin-bottom: 0.85rem;
  }

  .form-row {
    display: grid;
    grid-template-columns: 1fr 1fr;
    gap: 0.75rem;
  }

  .section-divider {
    display: flex;
    align-items: center;
    gap: 0.5rem;
    margin: 0.75rem 0 0.6rem;
    font-size: 0.72rem;
    font-weight: 600;
    text-transform: uppercase;
    letter-spacing: 0.05em;
    color: var(--text-light, #6b7280);
  }
  .section-divider::before,
  .section-divider::after {
    content: "";
    flex: 1;
    height: 1px;
    background: var(--border, #e5e7eb);
  }

  .checkbox-group {
    background: var(--background, #f9fafb);
    padding: 0.75rem;
    border-radius: 8px;
  }

  .checkbox-label {
    display: flex;
    align-items: center;
    gap: 0.5rem;
    cursor: pointer;
    font-weight: 500;
    font-size: 0.9rem;
    color: var(--text, #111827);
    margin: 0;
  }
  .checkbox-label input {
    width: auto;
    cursor: pointer;
  }

  label {
    display: block;
    margin-bottom: 0.3rem;
    font-weight: 500;
    font-size: 0.88rem;
    color: var(--text, #111827);
  }

  .label-hint {
    font-weight: 400;
    color: var(--text-light, #6b7280);
    font-size: 0.78rem;
  }

  .hint {
    display: flex;
    align-items: center;
    gap: 0.35rem;
    font-size: 0.8rem;
    color: var(--text-light, #6b7280);
    margin: 0.35rem 0 0;
  }

  input,
  select {
    width: 100%;
    padding: 0.6rem;
    border: 1px solid var(--border, #e5e7eb);
    border-radius: 8px;
    font-size: 0.9rem;
    background: var(--surface, #fff);
    color: var(--text, #111827);
    box-sizing: border-box;
  }
  input:focus,
  select:focus {
    outline: none;
    border-color: var(--primary, #0f6b3e);
    box-shadow: 0 0 0 3px rgba(15, 107, 62, 0.1);
  }

  .new-cat-row {
    display: flex;
    gap: 0.5rem;
  }
  .new-cat-row input {
    flex: 1;
  }
  .btn-cancel-new {
    border: 1px solid var(--border, #e5e7eb);
    background: var(--surface, #fff);
    border-radius: 8px;
    padding: 0 0.75rem;
    font-size: 0.82rem;
    color: var(--text-light, #6b7280);
    cursor: pointer;
    white-space: nowrap;
  }
  .btn-cancel-new:hover {
    color: var(--text, #111827);
    border-color: var(--text-light, #6b7280);
  }

  /* ── Unit cost card ── */
  .unit-cost-card {
    background: linear-gradient(135deg, #f0fdf4 0%, #ecfccb 100%);
    border: 1px solid #bbf7d0;
    border-radius: 10px;
    padding: 0.85rem 1rem;
    margin-bottom: 0.85rem;
  }

  .unit-cost-head {
    display: flex;
    align-items: center;
    gap: 0.4rem;
    font-size: 0.75rem;
    font-weight: 600;
    text-transform: uppercase;
    letter-spacing: 0.05em;
    color: #166534;
    margin-bottom: 0.35rem;
  }

  .unit-cost-value {
    font-size: 1.4rem;
    font-weight: 700;
    color: #14532d;
    line-height: 1.1;
  }

  .per-unit {
    font-size: 0.75rem;
    font-weight: 500;
    color: #166534;
    margin-left: 0.35rem;
  }

  .prediction-hint {
    display: flex;
    align-items: center;
    gap: 0.4rem;
    padding: 0.6rem 0.85rem;
    border-radius: 8px;
    font-size: 0.83rem;
    margin-bottom: 0.75rem;
    font-weight: 500;
    border-left: 3px solid transparent;
  }
  .prediction-hint.critical {
    background: #fee2e2;
    color: #991b1b;
    border-left-color: #dc2626;
  }
  .prediction-hint.soon {
    background: #fef3c7;
    color: #92400e;
    border-left-color: #ea580c;
  }
  .prediction-hint.ok {
    background: #dcfce7;
    color: #166534;
    border-left-color: #16a34a;
  }

  .confidence-tag {
    background: rgba(0, 0, 0, 0.08);
    padding: 0.05rem 0.4rem;
    border-radius: 20px;
    font-size: 0.7rem;
    margin-left: auto;
    font-weight: 600;
    white-space: nowrap;
  }

  .quick-actions {
    display: grid;
    grid-template-columns: repeat(3, 1fr);
    gap: 0.5rem;
    margin: 1rem 0;
    padding: 0.75rem;
    background: var(--background, #f9fafb);
    border-radius: 10px;
  }

  .action-card {
    display: flex;
    flex-direction: column;
    align-items: center;
    gap: 0.35rem;
    padding: 0.7rem;
    background: var(--surface, #fff);
    border: 1px solid var(--border, #e5e7eb);
    border-radius: 8px;
    cursor: pointer;
    font-size: 0.8rem;
    font-weight: 500;
    color: var(--primary, #0f6b3e);
    transition: all 0.15s;
  }
  .action-card:hover {
    border-color: var(--primary, #0f6b3e);
    background: #f0fdf4;
  }

  .modal-actions {
    display: flex;
    justify-content: flex-end;
    gap: 0.6rem;
    margin-top: 1rem;
  }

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

  @media (max-width: 480px) {
    .modal-overlay {
      padding: 0.75rem;
    }
    .modal {
      padding: 1.15rem;
      border-radius: 10px;
    }
    .form-row {
      grid-template-columns: 1fr;
      gap: 0;
    }
    .quick-actions {
      grid-template-columns: 1fr;
    }
    .modal-actions {
      flex-direction: column-reverse;
    }
    .modal-actions .btn {
      width: 100%;
      justify-content: center;
      padding: 0.7rem;
    }
  }
</style>

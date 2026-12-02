<script>
  import { onMount, onDestroy, tick } from "svelte";
  import {
    Search,
    UserPlus,
    ShoppingCart,
    PackageX,
    CheckCircle2,
    Layers,
    ScanBarcode,
    X,
    Wallet,
    CreditCard,
    AlertTriangle,
    ChevronUp,
  } from "lucide-svelte";
  import Layout from "../components/Layout.svelte";
  import CartItem from "../components/CartItem.svelte";
  import Receipt from "../components/Receipt.svelte";
  import API from "../api/api";

  let products = [];
  let customers = [];
  let cart = [];
  let searchTerm = "";
  let loading = false;
  let productsLoading = true;

  // Cash tender / change
  let cashGiven = 0;

  // Scan input refs
  let scanInputEl;

  // Credit mode
  let isCreditSale = false;
  let selectedCustomerId = null;
  let showNewCustomerModal = false;
  let newCustomer = { name: "", phone: "", email: "", address: "" };

  // Customer autocomplete state
  let customerSearch = "";
  let customerDropdownOpen = false;
  const AUTOCOMPLETE_THRESHOLD = 30;

  // Success + receipt
  let checkoutSuccess = false;
  let pendingReceipt = null;
  let showReceipt = false;

  // Variant picker
  let showVariantPicker = false;
  let variantParent = null;
  let variantList = [];
  let loadingVariants = false;

  // Session state
  let sessionActive = true;
  let sessionChecked = false;

  // Mobile cart drawer state
  let mobileCartOpen = false;

  // Modal stack tracking
  let modalHistoryDepth = 0;

  // Toast
  let toast = { visible: false, text: "", kind: "info" };
  let toastTimer = null;

  function showToast(text, kind = "info", ms = 2200) {
    toast = { visible: true, text, kind };
    if (toastTimer) clearTimeout(toastTimer);
    toastTimer = setTimeout(() => (toast = { ...toast, visible: false }), ms);
  }

  // ---- Focus / keyboard management -----------------------------------------
  // Touch detection is done lazily inside a try/catch so it can never
  // throw during component init (which would blank the page).
  let _isTouchDevice = null;
  function isTouchDevice() {
    if (_isTouchDevice !== null) return _isTouchDevice;
    try {
      _isTouchDevice =
        typeof window !== "undefined" &&
        typeof window.matchMedia === "function" &&
        window.matchMedia("(pointer: coarse)").matches === true;
    } catch {
      _isTouchDevice = false;
    }
    return _isTouchDevice;
  }

  function focusScanInput() {
    // On touch devices we never programmatically focus the scan field:
    // that would raise the keyboard over the product grid.
    if (!scanInputEl) return;
    if (isTouchDevice()) return;
    try {
      scanInputEl.focus({ preventScroll: true });
    } catch {
      /* ignore — focus is best-effort */
    }
  }

  async function checkSession() {
    try {
      const res = await API.get("/sessions/current");
      sessionActive = !!(res.data && res.data.id);
    } catch {
      sessionActive = true;
    } finally {
      sessionChecked = true;
    }
  }

  function requestOpenSession() {
    window.dispatchEvent(new CustomEvent("phindu:open-session"));
  }

  function pushModalHistory() {
    if (typeof window === "undefined") return;
    window.history.pushState({ posModal: true }, "");
    modalHistoryDepth += 1;
  }

  function popModalHistory() {
    if (typeof window === "undefined") return;
    if (modalHistoryDepth > 0) {
      modalHistoryDepth -= 1;
      window.history.back();
    }
  }

  function handlePopState() {
    if (showVariantPicker) {
      showVariantPicker = false;
      variantParent = null;
      variantList = [];
      modalHistoryDepth = Math.max(0, modalHistoryDepth - 1);
      return;
    }
    if (showNewCustomerModal) {
      showNewCustomerModal = false;
      modalHistoryDepth = Math.max(0, modalHistoryDepth - 1);
      return;
    }
    if (showReceipt) {
      showReceipt = false;
      pendingReceipt = null;
      checkoutSuccess = false;
      modalHistoryDepth = Math.max(0, modalHistoryDepth - 1);
      return;
    }
    if (mobileCartOpen) {
      mobileCartOpen = false;
      modalHistoryDepth = Math.max(0, modalHistoryDepth - 1);
      return;
    }
  }

  function handleBeforeUnload(e) {
    if (cart.length > 0 && !checkoutSuccess) {
      e.preventDefault();
      e.returnValue = "";
      return "";
    }
  }

  onMount(async () => {
    await checkSession();

    // Load products in ONE call. No per-product prediction fetching.
    try {
      const [productsRes, customersRes] = await Promise.all([
        API.get("/products/?leaf_only=true"),
        API.get("/customers/"),
      ]);
      products = (productsRes.data || []).filter(
        (p) => !p.archived && !p.is_deleted
      );
      customers = customersRes.data || [];
    } catch (err) {
      console.error("Failed to load POS data — falling back", err);
      try {
        const [productsRes, customersRes] = await Promise.all([
          API.get("/products/"),
          API.get("/customers/"),
        ]);
        products = (productsRes.data || []).filter(
          (p) => !p.archived && !p.is_deleted
        );
        customers = customersRes.data || [];
      } catch (err2) {
        console.error("Fallback fetch failed too", err2);
      }
    } finally {
      productsLoading = false;
    }

    window.addEventListener("popstate", handlePopState);
    window.addEventListener("beforeunload", handleBeforeUnload);

    await tick();
    focusScanInput();
  });

  onDestroy(() => {
    if (typeof window === "undefined") return;
    window.removeEventListener("popstate", handlePopState);
    window.removeEventListener("beforeunload", handleBeforeUnload);
    if (toastTimer) clearTimeout(toastTimer);
    // Always release any body scroll lock we may have applied.
    document.body.style.overflow = "";
  });

  // Lock background scroll whenever any overlay is open so that —
  // especially on mobile — the page behind a modal doesn't scroll
  // away under the user's finger while they type in customer details.
  $: if (typeof document !== "undefined") {
    const anyOverlayOpen =
      mobileCartOpen || showNewCustomerModal || showVariantPicker || showReceipt;
    document.body.style.overflow = anyOverlayOpen ? "hidden" : "";
  }

  $: filteredProducts = products.filter((p) =>
    p.name.toLowerCase().includes(searchTerm.trim().toLowerCase())
  );

  $: useCustomerAutocomplete = customers.length >= AUTOCOMPLETE_THRESHOLD;

  $: filteredCustomers = useCustomerAutocomplete
    ? customers.filter((c) => {
        const q = customerSearch.trim().toLowerCase();
        if (!q) return true;
        return (
          (c.name || "").toLowerCase().includes(q) ||
          (c.phone || "").toLowerCase().includes(q)
        );
      })
    : customers;

  $: selectedCustomer = customers.find((c) => c.id === selectedCustomerId) || null;

  function selectCustomer(c) {
    selectedCustomerId = c.id;
    customerSearch = c.name;
    customerDropdownOpen = false;
  }

  function clearCustomer() {
    selectedCustomerId = null;
    customerSearch = "";
  }

  function cartQtyFor(id) {
    return cart.find((i) => i.id === id)?.qty || 0;
  }

  function addToCart(product, qty = 1) {
    if (product.stock_qty <= 0) return;

    const existing = cart.find((item) => item.id === product.id);
    const currentQty = existing?.qty || 0;
    const newQty = currentQty + qty;

    if (newQty > product.stock_qty) {
      showToast(
        `Only ${product.stock_qty} ${product.unit || "unit"} in stock`,
        "warn"
      );
      const capped = product.stock_qty;
      if (capped > currentQty) {
        cart = cart.map((i) =>
          i.id === product.id ? { ...i, qty: capped } : i
        );
      }
      return;
    }

    if (existing) {
      cart = cart.map((i) =>
        i.id === product.id ? { ...i, qty: newQty } : i
      );
    } else {
      cart = [...cart, { ...product, qty }];
    }
    // NOTE: deliberately no scanInputEl.focus() here — adding an item
    // must never summon the on-screen keyboard.
  }

  function updateQty(id, qty) {
    const product = products.find((p) => p.id === id);
    const max = product?.stock_qty ?? qty;
    const clamped = Math.max(1, Math.min(qty, max));
    cart = cart.map((item) =>
      item.id === id ? { ...item, qty: clamped } : item
    );
  }

  function removeFromCart(id) {
    cart = cart.filter((item) => item.id !== id);
  }

  async function handleProductClick(product) {
    if (product.is_parent && product.variant_count > 0) {
      openVariantPicker(product);
    } else if (product.stock_qty > 0) {
      addToCart(product);
    } else {
      showToast("Out of stock", "warn");
    }
  }

  async function openVariantPicker(parent) {
    variantParent = parent;
    showVariantPicker = true;
    pushModalHistory();
    loadingVariants = true;
    try {
      const res = await API.get(`/products/${parent.id}/variants`);
      variantList = (res.data || []).filter((v) => v.stock_qty > 0);
    } catch (err) {
      console.error("Failed to load variants", err);
      variantList = [];
    } finally {
      loadingVariants = false;
    }
  }

  function selectVariant(variant) {
    const full = products.find((p) => p.id === variant.id);
    if (full) addToCart(full);
    closeVariantPicker(true);
  }

  function closeVariantPicker(viaButton = false) {
    showVariantPicker = false;
    variantParent = null;
    variantList = [];
    if (viaButton) popModalHistory();
  }

  $: total = cart.reduce(
    (sum, item) => sum + Number(item.selling_price || 0) * item.qty,
    0
  );

  $: change = Math.max(0, Number(cashGiven || 0) - total);
  $: shortBy = Math.max(0, total - Number(cashGiven || 0));
  $: cashIsEnough = !isCreditSale && Number(cashGiven || 0) >= total;
  $: cartCount = cart.reduce((n, i) => n + i.qty, 0);

  function handleScanKeydown(e) {
    if (e.key !== "Enter") return;
    const raw = (e.target.value || "").trim();
    if (!raw) return;

    const exact = products.find(
      (p) => p.name.toLowerCase() === raw.toLowerCase()
    );
    const partial = products.filter((p) =>
      p.name.toLowerCase().includes(raw.toLowerCase())
    );

    if (exact) {
      addToCart(exact);
      e.target.value = "";
    } else if (partial.length === 1) {
      addToCart(partial[0]);
      e.target.value = "";
    } else if (partial.length > 1) {
      searchTerm = raw;
      e.target.value = "";
      showToast(`${partial.length} matches — pick one`, "info");
    } else {
      showToast(`No product for scan: "${raw}"`, "warn");
      e.target.value = "";
    }
  }

  function handleSearchEnter(e) {
    if (e.key !== "Enter") return;
    const first = filteredProducts.find(
      (p) => p.stock_qty > 0 || p.is_parent
    );
    if (first) {
      addToCart(first);
      searchTerm = "";
    }
  }

  async function checkout() {
    if (cart.length === 0) return;
    if (isCreditSale && !selectedCustomerId) {
      showToast("Please select a customer for credit sale", "warn");
      return;
    }
    loading = true;
    checkoutSuccess = false;

    const saleItems = cart.map((item) => ({ id: item.id, qty: item.qty }));
    const totalAtCheckout = total;
    const tendered = isCreditSale ? 0 : Number(cashGiven || 0);

    try {
      const payload = {
        items: saleItems,
        customer_id: isCreditSale ? selectedCustomerId : null,
        payment_status: isCreditSale ? "unpaid" : "paid",
        amount_paid: isCreditSale ? 0 : totalAtCheckout,
      };

      const res = await API.post("/sales/bulk", payload);
      const saleId = res.data?.sale_id || null;

      const receiptItems = cart.map((i) => ({
        name: i.name,
        qty: i.qty,
        selling_price: i.selling_price,
      }));

      pendingReceipt = {
        sale: {
          id: saleId,
          total_amount: totalAtCheckout,
          payment_status: isCreditSale ? "unpaid" : "paid",
        },
        items: receiptItems,
        change: isCreditSale ? 0 : Math.max(0, tendered - totalAtCheckout),
        amountTendered: isCreditSale ? null : tendered || null,
      };

      cart = [];
      isCreditSale = false;
      selectedCustomerId = null;
      customerSearch = "";
      cashGiven = 0;
      checkoutSuccess = true;
      mobileCartOpen = false;

      refreshProducts();
      checkSession();

      showReceipt = true;
      pushModalHistory();
    } catch (err) {
      showToast(
        "Checkout failed: " + (err.response?.data?.detail || "Unknown error"),
        "error",
        3500
      );
    } finally {
      loading = false;
    }
  }

  async function refreshProducts() {
    try {
      const res = await API.get("/products/?leaf_only=true");
      products = (res.data || []).filter((p) => !p.archived && !p.is_deleted);
    } catch (err) {
      console.error("Silent refresh failed", err);
    }
  }

  function closeReceipt() {
    showReceipt = false;
    pendingReceipt = null;
    checkoutSuccess = false;
    popModalHistory();
    focusScanInput();
  }

  function startNewSale() {
    checkoutSuccess = false;
    focusScanInput();
  }

  async function createCustomer() {
    if (!newCustomer.name) return;
    try {
      const res = await API.post("/customers/", newCustomer);
      customers = [...customers, res.data];
      selectedCustomerId = res.data.id;
      customerSearch = res.data.name;
      showNewCustomerModal = false;
      newCustomer = { name: "", phone: "", email: "", address: "" };
      showToast("Customer added", "success");
      popModalHistory();
    } catch {
      showToast("Failed to create customer", "error");
    }
  }

  function openCustomerModal() {
    showNewCustomerModal = true;
    pushModalHistory();
  }

  function closeCustomerModal() {
    showNewCustomerModal = false;
    popModalHistory();
  }

  function quickCash(amount) {
    cashGiven = Number(cashGiven || 0) + amount;
  }

  function exactCash() {
    cashGiven = total;
  }

  function openMobileCart() {
    mobileCartOpen = true;
    pushModalHistory();
  }

  function closeMobileCart() {
    mobileCartOpen = false;
    popModalHistory();
  }
</script>

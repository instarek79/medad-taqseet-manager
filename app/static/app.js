function toggleSidebar() {
  document.getElementById("sidebar").classList.toggle("open");
}

function openPayment(id, remaining, client) {
  const modal = document.getElementById("paymentModal");
  const form = document.getElementById("paymentForm");
  form.action = `/installments/${id}/pay`;
  document.getElementById("paymentAmount").value = Number(remaining).toFixed(2);
  document.getElementById("paymentAmount").max = remaining;
  document.getElementById("paymentClient").textContent = client;
  modal.classList.add("show");
  setTimeout(() => document.getElementById("paymentAmount").select(), 100);
}

function closePayment(event) {
  if (!event || event.target.id === "paymentModal") {
    document.getElementById("paymentModal")?.classList.remove("show");
  }
}

function updateContractPreview() {
  if (!document.getElementById("totalAmount")) return;
  const original = Number(document.getElementById("originalPrice")?.value || 0);
  const total = Number(document.getElementById("totalAmount")?.value || 0);
  const down = Number(document.getElementById("downPayment")?.value || 0);
  const count = Number(document.getElementById("installmentCount")?.value || 1);
  const financed = Math.max(total - down, 0);
  const profit = total - original;
  const formatter = new Intl.NumberFormat("ar-EG", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  const profitPreview = document.getElementById("profitPreview");
  if (profitPreview) profitPreview.textContent = `${formatter.format(profit)} ج.م`;
  document.getElementById("financedPreview").textContent = `${formatter.format(financed)} ج.م`;
  document.getElementById("monthlyPreview").textContent = `${formatter.format(financed / Math.max(count, 1))} ج.م`;
}

function toggleMobileFields() {
  const isMobile = document.getElementById("itemType")?.value === "mobile";
  const container = document.getElementById("mobileFields");
  if (!container) return;
  container.classList.toggle("show", isMobile);
  ["brand", "model", "ram", "storage", "serialNumber"].forEach((id) => {
    const field = document.getElementById(id);
    if (field) {
      field.required = isMobile;
      if (!isMobile) field.value = "";
    }
  });
}

document.addEventListener("keydown", (event) => {
  if (event.key === "Escape") closePayment();
});

document.addEventListener("DOMContentLoaded", () => {
  toggleMobileFields();
  updateContractPreview();
});

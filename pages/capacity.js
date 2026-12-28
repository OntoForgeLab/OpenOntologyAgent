const panel = document.querySelector(".sim");
const switches = [...panel.querySelectorAll("input")];
const total = panel.querySelector("output strong");
const reset = panel.querySelector("button");

function updateCapacity() {
  let available = 0;
  for (const input of switches) {
    const beds = input.checked ? Number(input.value) : 0;
    input.closest("label").querySelector(".count").textContent = beds;
    available += beds;
  }
  total.textContent = available;
  reset.disabled = switches.every(input => input.checked);
}

panel.addEventListener("change", updateCapacity);
reset.addEventListener("click", () => {
  for (const input of switches) input.checked = true;
  updateCapacity();
});
window.addEventListener("pageshow", updateCapacity);

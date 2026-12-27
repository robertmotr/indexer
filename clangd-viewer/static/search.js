// Search-bar autocomplete: as you type, ask /api/search (which asks
// clangd-index-server's FuzzyFind) and show the matches with kind badges.
const input = document.getElementById("q");
const list = document.getElementById("suggestions");
let selected = -1, timer = null;

function render(results) {
  list.innerHTML = "";
  selected = -1;
  for (const r of results) {
    const li = document.createElement("li");
    const badge = document.createElement("span");
    badge.className = "badge k-" + r.kind.replaceAll(" ", "-");
    badge.textContent = r.kind;
    li.append(badge, " " + r.qname);
    li.onmousedown = () => (location.href = "/sym/" + r.id);
    li.dataset.id = r.id;
    list.append(li);
  }
  list.hidden = results.length === 0;
}

input.addEventListener("input", () => {
  clearTimeout(timer);
  const q = input.value.trim();
  if (!q) return render([]);
  timer = setTimeout(async () => {
    const res = await fetch("/api/search?q=" + encodeURIComponent(q));
    render(await res.json());
  }, 80);
});

input.addEventListener("keydown", (e) => {
  const items = [...list.children];
  if (e.key === "ArrowDown" || e.key === "ArrowUp") {
    e.preventDefault();
    if (!items.length) return;
    selected = (selected + (e.key === "ArrowDown" ? 1 : -1) + items.length) % items.length;
    items.forEach((li, i) => li.classList.toggle("active", i === selected));
  } else if (e.key === "Enter" && selected >= 0) {
    e.preventDefault();
    location.href = "/sym/" + items[selected].dataset.id;
  } else if (e.key === "Escape") {
    render([]);
  }
});

input.addEventListener("blur", () => setTimeout(() => (list.hidden = true), 100));

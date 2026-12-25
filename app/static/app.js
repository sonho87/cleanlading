const $ = (id) => document.getElementById(id);
const PAPERS = ["Commercial invoice", "Packing list", "Bill of lading"];
const chosen = [null, null, null];
let current = null;
let latest = 0;

function el(tag, props = {}, ...children) {
  const node = Object.assign(document.createElement(tag), props);
  node.append(...children);
  return node;
}
const count = (n, one, many) => `${n} ${n === 1 ? one : many}`;
const pick = (status) => current.results.filter((r) => r.status === status);

/* Adding papers */
const slots = PAPERS.map((name, index) => {
  const input = el("input", { type: "file", accept: ".pdf,.xlsx,.xlsm,.xls", multiple: true });
  const note = el("span");
  const slot = el("label", { className: "slot" }, el("strong", { textContent: name }), note, input);
  input.addEventListener("change", () => { add(index, [...input.files]); input.value = ""; });
  for (const type of ["dragover", "dragleave", "drop"]) {
    slot.addEventListener(type, (event) => {
      event.preventDefault();
      slot.classList.toggle("over", type === "dragover");
      if (type === "drop") add(index, [...event.dataTransfer.files]);
    });
  }
  return { slot, note };
});
$("slots").append(...slots.map((s) => s.slot));

function add(index, files) {
  if (!files.length) return;
  chosen[index] = files.shift();
  // Several files at once: the rest go into the empty boxes. The checker works out which paper is which.
  for (let i = 0; i < chosen.length && files.length; i++) if (!chosen[i]) chosen[i] = files.shift();
  $("status").textContent = files.length ? "Only three papers can be checked at once. The extra files were left out." : "";
  drawSlots();
}
function drawSlots() {
  slots.forEach(({ slot, note }, i) => {
    slot.classList.toggle("added", Boolean(chosen[i]));
    note.textContent = chosen[i] ? `${chosen[i].name} added` : "Choose a PDF or Excel file, or drop it here";
  });
}

async function run(request) {
  const mine = ++latest;
  $("status").textContent = "Checking the papers...";
  let data;
  try {
    const response = await request();
    data = await response.json();
    if (!response.ok) throw new Error(typeof data.detail === "string" ? data.detail : "The papers could not be checked.");
  } catch (error) {
    if (mine === latest) $("status").textContent = error instanceof TypeError ? "Could not reach the checker. Is it still running?" : error.message;
    return;
  }
  if (mine !== latest) return; // a newer check has started
  $("status").textContent = "";
  current = data;
  render();
}

function show(report) {
  $("start").hidden = report;
  $("report").hidden = $("again").hidden = !report;
  scrollTo(0, 0);
}

/* Results */
function summaryText() {
  const errors = pick("error").length, unknown = pick("unknown").length;
  if (!current.results.length) return "These papers could not be read";
  if (errors) return `${count(errors, "mistake", "mistakes")} to fix before shipping`;
  if (unknown) return `No mistakes found, but ${count(unknown, "check was", "checks were")} not possible`;
  return "All three papers agree";
}

function finding(result) {
  const button = el("button", { type: "button", className: "finding" },
    el("span", {}, el("strong", { textContent: result.title }), el("small", { textContent: result.where })));
  if (result.status === "error" && result.figures) button.append(el("b", { textContent: `${result.figures.gap.number.replace(/\.0+$/, "")} ${result.figures.gap.unit}` }));
  button.setAttribute("aria-pressed", "false");
  button.addEventListener("click", () => select(result, button, true));
  return button;
}

function render() {
  $("summary").textContent = summaryText();
  const done = pick("error").length + pick("pass").length, papers = Object.keys(current.documents).length;
  const skipped = current.skipped_sheets;
  $("counts").textContent = `${count(done, "check", "checks")} done on ${count(papers, "paper", "papers")}`
    + (skipped.length ? `. Sheets left out: ${skipped.join(", ")}` : "");
  $("note").textContent = "";
  $("file-problems").replaceChildren(...current.file_problems.map((p) => el("li", { textContent: `${p.file}: ${p.message}` })));

  const groups = [];
  for (const [status, title] of [["error", "Fix these"], ["unknown", "Could not check"], ["pass", ""]]) {
    const items = pick(status);
    if (!items.length) continue;
    const list = el("ul", {}, ...items.map((r) => el("li", {}, finding(r))));
    groups.push(status === "pass"
      ? el("details", { className: "group", open: items.length === current.results.length },
          el("summary", { textContent: count(items.length, "check is correct", "checks are correct") }), list)
      : el("section", { className: "group" }, el("h2", { textContent: title }), list));
  }
  $("findings").replaceChildren(...groups);

  const toDo = pick("error").length + pick("unknown").length > 0;
  $("copy").hidden = $("print").hidden = !toDo;
  $("print-list").replaceChildren(
    el("ol", {}, ...pick("error").map((r) => el("li", {}, el("strong", { textContent: `${r.title} (${r.where})` }), el("br"), r.message, el("br"), `To do: ${r.fix}`))),
    ...(pick("unknown").length ? [el("h2", { textContent: "Could not check, please check by hand" }),
      el("ul", {}, ...pick("unknown").map((r) => el("li", { textContent: `${r.title} (${r.where}). ${r.message}` })))] : []));

  const first = $("findings").querySelector(".finding");
  $("detail").hidden = !first;
  show(true);
  if (first) select(current.results[0], first, false);
  $("summary").focus({ preventScroll: true });
}

function figure({ name, number, unit }, extra = "") {
  return el("div", { className: `figure ${extra}` }, el("span", { textContent: name }),
    el("strong", {}, number, " ", el("small", { textContent: unit })));
}

function excelView(doc, items, status) {
  const { sheet, columns, rows } = doc.table;
  const hits = new Set(items.map((i) => i.cell.join(":")));
  const table = el("table", { className: "excel" },
    el("thead", {}, el("tr", {}, el("td"), ...columns.map((c) => el("th", { scope: "col", textContent: c })))),
    el("tbody", {}, ...rows.map((row) => el("tr", {}, el("th", { scope: "row", textContent: row.n }),
      ...row.cells.map((text, i) => el("td", { textContent: text, className: hits.has(`${row.n}:${i + 1}`) ? `hit ${status}` : "" }))))));
  const view = el("div", { className: "window", tabIndex: 0, role: "region", ariaLabel: `${doc.title}, scroll to see the whole sheet` }, table);
  requestAnimationFrame(() => {
    const boxes = [...table.querySelectorAll(".hit")].map((c) => c.getBoundingClientRect()), frame = view.getBoundingClientRect();
    if (!boxes.length) return;
    const middle = (low, high) => (Math.min(...boxes.map((b) => b[low])) + Math.max(...boxes.map((b) => b[high]))) / 2;
    view.scrollTop += middle("top", "bottom") - frame.top - frame.height / 2;
    view.scrollLeft += middle("left", "right") - frame.left - frame.width / 2;
  });
  return el("figure", {}, el("figcaption", {}, doc.title, el("span", { textContent: `Sheet: ${sheet}` })), view);
}

function select(result, button, move) {
  for (const other of $("findings").querySelectorAll(".finding")) other.setAttribute("aria-pressed", String(other === button));
  $("d-title").textContent = result.title;
  const f = result.figures;
  $("figures").replaceChildren(...(f ? [figure(f.a), figure(f.b)] : []), ...(f && result.status === "error" ? [figure(f.gap, "gap")] : []));
  $("d-message").className = result.status;
  $("d-message").textContent = f && result.status === "error" && result.fix ? "" : result.message;
  $("d-message").hidden = !$("d-message").textContent;
  $("d-fix").replaceChildren(...(result.fix ? [el("strong", { textContent: "To do: " }), result.fix] : []));

  const sheets = new Map();
  for (const item of result.evidence) {
    const key = `${item.doc}:${item.page}`;
    if (!sheets.has(key)) sheets.set(key, []);
    sheets.get(key).push(item);
  }
  $("pages").replaceChildren(...[...sheets.values()].map((items) => {
    const doc = current.documents[items[0].doc], page = items[0].page;
    if (doc.table) return excelView(doc, items, result.status);
    const image = el("img", { src: doc.pages[page], alt: `${doc.title}, page ${page + 1}` });
    const sheet = el("div", { className: "sheet" }, image);
    for (const { box: [x0, y0, x1, y1] } of items) {
      const mark = el("div", { className: `mark ${result.status}` });
      Object.assign(mark.style, { left: `${x0 * 100}%`, top: `${y0 * 100}%`, width: `${(x1 - x0) * 100}%`, height: `${(y1 - y0) * 100}%` });
      sheet.append(mark);
    }
    // A window on the real page, moved to the highlighted numbers.
    const view = el("div", { className: "window", tabIndex: 0, role: "region", ariaLabel: `${doc.title}, scroll to see the whole page` }, sheet);
    const middle = (a, b) => (Math.min(...items.map((i) => i.box[a])) + Math.max(...items.map((i) => i.box[b]))) / 2;
    image.addEventListener("load", () => {
      view.scrollTop = middle(1, 3) * image.offsetHeight - view.clientHeight / 2;
      view.scrollLeft = middle(0, 2) * image.offsetWidth - view.clientWidth / 2;
    });
    return el("figure", {}, el("figcaption", {}, doc.title, el("span", { textContent: `Page ${page + 1}` })), view);
  }));
  if (move && matchMedia("(width < 58rem)").matches) $("detail").scrollIntoView({ block: "start" });
}

function correctionList() {
  const lines = ["Shipment paper corrections", ""];
  pick("error").forEach((r, i) => lines.push(`${i + 1}. ${r.title} (${r.where})`, `   ${r.message}`, `   To do: ${r.fix}`, ""));
  const unknown = pick("unknown");
  if (unknown.length) lines.push("Could not check, please check by hand:", ...unknown.map((r) => `- ${r.title} (${r.where}). ${r.message}`), "");
  return lines.join("\n");
}

$("upload").addEventListener("submit", (event) => {
  event.preventDefault();
  const files = chosen.filter(Boolean);
  if (!files.length) { $("status").textContent = "Add at least one paper first."; return; }
  const body = new FormData();
  for (const file of files) body.append("files", file);
  run(() => fetch("/api/check", { method: "POST", body }));
});
$("again").addEventListener("click", () => {
  chosen.fill(null);
  drawSlots();
  show(false);
  slots[0].slot.querySelector("input").focus({ preventScroll: true });
});
$("print").addEventListener("click", () => print());
$("copy").addEventListener("click", async () => {
  try { await navigator.clipboard.writeText(correctionList()); $("note").textContent = "Correction list copied."; }
  catch { $("note").textContent = "Could not copy. Use Print instead."; }
});

drawSlots();
try {
  const samples = await (await fetch("/api/samples")).json();
  $("samples").append(...samples.map((s) => {
    const button = el("button", { type: "button", textContent: s.title });
    button.addEventListener("click", () => run(() => fetch(`/api/samples/${s.id}`)));
    return button;
  }));
} catch { $("status").textContent = "Could not load the made-up shipments."; }

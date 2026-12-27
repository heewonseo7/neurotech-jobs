const $ = id => document.getElementById(id);
const tabs = [["all","All"],["intern","Internships"],["entry","Entry-level"],["experienced","Experienced"],["academic","Academic"],["program","Summer research"],["reu","NSF REU"]];
const pageSize = 30;
let rows = [], selected = "all", page = 1, updated = "", logoDomains = {}, logoAssets = {};
const absentLogos = new Set();
const dateFormatter = new Intl.DateTimeFormat("en-US", {month:"short",day:"numeric",year:"numeric"});
const rowCache = new WeakMap();
let feedReady = false, sortedRows = {latest: [], host: []}, filterKey = "", results = [], renderFrame = 0;
const words = value => value.trim().toLowerCase().split(/\s+/).filter(Boolean);
function setText(node, text) { if (node.textContent !== text) node.textContent = text; }
const el = (tag, cls, text) => {
  const node = document.createElement(tag);
  if (cls) node.className = cls;
  if (text) node.textContent = text;
  return node;
};
// Preserve native select values as a fallback and single source of filter state.
function enhanceSelect(id) {
  const select = $(id), wrapper = select.parentElement;
  const labelNode = wrapper.querySelector("label"), label = labelNode.textContent;
  const trigger = el("button", "filter-trigger");
  trigger.type = "button";
  trigger.setAttribute("aria-haspopup", "listbox");
  trigger.setAttribute("aria-expanded", "false");
  trigger.setAttribute("aria-controls", id + "-menu");
  const value = el("span", "filter-value"), chevron = el("span", "filter-chevron");
  chevron.setAttribute("aria-hidden", "true");
  trigger.append(value, chevron);
  const menu = el("div", "filter-menu");
  menu.id = id + "-menu";
  menu.setAttribute("role", "listbox");
  menu.setAttribute("aria-label", label);
  menu.tabIndex = -1;
  menu.hidden = true;
  let active = 0, buffer = "", typedAt = 0;
  const options = () => Array.from(menu.children);
  function sync() {
    const chosen = select.options[select.selectedIndex];
    value.textContent = chosen?.dataset.short || chosen?.textContent || "";
    trigger.setAttribute("aria-label", label + ": " + (chosen?.textContent || ""));
    trigger.title = chosen?.textContent || "";
    trigger.classList.toggle("is-filtered", select.selectedIndex > 0);
    options().forEach((option, i) => option.setAttribute("aria-selected", String(i === select.selectedIndex)));
  }
  function refresh() {
    const items = Array.from(select.options, (source, i) => {
      const option = el("div", "filter-option", source.textContent);
      option.id = id + "-option-" + i;
      option.dataset.index = String(i);
      option.setAttribute("role", "option");
      return option;
    });
    menu.replaceChildren(...items);
    sync();
  }
  function position() {
    if (menu.hidden) return;
    const box = trigger.getBoundingClientRect();
    const below = innerHeight - box.bottom - 12, above = box.top - 12;
    const width = id === "track" ? innerWidth - box.left - 18 : box.right - 18;
    menu.style.maxWidth = Math.max(box.width, Math.min(340, width)) + "px";
    const up = below < Math.min(menu.scrollHeight + 10, 260) && above > below;
    menu.classList.toggle("opens-up", up);
    menu.style.setProperty("--trigger-offset", (wrapper.getBoundingClientRect().bottom - box.top + 5) + "px");
    menu.style.maxHeight = Math.max(48, Math.min(320, up ? above : below)) + "px";
  }
  function activate(index) {
    const items = options();
    if (!items.length) return;
    active = Math.max(0, Math.min(index, items.length - 1));
    items.forEach((item, i) => item.classList.toggle("is-current", i === active));
    const current = items[active];
    menu.setAttribute("aria-activedescendant", current.id);
    const bounds = current.getBoundingClientRect(), view = menu.getBoundingClientRect();
    if (bounds.top < view.top + 4) menu.scrollTop -= view.top + 4 - bounds.top;
    if (bounds.bottom > view.bottom - 4) menu.scrollTop += bounds.bottom - view.bottom + 4;
  }
  function close(restoreFocus = false) {
    if (menu.hidden) return;
    trigger.setAttribute("aria-expanded", "false");
    menu.hidden = true;
    menu.removeAttribute("aria-activedescendant");
    buffer = "";
    if (restoreFocus) trigger.focus({preventScroll: true});
  }
  function open() {
    if (!menu.hidden) return;
    menu.hidden = false;
    trigger.setAttribute("aria-expanded", "true");
    position();
    menu.focus({preventScroll: true});
    activate(select.selectedIndex);
  }
  function choose(index) {
    if (!select.options[index]) return;
    const changed = select.selectedIndex !== index;
    select.selectedIndex = index;
    sync();
    close(true);
    if (changed) select.dispatchEvent(new Event("change", {bubbles: true}));
  }
  trigger.addEventListener("click", () => menu.hidden ? open() : close(true));
  trigger.addEventListener("keydown", event => {
    if (["ArrowDown", "ArrowUp", "Home", "End"].includes(event.key)) {
      event.preventDefault();
      open();
      if (event.key === "Home") activate(0);
      if (event.key === "End") activate(options().length - 1);
    }
  });
  menu.addEventListener("keydown", event => {
    const key = event.key;
    if (key === "Tab") { close(true); return; }
    if (key === "Escape") { event.preventDefault(); close(true); return; }
    if (["ArrowDown", "ArrowUp", "Home", "End", "Enter", " "].includes(key)) {
      event.preventDefault();
      if (key === "Enter" || key === " ") choose(active);
      else activate(key === "Home" ? 0 : key === "End" ? options().length - 1 : active + (key === "ArrowDown" ? 1 : -1));
      return;
    }
    if (key.length !== 1 || event.ctrlKey || event.metaKey || event.altKey) return;
    event.preventDefault();
    const now = Date.now(), char = key.toLocaleLowerCase();
    buffer = now - typedAt > 700 ? char : buffer + char;
    typedAt = now;
    // Repeated letters cycle through matching options.
    const query = [...buffer].every(c => c === char) ? char : buffer;
    const items = options(), start = query.length === 1 ? active + 1 : active;
    for (let offset = 0; offset < items.length; offset++) {
      const i = (start + offset) % items.length;
      if (items[i].textContent.toLocaleLowerCase().startsWith(query)) { activate(i); break; }
    }
  });
  menu.addEventListener("click", event => {
    const option = event.target.closest("[role=option]");
    if (option) choose(Number(option.dataset.index));
  });
  // Touch/mouse selection should not dismiss the list before click is handled.
  menu.addEventListener("pointerdown", event => { if (event.pointerType === "mouse" && event.target.closest("[role=option]")) event.preventDefault(); });
  document.addEventListener("pointerdown", event => { if (!wrapper.contains(event.target)) close(); });
  wrapper.addEventListener("focusout", event => { if (event.relatedTarget && !wrapper.contains(event.relatedTarget)) close(); });
  window.addEventListener("resize", position);
  select.addEventListener("change", sync);
  labelNode.addEventListener("click", event => { event.preventDefault(); trigger.focus(); });
  wrapper.append(trigger, menu);
  select.hidden = true;
  refresh();
  return {refresh, sync};
}
function link(title, url) {
  const a = el("a", "", title);
  try {
    const u = new URL(url);
    if (["http:", "https:"].includes(u.protocol)) a.href = u.href;
  } catch {}
  return a;
}
function organizationLogo(host) {
  const box = el("div", "logo");
  box.setAttribute("aria-hidden", "true");
  const words = (host || "").match(/[\p{L}\p{N}]+/gu) || ["?"];
  const initials = words.length > 1 ? words.slice(0, 2).map(w => w[0]).join("") : words[0][0];
  box.append(el("span", "logo-fallback", initials.toUpperCase()));
  const domain = Object.hasOwn(logoDomains, host) && logoDomains[host];
  if (typeof domain !== "string" || !/^[a-z0-9-]+(?:\.[a-z0-9-]+)+$/i.test(domain) || absentLogos.has(domain)) return box;
  // A manually verified wordmark takes precedence over a site's favicon.
  const custom = domain === "kaon.bio" ? "logos/kaon.svg" : "";
  const asset = Object.hasOwn(logoAssets, domain) && logoAssets[domain];
  const validAsset = typeof asset === "string" && asset.startsWith(domain + ".") && /\.(png|ico|jpg|gif|webp)$/.test(asset) && !asset.includes("/");
  if (!custom && !validAsset) return box;
  const img = el("img");
  img.alt = "";
  img.loading = "lazy";
  img.decoding = "async";
  img.referrerPolicy = "no-referrer";
  img.style.opacity = "0";
  img.addEventListener("load", () => { if (img.naturalWidth > 1) img.style.opacity = "1"; });
  img.addEventListener("error", () => { absentLogos.add(domain); img.remove(); });
  img.src = custom || logoBase + encodeURIComponent(asset);
  box.append(img);
  return box;
}
function category(r) {
  if (r.kind !== "job") return r.kind;
  return {Intern:"intern",Entry:"entry",Postdoc:"academic",Mid:"experienced",Senior:"experienced"}[r.level] || "academic";
}
function formatDate(s) {
  if (!s) return "";
  const d = new Date(s + "T12:00:00");
  return Number.isNaN(d.getTime()) ? s : dateFormatter.format(d);
}
function deadlinePassed(r) {
  return r.kind === "program" && (r.status === "Deadline passed" || (r.deadline && updated && r.deadline < updated));
}
function deadlineGroup(r) {
  if (r.kind === "job") return 0;
  if (r.kind === "reu") return 3;
  if (deadlinePassed(r) || r.status === "New cycle unverified") return 4;
  return r.deadline ? 1 : 2;
}
function compareLatest(a,b) {
  const g = deadlineGroup(a) - deadlineGroup(b);
  if (g) return g;
  if (a.kind === "job" && b.kind === "job") return (b.posted || b.first_seen || "").localeCompare(a.posted || a.first_seen || "") || a.host.localeCompare(b.host);
  return (a.deadline || "9999").localeCompare(b.deadline || "9999") || a.host.localeCompare(b.host) || a.title.localeCompare(b.title);
}
function indexRows() {
  const index = rows.map(r => ({
    listing: r, category: category(r),
    keyword: [r.title,r.host,r.location,r.track,r.level,r.kind,r.status,...(r.flags || [])].join(" ").toLowerCase(),
    location: [r.location,...(r.flags || [])].join(" ").toLowerCase()
  }));
  sortedRows.latest = index.slice().sort((a,b) => compareLatest(a.listing,b.listing));
  sortedRows.host = index.slice().sort((a,b) => a.listing.host.localeCompare(b.listing.host) || a.listing.title.localeCompare(b.listing.title));
  filterKey = "";
}
function dateDetails(r) {
  if (r.kind === "job") return [r.posted ? formatDate(r.posted) : "Not specified", ["error","empty_pending"].includes(r.source_status) ? "Source check pending" : "", false];
  if (r.kind === "reu") return ["Check program site", "Funding record", false];
  const status = r.status || "";
  if (deadlinePassed(r)) return [r.deadline ? formatDate(r.deadline) : "Deadline passed", "Past deadline; check site", true];
  if (!r.deadline) return ["Check program site", status === "Check website" ? "" : status, false];
  return [formatDate(r.deadline), status === "Deadline listed" ? "" : status, status !== "Deadline listed"];
}
function refreshTabs() {
  for (const b of $("tabs").children) {
    const id = b.dataset.tab;
    const n = rows.filter(r => id === "all" || category(r) === id).length;
    b.setAttribute("aria-pressed", id === selected);
    setText(b.querySelector(".tab-count"), feedReady ? String(n) : "");
    b.hidden = id !== "all" && n === 0;
  }
}
function getListing(r) {
  if (rowCache.has(r)) return rowCache.get(r);
  const row = el("article","listing");
  const role = el("div","role");
  const h = el("h2");
  h.append(link(r.title,r.url));
  const roleText = el("div","role-text");
  roleText.append(h,el("div","company",r.host));
  role.append(organizationLogo(r.host),roleText);
  const location = el("div","location");
  location.append(el("div","primary",r.location || "See listing"));
  const flags = (r.flags || []).map(f=>f.replaceAll("_"," ")).filter(f=>!(r.location || "").toLowerCase().includes(f.toLowerCase()));
  if (flags.length) location.append(el("div","secondary",flags.join(", ")));
  const label = r.kind === "job" ? ({Intern:"Internship",Entry:"Entry-level",Mid:"Mid-level",Senior:"Senior",Postdoc:"Postdoc"}[r.level] || r.level || "Job") : r.kind === "reu" ? "NSF REU" : "Summer research";
  const kind = el("div","type");
  kind.append(el("div","primary",label));
  if (r.track) kind.append(el("div","secondary",r.track));
  const date = el("div","date");
  const [value,desc,uncertain] = dateDetails(r);
  date.append(el("div","primary",value));
  if (desc) date.append(el("div","secondary"+(uncertain?" uncertain":""),desc));
  row.append(role,location,kind,date);
  rowCache.set(r, row);
  return row;
}
function updateList(visible) {
  const list = $("list");
  if (!visible.length) {
    if (list.firstElementChild?.textContent !== "No matching listings.") {
      list.replaceChildren(el("div","empty","No matching listings."));
    }
    return;
  }
  // Reconcile only the current page; nodes shared with the previous result stay mounted.
  visible.forEach((entry, i) => {
    const node = getListing(entry.listing);
    if (list.children[i] !== node) list.insertBefore(node, list.children[i] || null);
  });
  while (list.children.length > visible.length) list.lastElementChild.remove();
}
function render() {
  if (!feedReady) return;
  const q = $("search").value.trim().toLowerCase(), l = $("location-search").value.trim().toLowerCase();
  const t = $("track").value, sort = $("sort").value;
  const key = JSON.stringify([selected, q, l, t, sort]);
  if (key !== filterKey) {
    const keywords = words(q), locations = words(l);
    results = sortedRows[sort].filter(entry =>
      (selected === "all" || entry.category === selected) &&
      (!t || entry.listing.track === t) &&
      keywords.every(word => entry.keyword.includes(word)) &&
      locations.every(word => entry.location.includes(word)));
    filterKey = key;
  }
  const totalPages = Math.max(1, Math.ceil(results.length/pageSize));
  page = Math.max(1, Math.min(page,totalPages));
  setText($("count"), results.length + " " + (results.length === 1 ? "listing" : "listings"));
  $("clear").hidden = selected === "all" && !q && !l && !t && sort === "latest";
  $("pages").hidden = results.length <= pageSize;
  setText($("page-label"), results.length ? ((page-1)*pageSize+1)+"–"+Math.min(page*pageSize,results.length)+" of "+results.length : "");
  $("prev").disabled = page === 1;
  $("next").disabled = page === totalPages;
  updateList(results.slice((page-1)*pageSize,page*pageSize));
}
// Coalesce rapid text edits into at most one update per animation frame.
function scheduleRender() {
  page = 1;
  if (!renderFrame) renderFrame = requestAnimationFrame(() => { renderFrame = 0; render(); });
}
function flushRender() {
  if (renderFrame) cancelAnimationFrame(renderFrame);
  renderFrame = 0;
  render();
}
for (const [id,label] of tabs) {
  const b = el("button","tab");
  b.type = "button";
  b.dataset.tab = id;
  b.append(el("span","",label),el("span","tab-count"));
  b.addEventListener("click",()=>{selected=id;page=1;refreshTabs();flushRender()});
  $("tabs").append(b);
}
refreshTabs();
const trackMenu = enhanceSelect("track"), sortMenu = enhanceSelect("sort");
for (const id of ["search","location-search"]) {
  $(id).addEventListener("input", event => { if (!event.isComposing) scheduleRender(); });
  $(id).addEventListener("compositionend", scheduleRender);
}
for (const id of ["track","sort"]) $(id).addEventListener("change",()=>{page=1;flushRender();});
$("search-form").addEventListener("submit",event=>{event.preventDefault();page=1;flushRender();});
$("clear").addEventListener("click",()=>{
  selected="all";page=1;$("search").value="";$("location-search").value="";$("track").value="";$("sort").value="latest";trackMenu.sync();sortMenu.sync();refreshTabs();flushRender();
});
for (const [id,delta] of [["prev",-1],["next",1]]) $(id).addEventListener("click",()=>{
  page+=delta;flushRender();$("list").scrollIntoView({block:"start"});
});
const remoteFeed = "https://raw.githubusercontent.com/heewonseo7/neurotech-jobs/main/data/opportunities.json";
const local = ["localhost","127.0.0.1"].includes(location.hostname);
const logoBase = local ? "../data/logos/" : "https://raw.githubusercontent.com/heewonseo7/neurotech-jobs/main/data/logos/";
fetch(local?"../data/opportunities.json":remoteFeed,{cache:"no-cache"})
  .then(r=>{if(!r.ok)throw Error("Could not load data");return r.json()})
  .then(data=>{
    if(!Array.isArray(data.listings))throw Error("Invalid feed");
    rows=data.listings;updated=data.updated || "";logoDomains=data.logo_domains || {};logoAssets=data.logo_assets || {};
    indexRows(); feedReady = true;
    $("updated").textContent=updated ? "Updated "+formatDate(updated) : "";
    for(const track of [...new Set(rows.map(r=>r.track).filter(Boolean))].sort()){
      const o=el("option","",track);o.value=track;$("track").append(o);
    }
    trackMenu.refresh();
    for(const d of data.directories||[]) $("directory-links").append(link(d.title,d.website));
    $("directories").hidden=!(data.directories||[]).length;
    refreshTabs();flushRender();
  })
  .catch(()=>{
    $("count").textContent="Listings unavailable";
    $("list").replaceChildren(el("div","empty","Could not load the listings. Refresh or browse the GitHub repository."));
  });

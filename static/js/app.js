/**
 * app.js - Clean, beginner-friendly JavaScript for CamFind (Hardware Drop Box + Web Portal).
 */

(function () {
    "use strict";

    const MAX_IMAGES = 3;
    const MAX_IMAGE_BYTES = 5 * 1024 * 1024;
    const ALLOWED_EXTS = new Set(["jpg", "jpeg", "png", "webp"]);

    const state = {
        currentView: "home",
        activeModalItemId: null,
        selectedFiles: [],
        latestHardwareEvent: null,
        searchTimer: null,
    };

    const $ = (sel) => document.querySelector(sel);
    const $$ = (sel) => document.querySelectorAll(sel);

    function escapeHtml(val) {
        if (val === null || val === undefined) return "";
        return String(val)
            .replace(/&/g, "&amp;")
            .replace(/</g, "&lt;")
            .replace(/>/g, "&gt;")
            .replace(/"/g, "&quot;")
            .replace(/'/g, "&#39;");
    }

    function getStatusBadge(status) {
        const map = {
            Pending: "bg-amber-100 text-amber-800",
            Approved: "bg-indigo-100 text-indigo-900",
            "Claim Submitted": "bg-purple-100 text-purple-800",
            Returned: "bg-emerald-100 text-emerald-800",
            Closed: "bg-slate-200 text-slate-700",
        };
        return map[status] || "bg-slate-200 text-slate-700";
    }

    function placeholderSvg(label = "No photo") {
        return `
            <div class="w-full h-full flex flex-col items-center justify-center bg-slate-100 text-slate-400 p-3">
                <svg class="w-8 h-8 mb-1" fill="none" stroke="currentColor" stroke-width="1.5" viewBox="0 0 24 24">
                    <path stroke-linecap="round" stroke-linejoin="round" d="M2.25 15.75l5.159-5.159a2.25 2.25 0 013.182 0l5.159 5.159m-1.5-1.5l1.409-1.409a2.25 2.25 0 013.182 0l2.909 2.909M3.75 19.5h16.5a1.5 1.5 0 001.5-1.5V6a1.5 1.5 0 00-1.5-1.5H3.75A1.5 1.5 0 002.25 6v12a1.5 1.5 0 001.5 1.5z" />
                </svg>
                <span class="text-xs">${escapeHtml(label)}</span>
            </div>
        `;
    }

    function showToast(msg, type = "info") {
        const toast = document.createElement("div");
        const bg = type === "error" ? "bg-red-700" : type === "success" ? "bg-teal-700" : "bg-indigo-950";
        toast.className = `${bg} text-white px-4 py-2.5 rounded-lg text-sm shadow-lg max-w-xs`;
        toast.textContent = msg;
        $("#toastContainer").appendChild(toast);
        setTimeout(() => toast.remove(), 3500);
    }

    async function apiRequest(url, options = {}) {
        const isForm = options.body instanceof FormData;
        const res = await fetch(url, {
            headers: isForm ? {} : { "Content-Type": "application/json" },
            credentials: "same-origin",
            ...options,
        });
        const data = await res.json().catch(() => ({}));
        if (!res.ok) {
            throw new Error(data.error || "Request failed.");
        }
        return data;
    }

    // -----------------------------------------------------------------------
    // Navigation (4 Clean Tabs)
    // -----------------------------------------------------------------------
    function navigateTo(view, opts = {}) {
        const valid = ["home", "browse", "report", "admin"];
        const target = valid.includes(view) ? view : "home";
        state.currentView = target;

        $$(".view-section").forEach((s) => s.classList.toggle("hidden", s.id !== `view-${target}`));
        $$(".nav-link").forEach((a) => a.classList.toggle("active", a.dataset.nav === target));

        $("#mainNav").classList.add("hidden");
        $("#mainNav").classList.remove("flex");
        $("#mobileMenuBtn").setAttribute("aria-expanded", "false");

        if (window.location.hash !== `#${target}`) {
            history.replaceState(null, "", `#${target}`);
        }

        if (target === "home") loadHome();
        if (target === "browse") loadBrowse();
        if (target === "report") prepareReportForm(opts);
        if (target === "admin") checkAdminSession();

        window.scrollTo({ top: 0, behavior: "smooth" });
    }

    function setupNavigation() {
        $$("[data-nav]").forEach((el) => {
            el.addEventListener("click", (e) => {
                e.preventDefault();
                navigateTo(el.dataset.nav);
            });
        });
        $$("[data-nav-btn]").forEach((btn) => {
            btn.addEventListener("click", () => navigateTo(btn.dataset.navBtn));
        });
        $("#heroReportLostBtn").addEventListener("click", () => navigateTo("report", { reportType: "lost" }));
        $("#heroReportFoundBtn").addEventListener("click", () => navigateTo("report", { reportType: "found" }));

        $("#mobileMenuBtn").addEventListener("click", () => {
            const nav = $("#mainNav");
            const open = nav.classList.contains("hidden");
            nav.classList.toggle("hidden", !open);
            nav.classList.toggle("flex", open);
            $("#mobileMenuBtn").setAttribute("aria-expanded", String(open));
        });
    }

    // -----------------------------------------------------------------------
    // Live Hardware Box Signal Polling
    // -----------------------------------------------------------------------
    async function pollHardwareBox() {
        try {
            const data = await apiRequest("/api/hardware/latest");
            const events = data.events || [];
            const banner = $("#liveHardwareBanner");

            if (events.length > 0) {
                const ev = events[0];
                state.latestHardwareEvent = ev;
                const label = ev.report_type === "found" ? "FOUND" : "LOST";
                $("#liveHardwareText").textContent = `Live from Drop Box: ${label} #${ev.box_code}`;
                banner.classList.remove("hidden");
            } else {
                state.latestHardwareEvent = null;
                banner.classList.add("hidden");
            }

            if (state.currentView === "admin" && !$("#adminWorkspace").classList.contains("hidden")) {
                renderAdminHardwareSignals(events);
            }
        } catch (err) {
            // Silent ignore during polling
        }
    }

    function setupHardwareBanner() {
        $("#liveHardwareFillBtn").addEventListener("click", () => {
            if (!state.latestHardwareEvent) return;
            const ev = state.latestHardwareEvent;
            navigateTo("report", { reportType: ev.report_type, boxCode: ev.box_code });
        });

        $("#liveHardwareDismissBtn").addEventListener("click", async () => {
            if (!state.latestHardwareEvent) return;
            await apiRequest(`/api/hardware/events/${state.latestHardwareEvent.id}/dismiss`, { method: "POST" });
            await pollHardwareBox();
        });
    }

    // -----------------------------------------------------------------------
    // Item Cards
    // -----------------------------------------------------------------------
    function renderItemCard(item) {
        const typeLabel = item.report_type === "found" ? "Found" : "Lost";
        const typeBadge = item.report_type === "found" ? "bg-teal-100 text-teal-800" : "bg-red-100 text-red-800";
        const statusBadge = getStatusBadge(item.status);
        const boxBadge = item.box_code
            ? `<span class="inline-block text-xs font-mono font-semibold px-2 py-0.5 rounded-full bg-teal-50 border border-teal-200 text-teal-800">Drop Box #${escapeHtml(item.box_code)}</span>`
            : "";

        const hasPhoto = item.image_urls && item.image_urls.length > 0;
        const photoHtml = hasPhoto
            ? `<img src="${escapeHtml(item.image_urls[0])}" alt="${escapeHtml(item.title)}" class="w-full h-full object-cover">`
            : placeholderSvg();

        return `
            <article class="item-card-btn cursor-pointer bg-white border border-slate-200 hover:border-indigo-300 rounded-xl overflow-hidden shadow-sm hover:shadow-md transition flex flex-col" data-id="${item.id}">
                <div class="h-44 bg-slate-100 border-b border-slate-200 overflow-hidden">${photoHtml}</div>
                <div class="p-4 flex flex-col gap-2 flex-1">
                    <div class="flex items-center justify-between gap-2 flex-wrap">
                        <div class="flex items-center gap-1.5 flex-wrap">
                            <span class="text-xs font-semibold px-2.5 py-0.5 rounded-full ${typeBadge}">${typeLabel}</span>
                            <span class="text-xs font-semibold px-2.5 py-0.5 rounded-full ${statusBadge}">${escapeHtml(item.status)}</span>
                            ${boxBadge}
                        </div>
                        <span class="text-xs font-mono text-slate-400">${escapeHtml(item.reference_code)}</span>
                    </div>
                    <h3 class="text-base font-bold text-indigo-950">${escapeHtml(item.title)}</h3>
                    <p class="text-xs text-slate-600">${escapeHtml(item.category)} &bull; ${escapeHtml(item.location_zone)} (${escapeHtml(item.location)})</p>
                    <p class="text-sm text-slate-700 line-clamp-2">${escapeHtml(item.description)}</p>
                    <div class="mt-auto pt-2.5 border-t border-slate-100">
                        <span class="text-xs font-semibold text-indigo-900">View / Claim &rarr;</span>
                    </div>
                </div>
            </article>
        `;
    }

    function attachCardClicks(container) {
        container.querySelectorAll(".item-card-btn").forEach((card) => {
            card.addEventListener("click", () => openItemModal(Number(card.dataset.id)));
        });
    }

    // -----------------------------------------------------------------------
    // Home & Browse
    // -----------------------------------------------------------------------
    async function loadHome() {
        try {
            const stats = await apiRequest("/api/stats");
            $("#statTotal").textContent = stats.total_reports;
            $("#statLost").textContent = stats.lost_items;
            $("#statFound").textContent = stats.found_items;
            $("#statReturned").textContent = stats.returned_items;

            const data = await apiRequest("/api/items?limit=3");
            const grid = $("#recentItemsGrid");
            grid.innerHTML = (data.items || []).map(renderItemCard).join("");
            attachCardClicks(grid);
        } catch (err) {
            console.error(err);
        }
    }

    async function loadBrowse() {
        const params = new URLSearchParams();
        const q = $("#searchInput").value.trim();
        const type = $("#filterType").value;
        const cat = $("#filterCategory").value;
        if (q) params.set("q", q);
        if (type) params.set("type", type);
        if (cat) params.set("category", cat);

        try {
            const data = await apiRequest(`/api/items?${params.toString()}`);
            const items = data.items || [];
            const grid = $("#browseItemsGrid");
            const empty = $("#browseEmpty");

            if (!items.length) {
                grid.innerHTML = "";
                empty.classList.remove("hidden");
                return;
            }
            empty.classList.add("hidden");
            grid.innerHTML = items.map(renderItemCard).join("");
            attachCardClicks(grid);
        } catch (err) {
            showToast("Failed to load items.", "error");
        }
    }

    function setupBrowse() {
        $("#searchInput").addEventListener("input", () => {
            clearTimeout(state.searchTimer);
            state.searchTimer = setTimeout(loadBrowse, 250);
        });
        $("#filterType").addEventListener("change", loadBrowse);
        $("#filterCategory").addEventListener("change", loadBrowse);
    }

    // -----------------------------------------------------------------------
    // Report Form + Photo Preview
    // -----------------------------------------------------------------------
    function prepareReportForm(opts = {}) {
        $("#reportForm").classList.remove("hidden");
        $("#reportSuccessCard").classList.add("hidden");
        $("#reportFormError").classList.add("hidden");

        if (opts.reportType === "lost" || opts.reportType === "found") {
            const r = document.querySelector(`input[name="report_type"][value="${opts.reportType}"]`);
            if (r) r.checked = true;
        }
        if (opts.boxCode) {
            $("#reportBoxCode").value = opts.boxCode;
            $("#reportTitle").focus();
        }
    }

    function renderPhotoPreviews() {
        const grid = $("#photoPreviewGrid");
        if (!state.selectedFiles.length) {
            grid.classList.add("hidden");
            grid.innerHTML = "";
            return;
        }
        grid.classList.remove("hidden");
        grid.innerHTML = state.selectedFiles
            .map((file, idx) => `
                <div class="border border-slate-200 rounded-lg overflow-hidden bg-white">
                    <img src="${URL.createObjectURL(file)}" alt="Preview" class="w-full h-20 object-cover">
                    <button type="button" class="remove-photo w-full py-1 text-[11px] font-semibold bg-red-50 text-red-700 hover:bg-red-100" data-idx="${idx}">Remove</button>
                </div>
            `)
            .join("");
        grid.querySelectorAll(".remove-photo").forEach((btn) => {
            btn.addEventListener("click", () => {
                state.selectedFiles.splice(Number(btn.dataset.idx), 1);
                renderPhotoPreviews();
            });
        });
    }

    function setupReportForm() {
        $("#choosePhotosBtn").addEventListener("click", () => $("#reportImagesInput").click());
        $("#reportImagesInput").addEventListener("change", (e) => {
            const errBox = $("#photoErrorBox");
            errBox.classList.add("hidden");
            for (const f of Array.from(e.target.files || [])) {
                if (state.selectedFiles.length >= MAX_IMAGES) {
                    errBox.textContent = "Max 3 photos per report.";
                    errBox.classList.remove("hidden");
                    break;
                }
                const ext = (f.name.split(".").pop() || "").toLowerCase();
                if (!ALLOWED_EXTS.has(ext) || f.size > MAX_IMAGE_BYTES) {
                    errBox.textContent = "Use JPG/PNG/WebP images under 5 MB.";
                    errBox.classList.remove("hidden");
                } else {
                    state.selectedFiles.push(f);
                }
            }
            e.target.value = "";
            renderPhotoPreviews();
        });

        $("#submitAnotherBtn").addEventListener("click", () => {
            $("#reportForm").reset();
            state.selectedFiles = [];
            renderPhotoPreviews();
            prepareReportForm();
        });

        $("#reportForm").addEventListener("submit", async (e) => {
            e.preventDefault();
            const errBox = $("#reportFormError");
            const btn = $("#reportSubmitBtn");
            errBox.classList.add("hidden");

            const fd = new FormData();
            fd.append("report_type", document.querySelector('input[name="report_type"]:checked').value);
            fd.append("title", $("#reportTitle").value.trim());
            fd.append("category", $("#reportCategory").value);
            fd.append("location_zone", $("#reportZone").value);
            fd.append("location", $("#reportLocation").value.trim());
            fd.append("box_code", $("#reportBoxCode").value.trim().toUpperCase());
            fd.append("description", $("#reportDescription").value.trim());
            state.selectedFiles.forEach((f) => fd.append("images", f));

            btn.disabled = true;
            btn.textContent = "Publishing...";
            try {
                const res = await apiRequest("/api/items", { method: "POST", body: fd });
                $("#generatedRefCode").textContent = res.item.reference_code;
                $("#reportForm").classList.add("hidden");
                $("#reportSuccessCard").classList.remove("hidden");

                if (res.matches && res.matches.length > 0) {
                    $("#smartMatchPanel").classList.remove("hidden");
                    $("#smartMatchList").innerHTML = res.matches.map((m) => `
                        <div class="p-3 rounded-lg border border-slate-200 bg-slate-50 flex items-center justify-between gap-3">
                            <div>
                                <strong class="text-sm text-indigo-950">${escapeHtml(m.title)}</strong>
                                <span class="ml-2 text-xs font-semibold px-2 py-0.5 rounded-full bg-teal-100 text-teal-800">${m.match_score}% Match</span>
                                <div class="text-xs text-slate-600 mt-0.5">${escapeHtml(m.match_reason)}</div>
                            </div>
                            <button type="button" class="open-match px-3 py-1 rounded bg-white border border-slate-300 text-xs font-semibold text-indigo-900" data-id="${m.id}">View</button>
                        </div>
                    `).join("");
                    $("#smartMatchList").querySelectorAll(".open-match").forEach((b) => {
                        b.addEventListener("click", () => openItemModal(Number(b.dataset.id)));
                    });
                } else {
                    $("#smartMatchPanel").classList.add("hidden");
                }

                showToast("Report published!", "success");
                await pollHardwareBox();
            } catch (err) {
                errBox.textContent = err.message;
                errBox.classList.remove("hidden");
            } finally {
                btn.disabled = false;
                btn.textContent = "Publish Report";
            }
        });
    }

    // -----------------------------------------------------------------------
    // Item Modal & Claims
    // -----------------------------------------------------------------------
    async function openItemModal(itemId) {
        state.activeModalItemId = itemId;
        $("#itemModal").classList.remove("hidden");
        $("#claimForm").reset();
        $("#claimForm").classList.remove("hidden");
        $("#claimSuccessBox").classList.add("hidden");
        $("#claimErrorBox").classList.add("hidden");
        $("#modalClaimSection").classList.add("hidden");
        $("#modalMatchesSection").classList.add("hidden");

        try {
            const data = await apiRequest(`/api/items/${itemId}`);
            const item = data.item;

            const typeBadge = item.report_type === "found"
                ? `<span class="text-xs font-semibold px-2.5 py-0.5 rounded-full bg-teal-100 text-teal-800">Found</span>`
                : `<span class="text-xs font-semibold px-2.5 py-0.5 rounded-full bg-red-100 text-red-800">Lost</span>`;
            const statusBadge = `<span class="text-xs font-semibold px-2.5 py-0.5 rounded-full ${getStatusBadge(item.status)}">${escapeHtml(item.status)}</span>`;
            const boxBadge = item.box_code
                ? `<span class="text-xs font-mono font-semibold px-2.5 py-0.5 rounded-full bg-teal-50 border border-teal-200 text-teal-800">Drop Box #${escapeHtml(item.box_code)}</span>`
                : "";

            $("#modalBadges").innerHTML = `${typeBadge} ${statusBadge} ${boxBadge}`;
            $("#modalItemTitle").textContent = item.title;
            $("#modalItemRef").textContent = `Reference: ${item.reference_code}`;
            $("#modalCategory").textContent = item.category;
            $("#modalDate").textContent = item.item_date;
            $("#modalZone").textContent = item.location_zone;
            $("#modalLocation").textContent = item.location;
            $("#modalStatus").textContent = item.status;
            $("#modalDescription").textContent = item.description;

            $("#modalMainImageWrap").innerHTML = item.image_urls && item.image_urls.length
                ? `<img src="${escapeHtml(item.image_urls[0])}" alt="${escapeHtml(item.title)}" class="w-full h-full object-contain">`
                : placeholderSvg("No photo uploaded");

            if (item.report_type === "lost" && item.matches && item.matches.length) {
                $("#modalMatchesSection").classList.remove("hidden");
                $("#modalMatchesList").innerHTML = item.matches.map((m) => `
                    <div class="p-2.5 rounded-lg border border-slate-200 bg-slate-50 flex items-center justify-between gap-2 text-xs">
                        <div>
                            <strong class="text-indigo-950">${escapeHtml(m.title)}</strong> (${m.match_score}% match)
                            <div class="text-slate-600">${escapeHtml(m.match_reason)}</div>
                        </div>
                        <button type="button" class="modal-match-btn px-2.5 py-1 rounded bg-white border border-slate-300 font-semibold text-indigo-900" data-id="${m.id}">View</button>
                    </div>
                `).join("");
                $("#modalMatchesList").querySelectorAll(".modal-match-btn").forEach((b) => {
                    b.addEventListener("click", () => openItemModal(Number(b.dataset.id)));
                });
            }

            if (item.report_type === "found" && !["Returned", "Closed"].includes(item.status)) {
                $("#modalClaimSection").classList.remove("hidden");
            }
        } catch (err) {
            showToast(err.message, "error");
            $("#itemModal").classList.add("hidden");
        }
    }

    function setupModal() {
        $("#modalCloseBtn").addEventListener("click", () => $("#itemModal").classList.add("hidden"));
        $("#itemModal").addEventListener("click", (e) => {
            if (e.target === $("#itemModal")) $("#itemModal").classList.add("hidden");
        });

        $("#claimForm").addEventListener("submit", async (e) => {
            e.preventDefault();
            const errBox = $("#claimErrorBox");
            errBox.classList.add("hidden");
            try {
                const res = await apiRequest(`/api/items/${state.activeModalItemId}/claims`, {
                    method: "POST",
                    body: JSON.stringify({
                        ownership_explanation: $("#claimExplanation").value.trim(),
                        claimant_contact: $("#claimContact").value.trim(),
                    }),
                });
                $("#claimRefSpan").textContent = res.claim_reference;
                $("#claimSuccessBox").classList.remove("hidden");
                $("#claimForm").classList.add("hidden");
                $("#modalStatus").textContent = "Claim Submitted";
                showToast("Claim submitted!", "success");
                if (state.currentView === "browse") loadBrowse();
                if (state.currentView === "home") loadHome();
            } catch (err) {
                errBox.textContent = err.message;
                errBox.classList.remove("hidden");
            }
        });
    }

    // -----------------------------------------------------------------------
    // Admin Panel + Live Hardware Box Signals
    // -----------------------------------------------------------------------
    async function checkAdminSession() {
        const res = await apiRequest("/api/admin/session").catch(() => ({ authenticated: false }));
        if (res.authenticated) {
            $("#adminLoginPanel").classList.add("hidden");
            $("#adminWorkspace").classList.remove("hidden");
            $("#adminLogoutBtn").classList.remove("hidden");
            await loadAdminData();
        } else {
            $("#adminLoginPanel").classList.remove("hidden");
            $("#adminWorkspace").classList.add("hidden");
            $("#adminLogoutBtn").classList.add("hidden");
        }
    }

    function renderAdminHardwareSignals(events) {
        const box = $("#adminHardwareSignals");
        if (!events || !events.length) {
            box.innerHTML = `<p class="text-xs text-slate-500">No pending USB box signals. Press LOST/FOUND + code + # on the Arduino box (or click Simulate).</p>`;
            return;
        }
        box.innerHTML = events.map((ev) => {
            const isFound = ev.report_type === "found";
            return `
                <div class="p-3 rounded-lg border ${isFound ? "bg-teal-50 border-teal-200" : "bg-red-50 border-red-200"} flex flex-wrap items-center justify-between gap-2 text-xs">
                    <div>
                        <strong class="${isFound ? "text-teal-900" : "text-red-900"}">${ev.report_type.toUpperCase()} #${escapeHtml(ev.box_code)}</strong>
                        <span class="text-slate-600 ml-2">via ${escapeHtml(ev.source)}</span>
                    </div>
                    <div class="flex gap-2">
                        <button type="button" class="hw-complete-btn px-3 py-1 rounded bg-indigo-900 text-white font-semibold" data-type="${ev.report_type}" data-code="${escapeHtml(ev.box_code)}">
                            Add Item Details &rarr;
                        </button>
                        <button type="button" class="hw-dismiss-btn px-2.5 py-1 rounded border border-slate-300 bg-white text-slate-700" data-id="${ev.id}">
                            Dismiss
                        </button>
                    </div>
                </div>
            `;
        }).join("");

        box.querySelectorAll(".hw-complete-btn").forEach((btn) => {
            btn.addEventListener("click", () => {
                navigateTo("report", { reportType: btn.dataset.type, boxCode: btn.dataset.code });
            });
        });
        box.querySelectorAll(".hw-dismiss-btn").forEach((btn) => {
            btn.addEventListener("click", async () => {
                await apiRequest(`/api/hardware/events/${btn.dataset.id}/dismiss`, { method: "POST" });
                await pollHardwareBox();
            });
        });
    }

    async function loadAdminData() {
        const [itemsRes, claimsRes, hwRes] = await Promise.all([
            apiRequest("/api/admin/items"),
            apiRequest("/api/admin/claims"),
            apiRequest("/api/hardware/latest"),
        ]);

        renderAdminHardwareSignals(hwRes.events || []);

        const tbody = $("#adminItemsTbody");
        const items = itemsRes.items || [];
        tbody.innerHTML = items.map((it) => {
            const thumb = it.image_urls && it.image_urls.length
                ? `<img src="${escapeHtml(it.image_urls[0])}" class="w-10 h-10 rounded object-cover border border-slate-200">`
                : `<div class="w-10 h-10 rounded bg-slate-100 border border-slate-200 text-[10px] flex items-center justify-center text-slate-400">None</div>`;
            const boxTag = it.box_code ? `<span class="ml-1 font-mono text-[11px] bg-teal-50 border border-teal-200 text-teal-800 px-1.5 py-0.5 rounded">Box #${escapeHtml(it.box_code)}</span>` : "";

            return `
                <tr>
                    <td class="py-2.5 px-2">${thumb}</td>
                    <td class="py-2.5 px-2">
                        <strong class="text-indigo-950">${escapeHtml(it.title)}</strong> ${boxTag}
                        <div class="text-xs text-slate-500 font-mono">${escapeHtml(it.reference_code)}</div>
                    </td>
                    <td class="py-2.5 px-2 text-xs uppercase font-semibold">${escapeHtml(it.report_type)}</td>
                    <td class="py-2.5 px-2"><span class="text-xs font-semibold px-2 py-0.5 rounded-full ${getStatusBadge(it.status)}">${escapeHtml(it.status)}</span></td>
                    <td class="py-2.5 px-2">
                        <div class="flex flex-wrap gap-1.5">
                            ${it.status !== "Approved" ? `<button type="button" class="adm-status px-2 py-1 rounded bg-indigo-50 text-indigo-900 text-xs font-semibold" data-id="${it.id}" data-status="Approved">Approve</button>` : ""}
                            ${it.status !== "Returned" ? `<button type="button" class="adm-status px-2 py-1 rounded bg-teal-600 text-white text-xs font-semibold" data-id="${it.id}" data-status="Returned">Mark Returned</button>` : ""}
                            <button type="button" class="adm-del px-2 py-1 rounded bg-red-50 text-red-700 text-xs font-semibold" data-id="${it.id}">Delete</button>
                        </div>
                    </td>
                </tr>
            `;
        }).join("");

        tbody.querySelectorAll(".adm-status").forEach((b) => {
            b.addEventListener("click", async () => {
                await apiRequest(`/api/admin/items/${b.dataset.id}/status`, {
                    method: "PATCH",
                    body: JSON.stringify({ status: b.dataset.status }),
                });
                showToast(`Marked ${b.dataset.status}.`, "success");
                loadAdminData();
            });
        });

        tbody.querySelectorAll(".adm-del").forEach((b) => {
            b.addEventListener("click", async () => {
                await apiRequest(`/api/admin/items/${b.dataset.id}`, { method: "DELETE" });
                showToast("Item deleted.");
                loadAdminData();
            });
        });

        const claims = claimsRes.claims || [];
        const claimsDiv = $("#adminClaimsList");
        if (!claims.length) {
            claimsDiv.innerHTML = `<p class="text-xs text-slate-500">No claims submitted yet.</p>`;
            return;
        }
        claimsDiv.innerHTML = claims.map((c) => `
            <div class="p-3.5 rounded-xl border border-slate-200 bg-slate-50 flex flex-wrap items-center justify-between gap-3 text-xs">
                <div>
                    <strong class="text-indigo-950">${escapeHtml(c.claim_reference)}</strong> &bull; ${escapeHtml(c.item_title)} (${escapeHtml(c.item_reference)})
                    <div class="text-slate-700 mt-1">${escapeHtml(c.ownership_explanation)}</div>
                    ${c.claimant_contact ? `<div class="text-slate-500 mt-0.5">Contact: ${escapeHtml(c.claimant_contact)}</div>` : ""}
                </div>
                <div class="flex items-center gap-2">
                    <span class="font-semibold px-2 py-0.5 rounded-full bg-white border border-slate-200">${escapeHtml(c.claim_status)}</span>
                    ${c.claim_status === "Pending Review" ? `
                        <button type="button" class="adm-claim px-3 py-1 rounded bg-teal-600 text-white font-semibold" data-id="${c.id}" data-status="Verified">Approve &amp; Return</button>
                        <button type="button" class="adm-claim px-3 py-1 rounded bg-red-50 text-red-700 font-semibold" data-id="${c.id}" data-status="Rejected">Reject</button>
                    ` : ""}
                </div>
            </div>
        `).join("");

        claimsDiv.querySelectorAll(".adm-claim").forEach((b) => {
            b.addEventListener("click", async () => {
                await apiRequest(`/api/admin/claims/${b.dataset.id}`, {
                    method: "PATCH",
                    body: JSON.stringify({ status: b.dataset.status }),
                });
                showToast(`Claim ${b.dataset.status}.`, "success");
                loadAdminData();
            });
        });
    }

    function setupAdmin() {
        async function doLogin(u, p) {
            const err = $("#adminLoginError");
            err.classList.add("hidden");
            try {
                await apiRequest("/api/admin/login", { method: "POST", body: JSON.stringify({ username: u, password: p }) });
                showToast("Signed in as Demo Staff.", "success");
                checkAdminSession();
            } catch (e) {
                err.textContent = e.message;
                err.classList.remove("hidden");
            }
        }

        $("#adminLoginForm").addEventListener("submit", (e) => {
            e.preventDefault();
            doLogin($("#adminUsername").value.trim(), $("#adminPassword").value);
        });
        $("#quickDemoAdminBtn").addEventListener("click", () => doLogin("dean_staff", "campusfind-demo"));
        $("#adminLogoutBtn").addEventListener("click", async () => {
            await apiRequest("/api/admin/logout", { method: "POST" });
            checkAdminSession();
        });
        $("#adminRefreshBtn").addEventListener("click", loadAdminData);
        $("#simulateBoxSignalBtn").addEventListener("click", async () => {
            const code = String(Math.floor(1000 + Math.random() * 9000));
            await apiRequest("/api/hardware/event", {
                method: "POST",
                body: JSON.stringify({ report_type: "found", box_code: code, source: "Simulated Box Test" }),
            });
            showToast(`Box signal FOUND #${code} sent!`, "success");
            await pollHardwareBox();
        });
    }

    // -----------------------------------------------------------------------
    // Init
    // -----------------------------------------------------------------------
    function init() {
        setupNavigation();
        setupHardwareBanner();
        setupBrowse();
        setupReportForm();
        setupModal();
        setupAdmin();

        const hash = window.location.hash.replace("#", "");
        navigateTo(hash || "home");

        pollHardwareBox();
        setInterval(pollHardwareBox, 2500);
    }

    document.addEventListener("DOMContentLoaded", init);
})();

/**
 * app.js - Frontend logic for CamFind (Smart Campus Lost & Found Portal).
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
        latestEvent: null,
        lastEventIdSeen: null,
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
            Active: "bg-indigo-100 text-indigo-900",
            "Match Found": "bg-teal-100 text-teal-800",
            "Ready for Pickup": "bg-amber-100 text-amber-800",
            Returned: "bg-emerald-100 text-emerald-800",
            Locked: "bg-red-100 text-red-800",
        };
        return map[status] || "bg-slate-200 text-slate-700";
    }

    function placeholderSvg(label = "CamFind") {
        return `
            <div class="w-full h-full flex flex-col items-center justify-center bg-slate-100 text-slate-400 p-3">
                <svg class="w-8 h-8 mb-1" fill="none" stroke="currentColor" stroke-width="1.5" viewBox="0 0 24 24">
                    <path stroke-linecap="round" stroke-linejoin="round" d="M20.25 7.5l-.625 10.632a2.25 2.25 0 01-2.247 2.118H6.622a2.25 2.25 0 01-2.247-2.118L3.75 7.5M10 11.25h4M3.375 7.5h17.25c.621 0 1.125-.504 1.125-1.125v-1.5c0-.621-.504-1.125-1.125-1.125H3.375c-.621 0-1.125.504-1.125 1.125v1.5c0 .621.504 1.125 1.125 1.125z" />
                </svg>
                <span class="text-xs font-medium">${escapeHtml(label)}</span>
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
            ...options,
        });
        const data = await res.json().catch(() => ({}));
        if (!res.ok) throw new Error(data.error || "Request failed.");
        return data;
    }

    // -----------------------------------------------------------------------
    // Navigation
    // -----------------------------------------------------------------------
    function navigateTo(view) {
        const valid = ["home", "browse", "report"];
        const target = valid.includes(view) ? view : "home";
        state.currentView = target;

        $$(".view-section").forEach((s) => s.classList.toggle("hidden", s.id !== `view-${target}`));
        $$(".nav-link[data-nav]").forEach((a) => a.classList.toggle("active", a.dataset.nav === target));

        $("#mainNav").classList.add("hidden");
        $("#mainNav").classList.remove("flex");
        $("#mobileMenuBtn").setAttribute("aria-expanded", "false");

        if (window.location.hash !== `#${target}`) {
            history.replaceState(null, "", `#${target}`);
        }

        if (target === "home") loadHome();
        if (target === "browse") loadBrowse();
        if (target === "report") {
            $("#reportForm").classList.remove("hidden");
            $("#reportSuccessCard").classList.add("hidden");
        }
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
        $("#mobileMenuBtn").addEventListener("click", () => {
            const nav = $("#mainNav");
            const open = nav.classList.contains("hidden");
            nav.classList.toggle("hidden", !open);
            nav.classList.toggle("flex", open);
            $("#mobileMenuBtn").setAttribute("aria-expanded", String(open));
        });
    }

    // -----------------------------------------------------------------------
    // Live Hardware Polling + Demo Simulator + Roll-No Check
    // -----------------------------------------------------------------------
    async function pollHardwareBox() {
        try {
            const data = await apiRequest("/api/hardware/latest");
            const events = data.events || [];
            const banner = $("#liveHardwareBanner");

            if (events.length > 0) {
                const ev = events[0];
                state.latestEvent = ev;
                $("#liveHardwareText").textContent = ev.summary;
                banner.classList.remove("hidden");

                if (state.lastEventIdSeen !== ev.id) {
                    state.lastEventIdSeen = ev.id;
                    if (state.currentView === "home") loadHome();
                    if (state.currentView === "browse") loadBrowse();
                }
            } else {
                state.latestEvent = null;
                banner.classList.add("hidden");
            }
        } catch (err) {
            // Silent during polling
        }
    }

    function setupHardwareControls() {
        $("#liveHardwareViewBtn").addEventListener("click", () => {
            if (state.latestEvent && state.latestEvent.item_id) {
                openItemModal(state.latestEvent.item_id);
            } else {
                navigateTo("browse");
            }
        });

        $("#liveHardwareDismissBtn").addEventListener("click", async () => {
            if (!state.latestEvent) return;
            await apiRequest(`/api/hardware/events/${state.latestEvent.id}/dismiss`, { method: "POST" });
            await pollHardwareBox();
        });

        $("#homeRollCheckForm").addEventListener("submit", async (e) => {
            e.preventDefault();
            const roll = $("#homeRollCheckInput").value.trim();
            const resultBox = $("#homeRollCheckResult");
            if (!roll) return;

            try {
                const data = await apiRequest(`/api/my-matches?roll_no=${encodeURIComponent(roll)}`);
                const reports = data.reports || [];
                resultBox.classList.remove("hidden");

                if (!reports.length) {
                    resultBox.innerHTML = `<div class="text-indigo-200">No Lost reports found for Roll No. <strong class="font-mono">${escapeHtml(data.roll_no)}</strong>.</div>`;
                    return;
                }

                resultBox.innerHTML = reports
                    .map((r) => {
                        if (r.pickup_code) {
                            return `
                                <div class="bg-emerald-900/70 border border-emerald-400/60 rounded-xl p-3 flex flex-wrap items-center justify-between gap-2">
                                    <div>
                                        <span class="font-bold text-emerald-300">MATCH FOUND!</span>
                                        <span>${escapeHtml(r.title)} (${escapeHtml(r.reference_code)}) matched ${escapeHtml(r.matched_found_ref || "")}.</span>
                                    </div>
                                    <div class="bg-white text-indigo-950 px-3 py-1 rounded-lg font-mono font-bold text-sm shadow-sm">
                                        Pickup Code: ${escapeHtml(r.pickup_code)}
                                    </div>
                                </div>
                            `;
                        }
                        return `
                            <div class="bg-indigo-900/70 border border-indigo-700 rounded-xl p-2.5 flex items-center justify-between gap-2">
                                <span>${escapeHtml(r.title)} (${escapeHtml(r.reference_code)})</span>
                                <span class="px-2 py-0.5 rounded bg-indigo-800 text-indigo-100">${escapeHtml(r.status)}</span>
                            </div>
                        `;
                    })
                    .join("");
            } catch (err) {
                showToast(err.message, "error");
            }
        });

        $("#simLostPenBtn").addEventListener("click", async () => {
            try {
                const res = await apiRequest("/api/hardware/drop", {
                    method: "POST",
                    body: JSON.stringify({
                        report_type: "lost",
                        preset_code: "1",
                        zone_code: "2",
                        roll_no: "3045",
                    }),
                });
                if (res.pickup_code) {
                    showToast(`Auto-Matched! Pickup Code: ${res.pickup_code}`, "success");
                } else {
                    showToast("LOST logged (#3045, hidden zone saved).", "info");
                }
                $("#homeRollCheckInput").value = "3045";
                await pollHardwareBox();
                await loadHome();
            } catch (err) {
                showToast(err.message, "error");
            }
        });

        $("#simFoundPenBtn").addEventListener("click", async () => {
            try {
                const res = await apiRequest("/api/hardware/drop", {
                    method: "POST",
                    body: JSON.stringify({
                        report_type: "found",
                        preset_code: "1",
                        zone_code: "2",
                    }),
                });
                showToast(res.message, "success");
                await pollHardwareBox();
                await loadHome();
            } catch (err) {
                showToast(err.message, "error");
            }
        });

        $("#simVerifyForm").addEventListener("submit", async (e) => {
            e.preventDefault();
            const code = $("#simPickupInput").value.trim();
            if (!code) return;
            try {
                const res = await apiRequest("/api/hardware/verify-pickup", {
                    method: "POST",
                    body: JSON.stringify({ pickup_code: code }),
                });
                $("#simPickupInput").value = "";
                showToast(`Verified! ${res.title} marked Returned.`, "success");
                await pollHardwareBox();
                await loadHome();
            } catch (err) {
                showToast(err.message, "error");
            }
        });
    }

    // -----------------------------------------------------------------------
    // Delete Item Helper (Used on Browse Cards & Item Modal)
    // -----------------------------------------------------------------------
    async function handleDeleteItem(itemId, refCode) {
        if (!window.confirm(`Delete ${refCode || "this item"}? This cannot be undone.`)) {
            return false;
        }
        try {
            const res = await apiRequest(`/api/items/${itemId}`, { method: "DELETE" });
            showToast(res.message || "Item deleted.", "success");
            await pollHardwareBox();
            if (state.currentView === "browse") await loadBrowse();
            if (state.currentView === "home") await loadHome();
            return true;
        } catch (err) {
            showToast(err.message, "error");
            return false;
        }
    }

    // -----------------------------------------------------------------------
    // Item Cards
    // -----------------------------------------------------------------------
    function renderItemCard(item, showDelete = false) {
        const typeLabel = item.report_type === "found" ? "Found" : "Lost";
        const typeBadge = item.report_type === "found" ? "bg-teal-100 text-teal-800" : "bg-red-100 text-red-800";
        const statusBadge = getStatusBadge(item.status);
        const boxBadge = item.box_code
            ? `<span class="inline-block text-xs font-mono font-semibold px-2 py-0.5 rounded-full bg-teal-50 border border-teal-200 text-teal-800">Box #${escapeHtml(item.box_code)}</span>`
            : "";

        const hasPhoto = item.image_urls && item.image_urls.length > 0;
        const photoHtml = hasPhoto
            ? `<img src="${escapeHtml(item.image_urls[0])}" alt="${escapeHtml(item.title)}" class="w-full h-full object-cover group-hover:scale-105 transition duration-300">`
            : placeholderSvg(item.box_code ? `Box #${item.box_code}` : "No photo");

        let actionLabel = "View Details &rarr;";
        if (item.report_type === "found" && item.status === "Active") {
            actionLabel = "Verify Zone &amp; Claim &rarr;";
        } else if (item.status === "Locked") {
            actionLabel = "Locked (2 Wrong Tries)";
        }

        const deleteBtnHtml = showDelete
            ? `<button type="button" class="card-delete-btn px-2.5 py-1 rounded-md bg-red-50 hover:bg-red-100 text-red-700 border border-red-200 text-[11px] font-semibold transition" data-id="${item.id}" data-ref="${escapeHtml(item.reference_code)}">Delete</button>`
            : `<span class="text-[11px] text-slate-400">${escapeHtml(item.item_date)}</span>`;

        return `
            <article class="group item-card-btn cursor-pointer bg-white border border-slate-200 hover:border-indigo-300 rounded-xl overflow-hidden shadow-sm hover:shadow-md hover:-translate-y-0.5 transition flex flex-col" data-id="${item.id}">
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
                    <p class="text-xs text-slate-600">${escapeHtml(item.category)} &bull; <span class="text-teal-700 font-medium">Zone Hidden</span></p>
                    <p class="text-sm text-slate-700 line-clamp-2">${escapeHtml(item.description)}</p>
                    <div class="mt-auto pt-2.5 border-t border-slate-100 flex items-center justify-between gap-2">
                        <span class="text-xs font-semibold text-indigo-900">${actionLabel}</span>
                        ${deleteBtnHtml}
                    </div>
                </div>
            </article>
        `;
    }

    function attachCardClicks(container) {
        container.querySelectorAll(".item-card-btn").forEach((card) => {
            card.addEventListener("click", () => openItemModal(Number(card.dataset.id)));
        });
        container.querySelectorAll(".card-delete-btn").forEach((btn) => {
            btn.addEventListener("click", (e) => {
                e.stopPropagation();
                handleDeleteItem(Number(btn.dataset.id), btn.dataset.ref);
            });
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

            const pct = stats.recovery_rate || 0;
            $("#heroRecoveryPct").textContent = `${pct}% Recovered`;
            $("#heroRecoveryBar").style.width = `${pct}%`;
            $("#heroActiveCount").textContent = stats.active_items ?? 0;

            const data = await apiRequest("/api/items?limit=3");
            const grid = $("#recentItemsGrid");
            grid.innerHTML = (data.items || []).map((it) => renderItemCard(it, false)).join("");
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
        const status = $("#filterStatus").value;
        const sort = $("#filterSort").value;
        if (q) params.set("q", q);
        if (type) params.set("type", type);
        if (cat) params.set("category", cat);
        if (status) params.set("status", status);
        if (sort) params.set("sort", sort);

        try {
            const data = await apiRequest(`/api/items?${params.toString()}`);
            const items = data.items || [];
            const grid = $("#browseItemsGrid");
            const empty = $("#browseEmpty");
            $("#browseResultCount").textContent = `Showing ${items.length} item${items.length === 1 ? "" : "s"}`;

            if (!items.length) {
                grid.innerHTML = "";
                empty.classList.remove("hidden");
                return;
            }
            empty.classList.add("hidden");
            grid.innerHTML = items.map((it) => renderItemCard(it, true)).join("");
            attachCardClicks(grid);
        } catch (err) {
            showToast("Failed to load items.", "error");
        }
    }

    function updateQuickPills(activeKey) {
        $$(".quick-pill").forEach((b) => {
            const on = b.dataset.quick === activeKey;
            b.className = on
                ? "quick-pill px-3 py-1 rounded-full text-xs font-semibold bg-indigo-900 text-white"
                : "quick-pill px-3 py-1 rounded-full text-xs font-semibold bg-slate-100 text-slate-700 hover:bg-slate-200";
        });
    }

    function setupBrowse() {
        $("#searchInput").addEventListener("input", () => {
            clearTimeout(state.searchTimer);
            state.searchTimer = setTimeout(loadBrowse, 250);
        });
        $("#filterType").addEventListener("change", () => {
            updateQuickPills($("#filterType").value || "all");
            loadBrowse();
        });
        $("#filterCategory").addEventListener("change", loadBrowse);
        $("#filterStatus").addEventListener("change", loadBrowse);
        $("#filterSort").addEventListener("change", loadBrowse);

        $$(".quick-pill").forEach((btn) => {
            btn.addEventListener("click", () => {
                const q = btn.dataset.quick;
                updateQuickPills(q);
                if (q === "all") {
                    $("#filterType").value = "";
                    $("#filterStatus").value = "";
                } else if (q === "lost" || q === "found") {
                    $("#filterType").value = q;
                    $("#filterStatus").value = "";
                } else if (q === "returned") {
                    $("#filterType").value = "";
                    $("#filterStatus").value = "Returned";
                }
                loadBrowse();
            });
        });

        $("#clearFiltersBtn").addEventListener("click", () => {
            $("#searchInput").value = "";
            $("#filterType").value = "";
            $("#filterCategory").value = "";
            $("#filterStatus").value = "";
            $("#filterSort").value = "newest";
            updateQuickPills("all");
            loadBrowse();
        });
    }

    // -----------------------------------------------------------------------
    // Report Online Form
    // -----------------------------------------------------------------------
    function updateTypeCards() {
        const type = document.querySelector('input[name="report_type"]:checked').value;
        $("#reportRollWrap").classList.toggle("hidden", type !== "lost");
        $("#typeLabelLost").className =
            type === "lost"
                ? "flex items-center gap-2 px-3 py-2.5 border-2 border-red-400 rounded-lg cursor-pointer bg-red-50/70 transition"
                : "flex items-center gap-2 px-3 py-2.5 border border-slate-300 rounded-lg cursor-pointer bg-slate-50 transition";
        $("#typeLabelFound").className =
            type === "found"
                ? "flex items-center gap-2 px-3 py-2.5 border-2 border-teal-500 rounded-lg cursor-pointer bg-teal-50/70 transition"
                : "flex items-center gap-2 px-3 py-2.5 border border-slate-300 rounded-lg cursor-pointer bg-slate-50 transition";
    }

    function addSelectedFiles(fileList) {
        const errBox = $("#photoErrorBox");
        errBox.classList.add("hidden");
        for (const f of Array.from(fileList || [])) {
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
        renderPhotoPreviews();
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
        $$('input[name="report_type"]').forEach((r) => r.addEventListener("change", updateTypeCards));
        updateTypeCards();

        $("#choosePhotosBtn").addEventListener("click", () => $("#reportImagesInput").click());
        $("#reportImagesInput").addEventListener("change", (e) => {
            addSelectedFiles(e.target.files);
            e.target.value = "";
        });

        const dropZone = $("#photoDropZone");
        dropZone.addEventListener("dragover", (e) => {
            e.preventDefault();
            dropZone.classList.add("drop-zone-active");
        });
        dropZone.addEventListener("dragleave", () => dropZone.classList.remove("drop-zone-active"));
        dropZone.addEventListener("drop", (e) => {
            e.preventDefault();
            dropZone.classList.remove("drop-zone-active");
            addSelectedFiles(e.dataTransfer.files);
        });

        $("#submitAnotherBtn").addEventListener("click", () => {
            $("#reportForm").reset();
            updateTypeCards();
            state.selectedFiles = [];
            renderPhotoPreviews();
            $("#reportForm").classList.remove("hidden");
            $("#reportSuccessCard").classList.add("hidden");
            $("#reportAutoMatchBox").classList.add("hidden");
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
            fd.append("roll_no", $("#reportRollNo").value.trim());
            fd.append("description", $("#reportDescription").value.trim());
            state.selectedFiles.forEach((f) => fd.append("images", f));

            btn.disabled = true;
            btn.textContent = "Publishing...";
            try {
                const res = await apiRequest("/api/items", { method: "POST", body: fd });
                $("#generatedRefCode").textContent = res.item.reference_code;
                $("#reportForm").classList.add("hidden");
                $("#reportSuccessCard").classList.remove("hidden");

                if (res.matched && res.pickup_code) {
                    $("#reportSuccessTitle").textContent = "Published & Auto-Matched!";
                    $("#reportMatchPickupCode").textContent = res.pickup_code;
                    $("#reportAutoMatchBox").classList.remove("hidden");
                    showToast(`Auto-Match! Pickup Code: ${res.pickup_code}`, "success");
                } else {
                    $("#reportSuccessTitle").textContent = res.matched ? "Published & Auto-Matched!" : "Published!";
                    $("#reportAutoMatchBox").classList.add("hidden");
                    showToast(res.message || "Published!", "success");
                }
            } catch (err) {
                errBox.textContent = err.message;
                errBox.classList.remove("hidden");
            } finally {
                btn.disabled = false;
                btn.textContent = "Publish Now";
            }
        });
    }

    // -----------------------------------------------------------------------
    // Item Modal: Claim, Mark Returned & Delete
    // -----------------------------------------------------------------------
    async function openItemModal(itemId) {
        state.activeModalItemId = itemId;
        $("#itemModal").classList.remove("hidden");
        $("#claimForm").reset();
        $("#claimForm").classList.remove("hidden");
        $("#claimSuccessBox").classList.add("hidden");
        $("#claimErrorBox").classList.add("hidden");
        $("#modalClaimSection").classList.add("hidden");
        $("#modalLockedNotice").classList.add("hidden");
        $("#modalMatchedNotice").classList.add("hidden");
        $("#modalAttemptHint").classList.add("hidden");
        $("#modalThumbnails").classList.add("hidden");

        try {
            const data = await apiRequest(`/api/items/${itemId}`);
            const item = data.item;

            const typeBadge = item.report_type === "found"
                ? `<span class="text-xs font-semibold px-2.5 py-0.5 rounded-full bg-teal-100 text-teal-800">Found</span>`
                : `<span class="text-xs font-semibold px-2.5 py-0.5 rounded-full bg-red-100 text-red-800">Lost</span>`;
            const statusBadge = `<span class="text-xs font-semibold px-2.5 py-0.5 rounded-full ${getStatusBadge(item.status)}">${escapeHtml(item.status)}</span>`;
            const boxBadge = item.box_code
                ? `<span class="text-xs font-mono font-semibold px-2.5 py-0.5 rounded-full bg-teal-50 border border-teal-200 text-teal-800">Box #${escapeHtml(item.box_code)}</span>`
                : "";

            $("#modalBadges").innerHTML = `${typeBadge} ${statusBadge} ${boxBadge}`;
            $("#modalItemTitle").textContent = item.title;
            $("#modalItemRef").textContent = `Reference: ${item.reference_code}`;
            $("#modalCategory").textContent = item.category;
            $("#modalDate").textContent = item.item_date;
            $("#modalStatus").textContent = item.status;
            $("#modalDescription").textContent = item.description;
            $("#modalDeleteBtn").dataset.ref = item.reference_code;
            $("#modalReturnBtn").classList.toggle("hidden", item.status === "Returned");

            const urls = item.image_urls || [];
            $("#modalMainImageWrap").innerHTML = urls.length
                ? `<img id="modalMainImg" src="${escapeHtml(urls[0])}" alt="${escapeHtml(item.title)}" class="w-full h-full object-contain">`
                : placeholderSvg(item.box_code ? `Box #${item.box_code}` : "No photo");

            if (urls.length > 1) {
                const thumbs = $("#modalThumbnails");
                thumbs.classList.remove("hidden");
                thumbs.innerHTML = urls
                    .map((u, idx) => `
                        <button type="button" class="modal-thumb border-2 ${idx === 0 ? "border-indigo-900" : "border-slate-200"} rounded-lg overflow-hidden w-16 h-12 shrink-0" data-url="${escapeHtml(u)}">
                            <img src="${escapeHtml(u)}" alt="Thumb ${idx + 1}" class="w-full h-full object-cover">
                        </button>
                    `)
                    .join("");
                thumbs.querySelectorAll(".modal-thumb").forEach((btn) => {
                    btn.addEventListener("click", () => {
                        $("#modalMainImg").src = btn.dataset.url;
                        thumbs.querySelectorAll(".modal-thumb").forEach((b) => {
                            b.classList.toggle("border-indigo-900", b === btn);
                            b.classList.toggle("border-slate-200", b !== btn);
                        });
                    });
                });
            }

            if (item.failed_attempts === 1 && item.status === "Active") {
                const hint = $("#modalAttemptHint");
                hint.textContent = "Security Warning: 1 incorrect campus zone attempt has already been logged on this item. 1 attempt remains before lock.";
                hint.classList.remove("hidden");
            }

            if (item.status === "Locked") {
                $("#modalLockedNotice").classList.remove("hidden");
            } else if (item.status === "Match Found") {
                $("#modalMatchedNotice").classList.remove("hidden");
            } else if (item.report_type === "found" && item.status === "Active") {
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

        $("#modalDeleteBtn").addEventListener("click", async () => {
            if (!state.activeModalItemId) return;
            const deleted = await handleDeleteItem(state.activeModalItemId, $("#modalDeleteBtn").dataset.ref);
            if (deleted) $("#itemModal").classList.add("hidden");
        });

        $("#modalReturnBtn").addEventListener("click", async () => {
            if (!state.activeModalItemId) return;
            try {
                const res = await apiRequest(`/api/items/${state.activeModalItemId}/return`, { method: "POST" });
                showToast(res.message || "Marked Returned.", "success");
                $("#modalStatus").textContent = "Returned";
                $("#modalReturnBtn").classList.add("hidden");
                $("#modalClaimSection").classList.add("hidden");
                if (state.currentView === "browse") await loadBrowse();
                if (state.currentView === "home") await loadHome();
            } catch (err) {
                showToast(err.message, "error");
            }
        });

        $("#claimForm").addEventListener("submit", async (e) => {
            e.preventDefault();
            const errBox = $("#claimErrorBox");
            errBox.classList.add("hidden");

            try {
                const res = await apiRequest(`/api/items/${state.activeModalItemId}/claim`, {
                    method: "POST",
                    body: JSON.stringify({
                        roll_no: $("#claimRollNo").value.trim(),
                        claimed_zone: $("#claimZone").value,
                        ownership_explanation: $("#claimExplanation").value.trim(),
                        claimant_contact: $("#claimContact").value.trim(),
                    }),
                });
                $("#claimPickupCode").textContent = res.pickup_code;
                $("#claimSuccessBox").classList.remove("hidden");
                $("#claimForm").classList.add("hidden");
                $("#modalAttemptHint").classList.add("hidden");
                $("#modalStatus").textContent = "Ready for Pickup";
                showToast(`Verified! Pickup Code: ${res.pickup_code}`, "success");
                if (state.currentView === "browse") loadBrowse();
                if (state.currentView === "home") loadHome();
            } catch (err) {
                errBox.textContent = err.message;
                errBox.classList.remove("hidden");
                if (err.message.toLowerCase().includes("locked")) {
                    $("#claimForm").classList.add("hidden");
                    $("#modalAttemptHint").classList.add("hidden");
                    $("#modalLockedNotice").classList.remove("hidden");
                    $("#modalStatus").textContent = "Locked";
                    if (state.currentView === "browse") loadBrowse();
                    if (state.currentView === "home") loadHome();
                }
            }
        });
    }

    // -----------------------------------------------------------------------
    // Init
    // -----------------------------------------------------------------------
    function init() {
        setupNavigation();
        setupHardwareControls();
        setupBrowse();
        setupReportForm();
        setupModal();

        const hash = window.location.hash.replace("#", "");
        navigateTo(hash || "home");

        pollHardwareBox();
        setInterval(pollHardwareBox, 2000);
    }

    document.addEventListener("DOMContentLoaded", init);
})();

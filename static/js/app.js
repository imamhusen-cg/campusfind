/**
 * app.js - Clean 3-tab JS for CamFind (Zero-Admin 2-Way Hardware Box + Web Portal).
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
            "Ready for Pickup": "bg-amber-100 text-amber-800",
            Returned: "bg-emerald-100 text-emerald-800",
        };
        return map[status] || "bg-slate-200 text-slate-700";
    }

    function placeholderSvg(label = "CamFind Drop Box") {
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
    // Navigation (3 Clean Tabs)
    // -----------------------------------------------------------------------
    function navigateTo(view) {
        const valid = ["home", "browse", "report"];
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
    // Live 2-Way Hardware Box Polling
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

                // Auto-refresh active view when a new hardware event arrives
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

        // Simulator buttons on Home page for testing without Arduino plugged in
        $("#simDropPenBtn").addEventListener("click", async () => {
            try {
                const res = await apiRequest("/api/hardware/drop", {
                    method: "POST",
                    body: JSON.stringify({ report_type: "found", preset_code: "1" }),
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
                showToast(`VALID! ${res.title} marked Returned.`, "success");
                await pollHardwareBox();
                await loadHome();
            } catch (err) {
                showToast(err.message, "error");
            }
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
            ? `<span class="inline-block text-xs font-mono font-semibold px-2 py-0.5 rounded-full bg-teal-50 border border-teal-200 text-teal-800">Box #${escapeHtml(item.box_code)}</span>`
            : "";

        const hasPhoto = item.image_urls && item.image_urls.length > 0;
        const photoHtml = hasPhoto
            ? `<img src="${escapeHtml(item.image_urls[0])}" alt="${escapeHtml(item.title)}" class="w-full h-full object-cover">`
            : placeholderSvg(item.box_code ? `Box #${item.box_code}` : "No photo");

        const actionLabel =
            item.report_type === "found" && item.status === "Active"
                ? "Claim & Get Pickup Code &rarr;"
                : "View Details &rarr;";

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
                    <p class="text-xs text-slate-600">${escapeHtml(item.category)} &bull; ${escapeHtml(item.location_zone)}</p>
                    <p class="text-sm text-slate-700 line-clamp-2">${escapeHtml(item.description)}</p>
                    <div class="mt-auto pt-2.5 border-t border-slate-100">
                        <span class="text-xs font-semibold text-indigo-900">${actionLabel}</span>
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
    // Report Online Form
    // -----------------------------------------------------------------------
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
            $("#reportForm").classList.remove("hidden");
            $("#reportSuccessCard").classList.add("hidden");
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
                showToast("Published!", "success");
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
    // Item Modal & Instant Claim -> 4-Digit Pickup Code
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
                ? `<span class="text-xs font-mono font-semibold px-2.5 py-0.5 rounded-full bg-teal-50 border border-teal-200 text-teal-800">Box #${escapeHtml(item.box_code)}</span>`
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
                : placeholderSvg(item.box_code ? `Box #${item.box_code}` : "No photo");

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

            if (item.report_type === "found" && item.status === "Active") {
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
                const res = await apiRequest(`/api/items/${state.activeModalItemId}/claim`, {
                    method: "POST",
                    body: JSON.stringify({
                        ownership_explanation: $("#claimExplanation").value.trim(),
                        claimant_contact: $("#claimContact").value.trim(),
                    }),
                });
                $("#claimPickupCode").textContent = res.pickup_code;
                $("#claimSuccessBox").classList.remove("hidden");
                $("#claimForm").classList.add("hidden");
                $("#modalStatus").textContent = "Ready for Pickup";
                showToast(`Pickup Code: ${res.pickup_code}`, "success");
                if (state.currentView === "browse") loadBrowse();
                if (state.currentView === "home") loadHome();
            } catch (err) {
                errBox.textContent = err.message;
                errBox.classList.remove("hidden");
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

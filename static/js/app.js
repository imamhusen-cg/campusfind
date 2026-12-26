/**
 * app.js - Frontend logic for CampusFind (College Lost-and-Found Portal).
 *
 * Features:
 * - Multi-photo upload with drag-and-drop, client-side validation, previews, replace & remove
 * - Item listings with photos/placeholders, search, category/type/location/status filters
 * - My Reports view for tracking submitted reports
 * - Smart Match Finder display on Lost item submission & details modal
 * - Recovery Analytics dashboard with Chart.js
 * - Privacy-first Claim workflow & Admin Demo dashboard
 */

(function () {
    "use strict";

    // -----------------------------------------------------------------------
    // State & Helpers
    // -----------------------------------------------------------------------
    const MAX_IMAGES = 3;
    const MAX_IMAGE_BYTES = 5 * 1024 * 1024; // 5 MB
    const ALLOWED_TYPES = new Set(["image/jpeg", "image/png", "image/webp"]);
    const ALLOWED_EXTS = new Set(["jpg", "jpeg", "png", "webp"]);

    const state = {
        currentView: "home",
        activeModalItemId: null,
        searchTimer: null,
        communitySearchTimer: null,
        adminSearchTimer: null,
        reportTarget: null, // { type: 'post'|'comment', id: number }
        adminAuthenticated: false,
        studentAuthenticated: false,
        studentUser: null,
        inboxThreads: [],
        activeThreadKey: null,
        activeInboxTab: "messages",
        selectedFiles: [], // Array of File objects for Report form
        replaceIndex: null,
        myReportItems: [],
        editingItem: null,
        editRemovedPhotos: [],
        editNewFiles: [],
        deletingItemId: null,
        categoryChart: null,
        statusChart: null,
        monthlyTrendChart: null,
    };

    const $ = (selector) => document.querySelector(selector);
    const $$ = (selector) => document.querySelectorAll(selector);

    function escapeHtml(value) {
        if (value === null || value === undefined) return "";
        return String(value)
            .replace(/&/g, "&amp;")
            .replace(/</g, "&lt;")
            .replace(/>/g, "&gt;")
            .replace(/"/g, "&quot;")
            .replace(/'/g, "&#39;");
    }

    function getStatusBadgeClasses(status) {
        const map = {
            Pending: "bg-amber-100 text-amber-800",
            Approved: "bg-indigo-100 text-indigo-900",
            "Claim Submitted": "bg-purple-100 text-purple-800",
            Returned: "bg-emerald-100 text-emerald-800",
            Closed: "bg-slate-200 text-slate-700",
        };
        return map[status] || "bg-slate-200 text-slate-700";
    }

    function placeholderSvg(label = "No photo uploaded") {
        return `
            <div class="w-full h-full flex flex-col items-center justify-center bg-slate-100 text-slate-400 select-none p-3">
                <svg class="w-9 h-9 mb-1" fill="none" stroke="currentColor" stroke-width="1.5" viewBox="0 0 24 24" aria-hidden="true">
                    <path stroke-linecap="round" stroke-linejoin="round" d="M2.25 15.75l5.159-5.159a2.25 2.25 0 013.182 0l5.159 5.159m-1.5-1.5l1.409-1.409a2.25 2.25 0 013.182 0l2.909 2.909M3.75 19.5h16.5a1.5 1.5 0 001.5-1.5V6a1.5 1.5 0 00-1.5-1.5H3.75A1.5 1.5 0 002.25 6v12a1.5 1.5 0 001.5 1.5z" />
                </svg>
                <span class="text-xs font-medium">${escapeHtml(label)}</span>
            </div>
        `;
    }

    function showToast(message, type = "info") {
        const container = $("#toastContainer");
        const toast = document.createElement("div");
        const colorClass =
            type === "error"
                ? "bg-red-700"
                : type === "success"
                ? "bg-teal-700"
                : "bg-indigo-950";
        toast.className = `${colorClass} text-white px-4 py-2.5 rounded-lg text-sm shadow-lg max-w-xs`;
        toast.textContent = message;
        container.appendChild(toast);
        setTimeout(() => toast.remove(), 3800);
    }

    async function apiRequest(url, options = {}) {
        const isFormData = options.body instanceof FormData;
        const headers = isFormData ? {} : { "Content-Type": "application/json" };
        const config = {
            headers,
            credentials: "same-origin",
            ...options,
        };
        const response = await fetch(url, config);
        const data = await response.json().catch(() => ({}));
        if (!response.ok) {
            const err = new Error(data.error || "Request failed. Please try again.");
            err.status = response.status;
            err.fields = data.fields || {};
            throw err;
        }
        return data;
    }

    // -----------------------------------------------------------------------
    // Navigation & View Switching
    // -----------------------------------------------------------------------
    function navigateTo(viewName, options = {}) {
        const validViews = ["home", "browse", "my-reports", "report", "analytics", "community", "inbox", "admin"];
        const target = validViews.includes(viewName) ? viewName : "home";
        state.currentView = target;

        $$(".view-section").forEach((sec) => {
            sec.classList.toggle("hidden", sec.id !== `view-${target}`);
        });

        $$(".nav-link").forEach((link) => {
            const isActive = link.dataset.nav === target;
            link.classList.toggle("active", isActive);
        });

        $("#mainNav").classList.add("hidden");
        $("#mainNav").classList.remove("flex");
        $("#mobileMenuBtn").setAttribute("aria-expanded", "false");

        if (window.location.hash !== `#${target}`) {
            history.replaceState(null, "", `#${target}`);
        }

        if (target === "home") {
            loadHomeData();
        } else if (target === "browse") {
            loadBrowseItems();
        } else if (target === "my-reports") {
            loadMyReportsView();
        } else if (target === "report") {
            prepareReportForm(options.reportType);
        } else if (target === "analytics") {
            loadAnalyticsView();
        } else if (target === "community") {
            loadCommunityView();
        } else if (target === "inbox") {
            loadInboxView();
        } else if (target === "admin") {
            checkAdminSession();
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

        $("#heroReportLostBtn").addEventListener("click", () => {
            navigateTo("report", { reportType: "lost" });
        });

        $("#smartMatchTryBtn").addEventListener("click", () => {
            navigateTo("report", { reportType: "lost" });
        });

        $("#heroReportFoundBtn").addEventListener("click", () => {
            navigateTo("report", { reportType: "found" });
        });

        $("#mobileMenuBtn").addEventListener("click", () => {
            const nav = $("#mainNav");
            const willOpen = nav.classList.contains("hidden");
            nav.classList.toggle("hidden", !willOpen);
            nav.classList.toggle("flex", willOpen);
            $("#mobileMenuBtn").setAttribute("aria-expanded", String(willOpen));
        });
    }

    // -----------------------------------------------------------------------
    // Item Card Renderer (with Photo or Graceful Placeholder)
    // -----------------------------------------------------------------------
    function renderItemCard(item) {
        const typeLabel = item.report_type === "found" ? "Found" : "Lost";
        const typeBadge =
            item.report_type === "found"
                ? "bg-teal-100 text-teal-800"
                : "bg-red-100 text-red-800";
        const statusBadge = getStatusBadgeClasses(item.status);
        const sampleBadge = item.is_sample
            ? `<span class="inline-block text-xs font-semibold px-2 py-0.5 rounded-full bg-slate-200 text-slate-700">Sample Record</span>`
            : "";
        const boxBadge = item.box_code
            ? `<span class="inline-block text-xs font-mono font-semibold px-2 py-0.5 rounded-full bg-teal-50 border border-teal-200 text-teal-800">Drop Box #${escapeHtml(item.box_code)}</span>`
            : "";

        const hasPhoto = Array.isArray(item.image_urls) && item.image_urls.length > 0;
        const photoHtml = hasPhoto
            ? `<img src="${escapeHtml(item.image_urls[0])}" alt="${escapeHtml(item.title)}" class="w-full h-full object-cover" onerror="this.parentElement.innerHTML='<div class=\\'w-full h-full flex items-center justify-center bg-slate-100 text-slate-400 text-xs\\'>Image unavailable</div>'">`
            : placeholderSvg("No photo attached");

        const extraCount = hasPhoto && item.image_urls.length > 1
            ? `<span class="absolute bottom-2 right-2 bg-slate-900/75 text-white text-[11px] font-semibold px-2 py-0.5 rounded-full">+${item.image_urls.length - 1} more</span>`
            : "";

        return `
            <article class="item-card-clickable cursor-pointer bg-white border border-slate-200 hover:border-indigo-300 rounded-xl overflow-hidden shadow-sm hover:shadow-md transition flex flex-col" data-item-id="${item.id}">
                <div class="relative h-44 bg-slate-100 border-b border-slate-200 overflow-hidden">
                    ${photoHtml}
                    ${extraCount}
                </div>
                <div class="p-4 flex flex-col gap-2 flex-1">
                    <div class="flex items-center justify-between gap-2 flex-wrap">
                        <div class="flex items-center gap-1.5 flex-wrap">
                            <span class="inline-block text-xs font-semibold px-2.5 py-0.5 rounded-full ${typeBadge}">${typeLabel}</span>
                            <span class="inline-block text-xs font-semibold px-2.5 py-0.5 rounded-full ${statusBadge}">${escapeHtml(item.status)}</span>
                            ${sampleBadge}
                            ${boxBadge}
                        </div>
                        <span class="text-xs font-mono text-slate-500">${escapeHtml(item.reference_code)}</span>
                    </div>
                    <h3 class="text-base font-bold text-indigo-950">${escapeHtml(item.title)}</h3>
                    <div class="text-xs text-slate-600 space-y-0.5">
                        <div><strong>Category:</strong> ${escapeHtml(item.category)}</div>
                        <div><strong>Zone:</strong> ${escapeHtml(item.location_zone)} &bull; ${escapeHtml(item.location)}</div>
                        <div><strong>Date:</strong> ${escapeHtml(item.item_date)}</div>
                    </div>
                    <p class="text-sm text-slate-700 line-clamp-2">${escapeHtml(item.description)}</p>
                    <div class="mt-auto pt-3 border-t border-slate-100 flex items-center justify-between">
                        <button type="button" class="view-item-btn px-3.5 py-1.5 rounded-lg border border-slate-300 bg-white hover:bg-slate-50 hover:border-indigo-900 text-indigo-900 text-xs font-semibold transition" data-item-id="${item.id}">
                            View Details
                        </button>
                    </div>
                </div>
            </article>
        `;
    }

    function attachCardListeners(container) {
        container.querySelectorAll(".item-card-clickable").forEach((card) => {
            card.addEventListener("click", () => {
                openItemModal(Number(card.dataset.itemId));
            });
        });
    }

    // -----------------------------------------------------------------------
    // Home Page Data
    // -----------------------------------------------------------------------
    async function loadHomeData() {
        try {
            const stats = await apiRequest("/api/stats");
            $("#statTotal").textContent = stats.total_reports;
            $("#statLost").textContent = stats.lost_items;
            $("#statFound").textContent = stats.found_items;
            $("#statReturned").textContent = stats.returned_items;
        } catch (err) {
            console.error("Failed to load stats:", err);
        }

        const grid = $("#recentItemsGrid");
        const stateBox = $("#recentItemsState");
        stateBox.classList.remove("hidden");
        stateBox.innerHTML = `<p class="text-sm">Loading recent reports...</p>`;
        grid.innerHTML = "";

        try {
            const data = await apiRequest("/api/items?limit=3&sort=newest");
            stateBox.classList.add("hidden");

            if (!data.items.length) {
                stateBox.classList.remove("hidden");
                stateBox.innerHTML = `<h3 class="font-bold text-indigo-950">No reports yet</h3><p class="text-sm mt-1">Be the first to report a lost or found item.</p>`;
                return;
            }

            grid.innerHTML = data.items.map(renderItemCard).join("");
            attachCardListeners(grid);
        } catch (err) {
            stateBox.classList.remove("hidden");
            stateBox.innerHTML = `<p class="text-sm text-slate-500">Unable to load recent items right now.</p>`;
        }
    }

    // -----------------------------------------------------------------------
    // Browse Items Page
    // -----------------------------------------------------------------------
    async function loadBrowseItems() {
        const grid = $("#browseItemsGrid");
        const stateBox = $("#browseStateBox");
        const countEl = $("#browseResultCount");

        const params = new URLSearchParams();
        const q = $("#searchInput").value.trim();
        const type = $("#filterType").value;
        const category = $("#filterCategory").value;
        const zone = $("#filterZone").value;
        const status = $("#filterStatus").value;
        const sort = $("#sortOrder").value;

        if (q) params.set("q", q);
        if (type) params.set("type", type);
        if (category) params.set("category", category);
        if (zone) params.set("zone", zone);
        if (status) params.set("status", status);
        if (sort) params.set("sort", sort);

        stateBox.classList.remove("hidden");
        stateBox.innerHTML = `<p class="text-sm">Loading campus listings...</p>`;
        grid.innerHTML = "";

        try {
            const data = await apiRequest(`/api/items?${params.toString()}`);
            const items = data.items || [];
            countEl.textContent = `Showing ${items.length} ${items.length === 1 ? "item" : "items"}`;

            if (!items.length) {
                stateBox.classList.remove("hidden");
                stateBox.innerHTML = `
                    <h3 class="font-bold text-indigo-950 text-base">No matching items found</h3>
                    <p class="text-sm text-slate-600 mt-1">Try adjusting your search keywords or clearing the active filters.</p>
                `;
                return;
            }

            stateBox.classList.add("hidden");
            grid.innerHTML = items.map(renderItemCard).join("");
            attachCardListeners(grid);
        } catch (err) {
            countEl.textContent = "Error loading items";
            stateBox.classList.remove("hidden");
            stateBox.innerHTML = `<p class="text-sm text-red-700">${escapeHtml(err.message)}</p>`;
        }
    }

    function setupBrowseFilters() {
        $("#searchInput").addEventListener("input", () => {
            clearTimeout(state.searchTimer);
            state.searchTimer = setTimeout(loadBrowseItems, 250);
        });

        ["#filterType", "#filterCategory", "#filterZone", "#filterStatus", "#sortOrder"].forEach((sel) => {
            $(sel).addEventListener("change", loadBrowseItems);
        });

        $("#clearFiltersBtn").addEventListener("click", () => {
            $("#searchInput").value = "";
            $("#filterType").value = "";
            $("#filterCategory").value = "";
            $("#filterZone").value = "";
            $("#filterStatus").value = "";
            $("#sortOrder").value = "newest";
            loadBrowseItems();
        });
    }

    // -----------------------------------------------------------------------
    // My Reports Management (View, Edit, Delete, Mark Recovered / Closed)
    // -----------------------------------------------------------------------
    async function loadMyReportsView() {
        const grid = $("#myReportsGrid");
        const empty = $("#myReportsEmpty");
        const notice = $("#myReportsNotice");
        const authBtn = $("#myReportsAuthBtn");
        grid.innerHTML = "";

        try {
            const data = await apiRequest("/api/my-reports");
            const items = data.items || [];
            state.myReportItems = items;

            if (!data.authenticated) {
                authBtn.classList.remove("hidden");
                notice.classList.remove("hidden");
                notice.innerHTML = `<strong>Sign in required for editing:</strong> Sign in or enable Demo Mode to edit, delete, or mark your reports as Recovered / Closed.`;
            } else {
                authBtn.classList.add("hidden");
                notice.classList.add("hidden");
            }

            if (!items.length) {
                empty.classList.remove("hidden");
                return;
            }
            empty.classList.add("hidden");
            grid.innerHTML = items.map((it) => renderMyReportCard(it, data.authenticated)).join("");
            attachMyReportListeners(grid);
        } catch (err) {
            showToast("Unable to load your reports right now.", "error");
        }
    }

    function renderMyReportCard(item, isAuthenticated) {
        const typeLabel = item.report_type === "found" ? "Found" : "Lost";
        const typeBadge = item.report_type === "found" ? "bg-teal-100 text-teal-800" : "bg-red-100 text-red-800";
        const statusBadge = getStatusBadgeClasses(item.status);
        const hasPhoto = Array.isArray(item.image_urls) && item.image_urls.length > 0;
        const photoHtml = hasPhoto
            ? `<img src="${escapeHtml(item.image_urls[0])}" alt="${escapeHtml(item.title)}" class="w-full h-full object-cover">`
            : placeholderSvg("No photo attached");

        const isLocked = ["Returned", "Closed", "Claim Submitted"].includes(item.status);
        let actionsHtml = `
            <button type="button" class="mr-view-btn px-3 py-1.5 rounded-lg border border-slate-300 bg-white hover:bg-slate-50 text-indigo-900 text-xs font-semibold" data-id="${item.id}">
                View Details
            </button>
        `;

        if (isAuthenticated && !isLocked) {
            actionsHtml += `
                <button type="button" class="mr-edit-btn px-3 py-1.5 rounded-lg border border-indigo-200 bg-indigo-50 hover:bg-indigo-100 text-indigo-900 text-xs font-semibold" data-id="${item.id}">
                    Edit
                </button>
                <button type="button" class="mr-delete-btn px-3 py-1.5 rounded-lg border border-red-200 bg-red-50 hover:bg-red-100 text-red-700 text-xs font-semibold" data-id="${item.id}">
                    Delete
                </button>
                <button type="button" class="mr-outcome-btn px-3 py-1.5 rounded-lg bg-teal-600 hover:bg-teal-700 text-white text-xs font-semibold" data-id="${item.id}" data-outcome="Returned">
                    Mark Recovered
                </button>
                <button type="button" class="mr-outcome-btn px-3 py-1.5 rounded-lg border border-slate-300 bg-white hover:bg-slate-100 text-slate-700 text-xs font-semibold" data-id="${item.id}" data-outcome="Closed">
                    Close
                </button>
            `;
        } else if (isAuthenticated && isLocked) {
            actionsHtml += `
                <button type="button" class="mr-assist-btn px-3 py-1.5 rounded-lg border border-amber-300 bg-amber-50 hover:bg-amber-100 text-amber-900 text-xs font-semibold" data-id="${item.id}">
                    Request Staff Assistance
                </button>
            `;
        }

        return `
            <article class="bg-white border border-slate-200 rounded-xl overflow-hidden shadow-sm flex flex-col">
                <div class="h-40 bg-slate-100 border-b border-slate-200 overflow-hidden">${photoHtml}</div>
                <div class="p-4 flex flex-col gap-2 flex-1">
                    <div class="flex items-center justify-between gap-2 flex-wrap">
                        <div class="flex items-center gap-1.5">
                            <span class="inline-block text-xs font-semibold px-2.5 py-0.5 rounded-full ${typeBadge}">${typeLabel}</span>
                            <span class="inline-block text-xs font-semibold px-2.5 py-0.5 rounded-full ${statusBadge}">${escapeHtml(item.status)}</span>
                        </div>
                        <span class="text-xs font-mono text-slate-500">${escapeHtml(item.reference_code)}</span>
                    </div>
                    <h3 class="text-base font-bold text-indigo-950">${escapeHtml(item.title)}</h3>
                    <div class="text-xs text-slate-600 space-y-0.5">
                        <div><strong>Category:</strong> ${escapeHtml(item.category)}</div>
                        <div><strong>Date:</strong> ${escapeHtml(item.item_date)} &bull; <strong>Zone:</strong> ${escapeHtml(item.location_zone)}</div>
                    </div>
                    <div class="mt-auto pt-3 border-t border-slate-100 flex flex-wrap gap-1.5">
                        ${actionsHtml}
                    </div>
                </div>
            </article>
        `;
    }

    function attachMyReportListeners(container) {
        container.querySelectorAll(".mr-view-btn").forEach((btn) => {
            btn.addEventListener("click", () => openItemModal(Number(btn.dataset.id)));
        });

        container.querySelectorAll(".mr-edit-btn").forEach((btn) => {
            btn.addEventListener("click", () => {
                const item = state.myReportItems.find((i) => i.id === Number(btn.dataset.id));
                if (item) openEditReportModal(item);
            });
        });

        container.querySelectorAll(".mr-delete-btn").forEach((btn) => {
            btn.addEventListener("click", () => {
                const item = state.myReportItems.find((i) => i.id === Number(btn.dataset.id));
                if (item) openDeleteConfirmModal(item);
            });
        });

        container.querySelectorAll(".mr-outcome-btn").forEach((btn) => {
            btn.addEventListener("click", async () => {
                try {
                    const res = await apiRequest(`/api/items/${btn.dataset.id}/outcome`, {
                        method: "PATCH",
                        body: JSON.stringify({ outcome: btn.dataset.outcome }),
                    });
                    showToast(res.message, "success");
                    await loadMyReportsView();
                } catch (err) {
                    showToast(err.message, "error");
                }
            });
        });

        container.querySelectorAll(".mr-assist-btn").forEach((btn) => {
            btn.addEventListener("click", async () => {
                try {
                    const res = await apiRequest(`/api/items/${btn.dataset.id}/staff-assistance`, {
                        method: "POST",
                        body: JSON.stringify({ note: "Owner requested review/update on locked report." }),
                    });
                    showToast(res.message, "success");
                } catch (err) {
                    showToast(err.message, "error");
                }
            });
        });
    }

    function openEditReportModal(item) {
        state.editingItem = item;
        state.editRemovedPhotos = [];
        state.editNewFiles = [];

        $("#editFormError").classList.add("hidden");
        $("#editModalRef").textContent = item.reference_code;
        $("#editTitle").value = item.title;
        $("#editCategory").value = item.category;
        $("#editDate").value = item.item_date;
        $("#editDate").max = new Date().toISOString().split("T")[0];
        $("#editZone").value = item.location_zone;
        $("#editLocation").value = item.location;
        $("#editDescription").value = item.description;
        $("#editBoxCode").value = item.box_code || "";

        renderEditPhotos();
        $("#editReportModal").classList.remove("hidden");
    }

    function renderEditPhotos() {
        const existingWrap = $("#editExistingPhotos");
        const newWrap = $("#editNewPhotosPreview");
        const currentUrls = (state.editingItem?.image_urls || []).filter(
            (u) => !state.editRemovedPhotos.includes(u)
        );

        existingWrap.innerHTML = currentUrls
            .map(
                (url) => `
                <div class="relative border border-slate-200 rounded-lg overflow-hidden bg-white">
                    <img src="${escapeHtml(url)}" alt="Existing photo" class="w-full h-20 object-cover">
                    <button type="button" class="edit-remove-existing w-full py-1 text-[11px] font-semibold bg-red-50 hover:bg-red-100 text-red-700" data-url="${escapeHtml(url)}">Remove</button>
                </div>
            `
            )
            .join("");

        existingWrap.querySelectorAll(".edit-remove-existing").forEach((btn) => {
            btn.addEventListener("click", () => {
                state.editRemovedPhotos.push(btn.dataset.url);
                renderEditPhotos();
            });
        });

        newWrap.innerHTML = state.editNewFiles
            .map(
                (f, idx) => `
                <div class="relative border border-indigo-200 rounded-lg overflow-hidden bg-white">
                    <img src="${URL.createObjectURL(f)}" alt="New photo" class="w-full h-20 object-cover">
                    <button type="button" class="edit-remove-new w-full py-1 text-[11px] font-semibold bg-red-50 hover:bg-red-100 text-red-700" data-idx="${idx}">Remove</button>
                </div>
            `
            )
            .join("");

        newWrap.querySelectorAll(".edit-remove-new").forEach((btn) => {
            btn.addEventListener("click", () => {
                state.editNewFiles.splice(Number(btn.dataset.idx), 1);
                renderEditPhotos();
            });
        });
    }

    function openDeleteConfirmModal(item) {
        state.deletingItemId = item.id;
        $("#deleteModalDesc").textContent = `This will remove "${item.title}" (${item.reference_code}) from active listings. If it has related claims or messages, it will be archived safely to retain audit records.`;
        $("#deleteConfirmModal").classList.remove("hidden");
    }

    function setupMyReports() {
        $("#myReportsAuthBtn").addEventListener("click", openInboxAuthModal);
        $("#closeEditModalBtn").addEventListener("click", () => $("#editReportModal").classList.add("hidden"));
        $("#cancelEditBtn").addEventListener("click", () => $("#editReportModal").classList.add("hidden"));

        $("#editNewImagesInput").addEventListener("change", (e) => {
            const files = Array.from(e.target.files || []);
            const errBox = $("#editFormError");
            errBox.classList.add("hidden");

            const currentCount = (state.editingItem?.image_urls || []).filter(
                (u) => !state.editRemovedPhotos.includes(u)
            ).length;

            for (const f of files) {
                if (currentCount + state.editNewFiles.length >= MAX_IMAGES) {
                    errBox.textContent = `Maximum of ${MAX_IMAGES} images per report.`;
                    errBox.classList.remove("hidden");
                    break;
                }
                const err = validateImageFile(f);
                if (err) {
                    errBox.textContent = err;
                    errBox.classList.remove("hidden");
                } else {
                    state.editNewFiles.push(f);
                }
            }
            e.target.value = "";
            renderEditPhotos();
        });

        $("#editReportForm").addEventListener("submit", async (e) => {
            e.preventDefault();
            if (!state.editingItem) return;

            const errBox = $("#editFormError");
            const saveBtn = $("#saveEditBtn");
            errBox.classList.add("hidden");

            const title = $("#editTitle").value.trim();
            const category = $("#editCategory").value;
            const itemDate = $("#editDate").value;
            const zone = $("#editZone").value;
            const loc = $("#editLocation").value.trim();
            const desc = $("#editDescription").value.trim();

            if (title.length < 3 || loc.length < 3 || desc.length < 10 || !itemDate) {
                errBox.textContent = "Please complete all required fields (title 3+, location 3+, description 10+ chars).";
                errBox.classList.remove("hidden");
                return;
            }

            const fd = new FormData();
            fd.append("title", title);
            fd.append("category", category);
            fd.append("item_date", itemDate);
            fd.append("location_zone", zone);
            fd.append("location", loc);
            fd.append("description", desc);
            fd.append("box_code", $("#editBoxCode").value.trim().toUpperCase());
            fd.append("remove_images", JSON.stringify(state.editRemovedPhotos));
            state.editNewFiles.forEach((f) => fd.append("images", f));

            saveBtn.disabled = true;
            saveBtn.textContent = "Saving...";
            try {
                await apiRequest(`/api/items/${state.editingItem.id}`, {
                    method: "PATCH",
                    body: fd,
                });
                $("#editReportModal").classList.add("hidden");
                showToast("Report updated successfully.", "success");
                await loadMyReportsView();
            } catch (err) {
                errBox.textContent = err.message;
                errBox.classList.remove("hidden");
            } finally {
                saveBtn.disabled = false;
                saveBtn.textContent = "Save Changes";
            }
        });

        $("#cancelDeleteBtn").addEventListener("click", () => {
            state.deletingItemId = null;
            $("#deleteConfirmModal").classList.add("hidden");
        });

        $("#confirmDeleteBtn").addEventListener("click", async () => {
            if (!state.deletingItemId) return;
            const btn = $("#confirmDeleteBtn");
            btn.disabled = true;
            btn.textContent = "Deleting...";
            try {
                const res = await apiRequest(`/api/items/${state.deletingItemId}`, {
                    method: "DELETE",
                });
                $("#deleteConfirmModal").classList.add("hidden");
                state.deletingItemId = null;
                showToast(res.message, "success");
                await loadMyReportsView();
            } catch (err) {
                showToast(err.message, "error");
            } finally {
                btn.disabled = false;
                btn.textContent = "Confirm Delete";
            }
        });
    }

    // -----------------------------------------------------------------------
    // Photo Upload Manager & Report Form
    // -----------------------------------------------------------------------
    function validateImageFile(file) {
        const ext = (file.name.split(".").pop() || "").toLowerCase();
        if (!ALLOWED_TYPES.has(file.type) && !ALLOWED_EXTS.has(ext)) {
            return `Unsupported format for "${file.name}". Please use JPG, JPEG, PNG, or WebP.`;
        }
        if (file.size > MAX_IMAGE_BYTES) {
            return `"${file.name}" is too large (${(file.size / (1024 * 1024)).toFixed(1)} MB). Maximum is 5 MB per image.`;
        }
        return null;
    }

    function renderPhotoPreviews() {
        const grid = $("#photoPreviewGrid");
        const badge = $("#photoCountBadge");
        badge.textContent = `${state.selectedFiles.length} / ${MAX_IMAGES} selected`;

        if (!state.selectedFiles.length) {
            grid.classList.add("hidden");
            grid.innerHTML = "";
            return;
        }

        grid.classList.remove("hidden");
        grid.innerHTML = state.selectedFiles
            .map((file, idx) => {
                const url = URL.createObjectURL(file);
                const sizeKb = Math.round(file.size / 1024);
                return `
                    <div class="bg-white border border-slate-200 rounded-lg overflow-hidden shadow-sm flex flex-col">
                        <div class="h-28 bg-slate-100 overflow-hidden">
                            <img src="${url}" alt="Preview ${idx + 1}" class="w-full h-full object-cover">
                        </div>
                        <div class="p-2 text-xs space-y-1.5">
                            <div class="truncate font-medium text-slate-700" title="${escapeHtml(file.name)}">${escapeHtml(file.name)}</div>
                            <div class="text-[11px] text-slate-500">${sizeKb} KB</div>
                            <div class="flex gap-1.5">
                                <button type="button" class="replace-photo-btn flex-1 px-2 py-1 rounded bg-slate-100 hover:bg-slate-200 text-slate-700 font-semibold" data-idx="${idx}">
                                    Replace
                                </button>
                                <button type="button" class="remove-photo-btn flex-1 px-2 py-1 rounded bg-red-50 hover:bg-red-100 text-red-700 font-semibold" data-idx="${idx}">
                                    Remove
                                </button>
                            </div>
                        </div>
                    </div>
                `;
            })
            .join("");

        grid.querySelectorAll(".remove-photo-btn").forEach((btn) => {
            btn.addEventListener("click", () => {
                const idx = Number(btn.dataset.idx);
                state.selectedFiles.splice(idx, 1);
                $("#photoErrorBox").classList.add("hidden");
                renderPhotoPreviews();
            });
        });

        grid.querySelectorAll(".replace-photo-btn").forEach((btn) => {
            btn.addEventListener("click", () => {
                state.replaceIndex = Number(btn.dataset.idx);
                $("#replaceImageInput").value = "";
                $("#replaceImageInput").click();
            });
        });
    }

    function addSelectedFiles(fileList) {
        const errBox = $("#photoErrorBox");
        errBox.classList.add("hidden");
        const errors = [];

        for (const file of Array.from(fileList)) {
            if (state.selectedFiles.length >= MAX_IMAGES) {
                errors.push(`Maximum of ${MAX_IMAGES} images per report reached.`);
                break;
            }
            const err = validateImageFile(file);
            if (err) {
                errors.push(err);
            } else {
                state.selectedFiles.push(file);
            }
        }

        if (errors.length) {
            errBox.textContent = errors.join(" ");
            errBox.classList.remove("hidden");
        }
        renderPhotoPreviews();
    }

    function setupPhotoUpload() {
        const dropZone = $("#photoDropZone");
        const input = $("#reportImagesInput");
        const replaceInput = $("#replaceImageInput");

        $("#choosePhotosBtn").addEventListener("click", (e) => {
            e.stopPropagation();
            input.value = "";
            input.click();
        });

        dropZone.addEventListener("click", () => {
            input.value = "";
            input.click();
        });

        dropZone.addEventListener("keydown", (e) => {
            if (e.key === "Enter" || e.key === " ") {
                e.preventDefault();
                input.click();
            }
        });

        dropZone.addEventListener("dragover", (e) => {
            e.preventDefault();
            dropZone.classList.add("border-indigo-900", "bg-indigo-50/40");
        });

        dropZone.addEventListener("dragleave", () => {
            dropZone.classList.remove("border-indigo-900", "bg-indigo-50/40");
        });

        dropZone.addEventListener("drop", (e) => {
            e.preventDefault();
            dropZone.classList.remove("border-indigo-900", "bg-indigo-50/40");
            if (e.dataTransfer.files?.length) {
                addSelectedFiles(e.dataTransfer.files);
            }
        });

        input.addEventListener("change", () => {
            if (input.files?.length) {
                addSelectedFiles(input.files);
            }
        });

        replaceInput.addEventListener("change", () => {
            const errBox = $("#photoErrorBox");
            errBox.classList.add("hidden");
            const file = replaceInput.files?.[0];
            if (!file || state.replaceIndex === null) return;

            const err = validateImageFile(file);
            if (err) {
                errBox.textContent = err;
                errBox.classList.remove("hidden");
                return;
            }
            state.selectedFiles[state.replaceIndex] = file;
            state.replaceIndex = null;
            renderPhotoPreviews();
        });
    }

    function prepareReportForm(preselectType) {
        const dateInput = $("#reportDate");
        const today = new Date().toISOString().split("T")[0];
        dateInput.max = today;
        if (!dateInput.value) {
            dateInput.value = today;
        }
        if (preselectType === "lost" || preselectType === "found") {
            const radio = document.querySelector(`input[name="report_type"][value="${preselectType}"]`);
            if (radio) radio.checked = true;
        }
    }

    function clearReportErrors() {
        $("#reportFormError").classList.add("hidden");
        $("#reportFormError").textContent = "";
        $("#photoErrorBox").classList.add("hidden");
        $$("#reportForm .field-error").forEach((el) => {
            el.textContent = "";
        });
    }

    function renderSmartMatchCards(matches, container) {
        container.innerHTML = matches
            .map((m) => {
                const thumb =
                    m.image_urls && m.image_urls.length
                        ? `<img src="${escapeHtml(m.image_urls[0])}" alt="${escapeHtml(m.title)}" class="w-16 h-16 rounded-lg object-cover border border-slate-200 shrink-0">`
                        : `<div class="w-16 h-16 rounded-lg bg-slate-100 border border-slate-200 flex items-center justify-center text-[10px] text-slate-400 shrink-0">No photo</div>`;

                return `
                    <div class="border border-slate-200 rounded-xl p-3 bg-slate-50 flex items-start gap-3">
                        ${thumb}
                        <div class="flex-1 min-w-0">
                            <div class="flex items-center justify-between gap-2 flex-wrap">
                                <strong class="text-sm text-indigo-950">${escapeHtml(m.title)}</strong>
                                <span class="text-xs font-semibold px-2 py-0.5 rounded-full bg-teal-100 text-teal-800">${m.match_score}% Match</span>
                            </div>
                            <div class="text-xs text-slate-500 font-mono">${escapeHtml(m.reference_code)} &bull; ${escapeHtml(m.location_zone)}</div>
                            <p class="text-xs text-indigo-900 mt-1"><strong>Reason:</strong> ${escapeHtml(m.match_reason)}</p>
                        </div>
                        <button type="button" class="open-match-btn px-3 py-1.5 rounded-lg bg-white border border-slate-300 hover:border-indigo-900 text-indigo-900 text-xs font-semibold shrink-0" data-id="${m.id}">
                            View &amp; Claim
                        </button>
                    </div>
                `;
            })
            .join("");

        container.querySelectorAll(".open-match-btn").forEach((btn) => {
            btn.addEventListener("click", () => openItemModal(Number(btn.dataset.id)));
        });
    }

    function setupReportForm() {
        const form = $("#reportForm");
        const submitBtn = $("#reportSubmitBtn");

        $("#submitAnotherBtn").addEventListener("click", () => {
            $("#reportSuccessCard").classList.add("hidden");
            $("#smartMatchPanel").classList.add("hidden");
            form.classList.remove("hidden");
            form.reset();
            state.selectedFiles = [];
            renderPhotoPreviews();
            prepareReportForm();
            clearReportErrors();
        });

        form.addEventListener("reset", () => {
            state.selectedFiles = [];
            renderPhotoPreviews();
            clearReportErrors();
            setTimeout(() => prepareReportForm(), 0);
        });

        form.addEventListener("submit", async (e) => {
            e.preventDefault();
            clearReportErrors();

            const reportType = form.querySelector('input[name="report_type"]:checked')?.value || "";
            const title = $("#reportTitle").value.trim();
            const category = $("#reportCategory").value;
            const itemDate = $("#reportDate").value;
            const locationZone = $("#reportZone").value;
            const location = $("#reportLocation").value.trim();
            const description = $("#reportDescription").value.trim();
            const privateNotes = $("#reportPrivateNotes").value.trim();
            const contactInfo = $("#reportContact").value.trim();
            const boxCode = $("#reportBoxCode").value.trim().toUpperCase();

            const clientErrors = {};
            if (!["lost", "found"].includes(reportType)) {
                clientErrors.report_type = "Please choose Lost or Found.";
            }
            if (title.length < 3) {
                clientErrors.title = "Please enter an item name (at least 3 characters).";
            }
            if (!category) {
                clientErrors.category = "Please select a category.";
            }
            if (!itemDate) {
                clientErrors.item_date = "Please choose the date.";
            }
            if (!locationZone) {
                clientErrors.location_zone = "Please select a campus zone.";
            }
            if (location.length < 3) {
                clientErrors.location = "Please enter a specific spot (at least 3 characters).";
            }
            if (description.length < 10) {
                clientErrors.description = "Please provide a brief description (at least 10 characters).";
            }

            if (Object.keys(clientErrors).length > 0) {
                Object.entries(clientErrors).forEach(([field, msg]) => {
                    const errEl = $(`#err-${field}`);
                    if (errEl) errEl.textContent = msg;
                });
                $("#reportFormError").textContent = "Please fix the highlighted fields before submitting.";
                $("#reportFormError").classList.remove("hidden");
                return;
            }

            const formData = new FormData();
            formData.append("report_type", reportType);
            formData.append("title", title);
            formData.append("category", category);
            formData.append("item_date", itemDate);
            formData.append("location_zone", locationZone);
            formData.append("location", location);
            formData.append("description", description);
            formData.append("private_notes", privateNotes);
            formData.append("contact_info", contactInfo);
            formData.append("box_code", boxCode);
            state.selectedFiles.forEach((file) => formData.append("images", file));

            submitBtn.disabled = true;
            submitBtn.textContent = "Submitting...";

            try {
                const res = await apiRequest("/api/items", {
                    method: "POST",
                    body: formData,
                });

                $("#generatedRefCode").textContent = res.item.reference_code;
                form.classList.add("hidden");
                $("#reportSuccessCard").classList.remove("hidden");

                if (res.matches && res.matches.length > 0) {
                    $("#smartMatchPanel").classList.remove("hidden");
                    renderSmartMatchCards(res.matches, $("#smartMatchList"));
                } else {
                    $("#smartMatchPanel").classList.add("hidden");
                }

                showToast(`Report ${res.item.reference_code} submitted!`, "success");
            } catch (err) {
                if (err.fields) {
                    Object.entries(err.fields).forEach(([field, msg]) => {
                        const errEl = $(`#err-${field}`);
                        if (errEl) errEl.textContent = msg;
                    });
                }
                $("#reportFormError").textContent = err.message;
                $("#reportFormError").classList.remove("hidden");
            } finally {
                submitBtn.disabled = false;
                submitBtn.textContent = "Submit Report";
            }
        });
    }

    // -----------------------------------------------------------------------
    // Item Details Modal, Photo Gallery, Smart Matches & Claim Form
    // -----------------------------------------------------------------------
    function renderModalGallery(imageUrls, title) {
        const mainWrap = $("#modalMainImageWrap");
        const thumbs = $("#modalThumbnails");

        if (!imageUrls || !imageUrls.length) {
            mainWrap.innerHTML = placeholderSvg("No photo uploaded for this item");
            thumbs.classList.add("hidden");
            thumbs.innerHTML = "";
            return;
        }

        const showImage = (url) => {
            mainWrap.innerHTML = `<img src="${escapeHtml(url)}" alt="${escapeHtml(title)}" class="w-full h-full object-contain bg-slate-900/5">`;
        };
        showImage(imageUrls[0]);

        if (imageUrls.length > 1) {
            thumbs.classList.remove("hidden");
            thumbs.innerHTML = imageUrls
                .map(
                    (url, idx) => `
                    <button type="button" class="modal-thumb-btn w-16 h-16 rounded-lg overflow-hidden border-2 ${idx === 0 ? "border-indigo-900" : "border-slate-200"}" data-url="${escapeHtml(url)}">
                        <img src="${escapeHtml(url)}" alt="Thumbnail ${idx + 1}" class="w-full h-full object-cover">
                    </button>
                `
                )
                .join("");

            thumbs.querySelectorAll(".modal-thumb-btn").forEach((btn) => {
                btn.addEventListener("click", () => {
                    thumbs.querySelectorAll(".modal-thumb-btn").forEach((b) => {
                        b.classList.remove("border-indigo-900");
                        b.classList.add("border-slate-200");
                    });
                    btn.classList.add("border-indigo-900");
                    btn.classList.remove("border-slate-200");
                    showImage(btn.dataset.url);
                });
            });
        } else {
            thumbs.classList.add("hidden");
            thumbs.innerHTML = "";
        }
    }

    async function openItemModal(itemId) {
        state.activeModalItemId = itemId;
        $("#itemModal").classList.remove("hidden");

        $("#claimForm").reset();
        $("#claimForm").classList.remove("hidden");
        $("#claimSuccessBox").classList.add("hidden");
        $("#claimErrorBox").classList.add("hidden");
        $("#modalClaimSection").classList.add("hidden");
        $("#modalFoundContactSection").classList.add("hidden");
        $("#foundMessageForm").reset();
        $("#foundMessageForm").classList.add("hidden");
        $("#foundAuthPrompt").classList.add("hidden");
        $("#foundMsgSuccessBox").classList.add("hidden");
        $("#foundMsgErrorBox").classList.add("hidden");
        $("#modalNonClaimNote").classList.add("hidden");
        $("#modalMatchesSection").classList.add("hidden");

        try {
            const data = await apiRequest(`/api/items/${itemId}`);
            const item = data.item;

            const typeBadge =
                item.report_type === "found"
                    ? `<span class="inline-block text-xs font-semibold px-2.5 py-0.5 rounded-full bg-teal-100 text-teal-800">Found Item</span>`
                    : `<span class="inline-block text-xs font-semibold px-2.5 py-0.5 rounded-full bg-red-100 text-red-800">Lost Item</span>`;
            const statusBadge = `<span class="inline-block text-xs font-semibold px-2.5 py-0.5 rounded-full ${getStatusBadgeClasses(item.status)}">${escapeHtml(item.status)}</span>`;
            const sampleBadge = item.is_sample
                ? `<span class="inline-block text-xs font-semibold px-2.5 py-0.5 rounded-full bg-slate-200 text-slate-700">Sample Record</span>`
                : "";

            $("#modalBadges").innerHTML = `${typeBadge} ${statusBadge} ${sampleBadge}`;
            $("#modalItemTitle").textContent = item.title;
            $("#modalItemRef").textContent = `Reference: ${item.reference_code}`;
            $("#modalCategory").textContent = item.category;
            $("#modalDate").textContent = item.item_date;
            $("#modalZone").textContent = item.location_zone;
            $("#modalLocation").textContent = item.location;
            $("#modalStatus").textContent = item.status;
            $("#modalDescription").textContent = item.description;
            if (item.box_code) {
                $("#modalBoxCode").textContent = `#${item.box_code}`;
                $("#modalBoxCodeWrap").classList.remove("hidden");
            } else {
                $("#modalBoxCodeWrap").classList.add("hidden");
            }

            renderModalGallery(item.image_urls, item.title);

            if (item.report_type === "lost") {
                const matchRes = await apiRequest(`/api/items/${itemId}/matches`).catch(() => ({ matches: [] }));
                if (matchRes.matches && matchRes.matches.length > 0) {
                    $("#modalMatchesSection").classList.remove("hidden");
                    renderSmartMatchCards(matchRes.matches, $("#modalMatchesList"));
                }
            }

            const canClaim =
                item.report_type === "found" && !["Returned", "Closed"].includes(item.status);
            const canContactOwner =
                item.report_type === "lost" && !["Returned", "Closed"].includes(item.status);

            if (canClaim) {
                $("#modalClaimSection").classList.remove("hidden");
            } else if (canContactOwner) {
                $("#modalFoundContactSection").classList.remove("hidden");
            } else {
                $("#modalNonClaimNote").classList.remove("hidden");
                $("#modalNonClaimNote").innerHTML = `
                    This item is currently marked as <strong>${escapeHtml(item.status)}</strong> and is no longer accepting new claims or messages.
                `;
            }
        } catch (err) {
            showToast(err.message, "error");
            closeItemModal();
        }
    }

    function closeItemModal() {
        $("#itemModal").classList.add("hidden");
        state.activeModalItemId = null;
    }

    function setupModalAndClaims() {
        $("#modalCloseBtn").addEventListener("click", closeItemModal);
        $("#itemModal").addEventListener("click", (e) => {
            if (e.target === $("#itemModal")) closeItemModal();
        });
        document.addEventListener("keydown", (e) => {
            if (e.key === "Escape" && !$("#itemModal").classList.contains("hidden")) {
                closeItemModal();
            }
        });

        $("#claimForm").addEventListener("submit", async (e) => {
            e.preventDefault();
            if (!state.activeModalItemId) return;

            const errorBox = $("#claimErrorBox");
            const successBox = $("#claimSuccessBox");
            const submitBtn = $("#claimSubmitBtn");
            errorBox.classList.add("hidden");

            const explanation = $("#claimExplanation").value.trim();
            const supporting = $("#claimSupporting").value.trim();
            const contact = $("#claimContact").value.trim();

            if (explanation.length < 12) {
                errorBox.textContent = "Please provide at least 12 characters describing identifying characteristics.";
                errorBox.classList.remove("hidden");
                return;
            }

            submitBtn.disabled = true;
            submitBtn.textContent = "Submitting Claim...";

            try {
                const res = await apiRequest(`/api/items/${state.activeModalItemId}/claims`, {
                    method: "POST",
                    body: JSON.stringify({
                        ownership_explanation: explanation,
                        supporting_info: supporting,
                        claimant_contact: contact,
                    }),
                });

                $("#claimRefSpan").textContent = res.claim_reference;
                successBox.classList.remove("hidden");
                $("#claimForm").classList.add("hidden");
                $("#modalStatus").textContent = "Claim Submitted";
                showToast("Claim submitted and pending staff verification.", "success");

                if (state.currentView === "browse") loadBrowseItems();
                if (state.currentView === "home") loadHomeData();
            } catch (err) {
                errorBox.textContent = err.message;
                errorBox.classList.remove("hidden");
            } finally {
                submitBtn.disabled = false;
                submitBtn.textContent = "This Might Be Mine — Submit Claim";
            }
        });

        // Scenario A: "I Found This Item" button & message submission
        $("#toggleFoundMsgBtn").addEventListener("click", () => {
            if (!state.studentAuthenticated) {
                $("#foundAuthPrompt").classList.remove("hidden");
                $("#foundMessageForm").classList.add("hidden");
                return;
            }
            $("#foundAuthPrompt").classList.add("hidden");
            $("#foundMessageForm").classList.toggle("hidden");
        });

        $("#goInboxFromModalBtn").addEventListener("click", () => {
            closeItemModal();
            navigateTo("inbox");
        });

        $("#foundMessageForm").addEventListener("submit", async (e) => {
            e.preventDefault();
            if (!state.activeModalItemId) return;

            const errBox = $("#foundMsgErrorBox");
            const okBox = $("#foundMsgSuccessBox");
            const btn = $("#foundMsgSubmitBtn");
            errBox.classList.add("hidden");

            const body = $("#foundMsgBody").value.trim();
            if (body.length < 10) {
                errBox.textContent = "Please write at least 10 characters explaining where and when you found it.";
                errBox.classList.remove("hidden");
                return;
            }

            btn.disabled = true;
            btn.textContent = "Sending...";

            try {
                await apiRequest(`/api/items/${state.activeModalItemId}/found-message`, {
                    method: "POST",
                    body: JSON.stringify({ body }),
                });
                okBox.classList.remove("hidden");
                $("#foundMessageForm").classList.add("hidden");
                showToast("Private message delivered to owner's Inbox!", "success");
            } catch (err) {
                errBox.textContent = err.message;
                errBox.classList.remove("hidden");
            } finally {
                btn.disabled = false;
                btn.textContent = "Send Private Message to Owner";
            }
        });
    }

    // -----------------------------------------------------------------------
    // Recovery Analytics (Chart.js)
    // -----------------------------------------------------------------------
    async function loadAnalyticsView() {
        const stateBox = $("#analyticsStateBox");
        const content = $("#analyticsContent");

        const params = new URLSearchParams();
        const startDate = $("#anStartDate").value;
        const endDate = $("#anEndDate").value;
        const category = $("#anCategory").value;
        const type = $("#anType").value;

        if (startDate) params.set("start_date", startDate);
        if (endDate) params.set("end_date", endDate);
        if (category) params.set("category", category);
        if (type) params.set("type", type);

        stateBox.classList.remove("hidden");
        stateBox.innerHTML = `<p class="text-sm">Loading analytics from database...</p>`;
        content.classList.add("hidden");

        try {
            const data = await apiRequest(`/api/analytics?${params.toString()}`);

            $("#analyticsHonestyBanner").innerHTML = `
                <strong>Data Transparency:</strong> Showing <strong>${data.total_reports}</strong> matching records from the persistent database
                (<strong>${data.sample_records}</strong> demonstration sample records and <strong>${data.user_records}</strong> submitted reports).
                Sample records are for demonstration only and do not represent real college recovery outcomes.
            `;

            if (data.total_reports === 0) {
                stateBox.classList.remove("hidden");
                stateBox.innerHTML = `
                    <h3 class="font-bold text-indigo-950 text-base mb-1">No matching analytics data</h3>
                    <p class="text-sm text-slate-600">Try adjusting or resetting your date, category, or report-type filters.</p>
                `;
                content.classList.add("hidden");
                return;
            }

            stateBox.classList.add("hidden");
            content.classList.remove("hidden");

            $("#anTotal").textContent = data.total_reports;
            $("#anLost").textContent = data.lost_items;
            $("#anFound").textContent = data.found_items;
            $("#anReturned").textContent = data.returned_items;
            $("#anPending").textContent = data.pending_reports;

            if (data.recovery_rate !== null) {
                $("#anRecoveryRate").textContent = `${data.recovery_rate}%`;
                $("#anRecoveryMeta").textContent = `${data.returned_items} / ${data.resolved_denominator} resolved`;
            } else {
                $("#anRecoveryRate").textContent = "N/A";
                $("#anRecoveryMeta").textContent = "0 resolved cases";
            }

            $("#anAvgRecoveryNote").textContent =
                data.avg_recovery_hours !== null
                    ? `Avg. recovery time: ${data.avg_recovery_hours} hrs (${data.returned_with_timestamps} item${data.returned_with_timestamps === 1 ? "" : "s"})`
                    : "Avg. recovery time: N/A";

            renderAnalyticsActivity(data.recent_activity || []);

            if (typeof Chart === "undefined") return;

            if (state.categoryChart) state.categoryChart.destroy();
            if (state.statusChart) state.statusChart.destroy();
            if (state.monthlyTrendChart) state.monthlyTrendChart.destroy();

            // 1. Category Bar Chart
            const catLabels = Object.keys(data.categories || {});
            const catValues = Object.values(data.categories || {});
            state.categoryChart = new Chart($("#categoryChart"), {
                type: "bar",
                data: {
                    labels: catLabels,
                    datasets: [
                        {
                            label: "Reports",
                            data: catValues,
                            backgroundColor: "#1e3a8a",
                            borderRadius: 6,
                        },
                    ],
                },
                options: {
                    responsive: true,
                    maintainAspectRatio: false,
                    plugins: { legend: { display: false } },
                    scales: { y: { beginAtZero: true, ticks: { stepSize: 1 } } },
                },
            });

            // 2. Report Status Distribution Doughnut Chart
            const statusLabels = ["Pending", "Approved", "Claim Submitted", "Returned", "Closed"];
            const statusValues = statusLabels.map((s) => (data.statuses && data.statuses[s]) || 0);
            state.statusChart = new Chart($("#statusChart"), {
                type: "doughnut",
                data: {
                    labels: statusLabels,
                    datasets: [
                        {
                            data: statusValues,
                            backgroundColor: ["#f59e0b", "#1e3a8a", "#7c3aed", "#10b981", "#64748b"],
                            borderWidth: 2,
                        },
                    ],
                },
                options: {
                    responsive: true,
                    maintainAspectRatio: false,
                    plugins: { legend: { position: "bottom" } },
                },
            });

            // 3. Monthly Trend Chart (Submitted vs Returned)
            const trend = data.monthly_trend || [];
            state.monthlyTrendChart = new Chart($("#monthlyTrendChart"), {
                type: "bar",
                data: {
                    labels: trend.map((t) => t.month),
                    datasets: [
                        {
                            label: "Reports Submitted",
                            data: trend.map((t) => t.submitted),
                            backgroundColor: "#312e81",
                            borderRadius: 5,
                        },
                        {
                            label: "Items Returned",
                            data: trend.map((t) => t.returned),
                            backgroundColor: "#0d9488",
                            borderRadius: 5,
                        },
                    ],
                },
                options: {
                    responsive: true,
                    maintainAspectRatio: false,
                    plugins: { legend: { position: "bottom" } },
                    scales: { y: { beginAtZero: true, ticks: { stepSize: 1 } } },
                },
            });
        } catch (err) {
            stateBox.classList.remove("hidden");
            stateBox.innerHTML = `<p class="text-sm text-red-700">Failed to load analytics data: ${escapeHtml(err.message)}</p>`;
            content.classList.add("hidden");
        }
    }

    function renderAnalyticsActivity(items) {
        const list = $("#analyticsRecentActivity");
        if (!items.length) {
            list.innerHTML = `<p class="text-xs text-slate-500">No recent activity.</p>`;
            return;
        }
        list.innerHTML = items
            .map(
                (a) => `
                <button type="button" class="analytics-activity-item w-full text-left p-2.5 rounded-lg border border-slate-200 bg-slate-50 hover:bg-indigo-50/40 transition flex items-center justify-between gap-2" data-item-id="${a.id}">
                    <div class="min-w-0">
                        <div class="text-xs font-semibold text-indigo-950 truncate">${escapeHtml(a.title)}</div>
                        <div class="text-[11px] text-slate-500">
                            <span class="font-mono">${escapeHtml(a.reference_code)}</span> &bull; ${escapeHtml(a.activity_type)}
                            ${a.is_sample ? " (Sample)" : ""}
                        </div>
                    </div>
                    <span class="inline-block text-[10px] font-semibold px-2 py-0.5 rounded-full shrink-0 ${getStatusBadgeClasses(a.status)}">${escapeHtml(a.status)}</span>
                </button>
            `
            )
            .join("");

        list.querySelectorAll(".analytics-activity-item").forEach((btn) => {
            btn.addEventListener("click", () => openItemModal(Number(btn.dataset.itemId)));
        });
    }

    function setupAnalytics() {
        $("#refreshAnalyticsBtn").addEventListener("click", loadAnalyticsView);
        ["#anStartDate", "#anEndDate", "#anCategory", "#anType"].forEach((sel) => {
            $(sel).addEventListener("change", loadAnalyticsView);
        });
        $("#anResetFiltersBtn").addEventListener("click", () => {
            $("#anStartDate").value = "";
            $("#anEndDate").value = "";
            $("#anCategory").value = "";
            $("#anType").value = "";
            loadAnalyticsView();
        });
    }

    // -----------------------------------------------------------------------
    // CampusConnect: Anonymous Campus Community
    // -----------------------------------------------------------------------
    async function loadCommunityView() {
        const q = $("#communitySearch").value.trim();
        const cat = $("#communityFilterCat").value;
        const sort = $("#communitySort").value;
        const params = new URLSearchParams();
        if (q) params.set("q", q);
        if (cat) params.set("category", cat);
        if (sort) params.set("sort", sort);

        const list = $("#communityPostsList");
        const empty = $("#communityEmptyState");

        try {
            const data = await apiRequest(`/api/community/posts?${params.toString()}`);
            $("#communityAliasBadge").textContent = data.alias || "Anonymous";
            const posts = data.posts || [];

            if (!posts.length) {
                list.innerHTML = "";
                empty.classList.remove("hidden");
                empty.innerHTML = `<strong class="text-indigo-950 block mb-1">No community posts match your filters</strong><span>Try clearing the search or be the first to start a discussion!</span>`;
                return;
            }

            empty.classList.add("hidden");
            list.innerHTML = posts.map(renderCommunityPost).join("");
            attachCommunityPostListeners(list);
        } catch (err) {
            showToast("Unable to load community posts.", "error");
        }
    }

    function renderCommentNode(comment, repliesByParent, depth = 0) {
        const children = repliesByParent[comment.id] || [];
        const indentCls = depth > 0 ? "ml-5 pl-3 border-l-2 border-indigo-100" : "";
        const childrenHtml = children.map((ch) => renderCommentNode(ch, repliesByParent, depth + 1)).join("");

        return `
            <div class="${indentCls} py-2">
                <div class="bg-slate-50 border border-slate-200 rounded-lg p-2.5 text-xs">
                    <div class="flex items-center justify-between gap-2 mb-1">
                        <strong class="text-teal-800">${escapeHtml(comment.author_alias)}</strong>
                        <div class="flex items-center gap-2">
                            <button type="button" class="reply-comment-btn text-indigo-900 hover:underline font-semibold" data-post-id="${comment.post_id}" data-comment-id="${comment.id}" data-alias="${escapeHtml(comment.author_alias)}">
                                Reply
                            </button>
                            <button type="button" class="report-content-btn text-slate-500 hover:text-red-700" data-type="comment" data-id="${comment.id}">
                                Report
                            </button>
                        </div>
                    </div>
                    <p class="text-slate-700">${escapeHtml(comment.body)}</p>
                </div>
                ${childrenHtml}
            </div>
        `;
    }

    function renderCommunityPost(post) {
        const comments = post.comments || [];
        const topLevel = [];
        const repliesByParent = {};
        comments.forEach((c) => {
            if (c.parent_comment_id) {
                repliesByParent[c.parent_comment_id] = repliesByParent[c.parent_comment_id] || [];
                repliesByParent[c.parent_comment_id].push(c);
            } else {
                topLevel.push(c);
            }
        });

        const commentsHtml = topLevel.length
            ? topLevel.map((c) => renderCommentNode(c, repliesByParent, 0)).join("")
            : `<p class="text-xs text-slate-400">No comments yet. Start the conversation below.</p>`;

        const sampleBadge = post.is_sample
            ? `<span class="text-[11px] font-semibold px-2 py-0.5 rounded-full bg-slate-200 text-slate-700">Sample Post</span>`
            : "";

        return `
            <article class="bg-white border border-slate-200 rounded-xl p-5 shadow-sm">
                <div class="flex items-center justify-between gap-2 flex-wrap mb-2">
                    <div class="flex items-center gap-2 flex-wrap">
                        <span class="text-xs font-bold text-teal-800 bg-teal-50 px-2.5 py-0.5 rounded-full">${escapeHtml(post.author_alias)}</span>
                        <span class="text-xs font-semibold text-indigo-900 bg-indigo-50 px-2.5 py-0.5 rounded-full">${escapeHtml(post.category)}</span>
                        ${sampleBadge}
                    </div>
                    <button type="button" class="report-content-btn text-xs text-slate-500 hover:text-red-700" data-type="post" data-id="${post.id}">
                        Report Post
                    </button>
                </div>
                <h3 class="text-base font-bold text-indigo-950 mb-1">${escapeHtml(post.title)}</h3>
                <p class="text-sm text-slate-700 mb-3 whitespace-pre-line">${escapeHtml(post.body)}</p>

                <div class="flex items-center gap-3 pb-3 border-b border-slate-100">
                    <button type="button" class="helpful-post-btn px-3 py-1 rounded-lg border text-xs font-semibold ${
                        post.user_marked_helpful
                            ? "border-teal-600 bg-teal-50 text-teal-800"
                            : "border-slate-300 bg-white hover:bg-slate-50 text-slate-700"
                    }" data-id="${post.id}">
                        Helpful (${post.helpful_count})
                    </button>
                    <span class="text-xs text-slate-500">${comments.length} ${comments.length === 1 ? "comment" : "comments"}</span>
                </div>

                <div class="mt-3 space-y-1">${commentsHtml}</div>

                <form class="community-comment-form mt-3 flex flex-col gap-2" data-post-id="${post.id}">
                    <div class="reply-indicator hidden text-[11px] text-indigo-900 bg-indigo-50 px-2.5 py-1 rounded flex items-center justify-between">
                        <span class="reply-target-text"></span>
                        <button type="button" class="cancel-reply-btn font-semibold underline">Cancel</button>
                    </div>
                    <div class="flex gap-2">
                        <input type="hidden" name="parent_comment_id" value="">
                        <input type="text" required maxlength="600" placeholder="Add an anonymous comment..."
                            class="flex-1 px-3 py-1.5 border border-slate-300 rounded-lg text-xs focus:outline-none focus:border-indigo-900">
                        <button type="submit" class="px-3.5 py-1.5 rounded-lg bg-indigo-900 hover:bg-indigo-950 text-white text-xs font-semibold">
                            Comment
                        </button>
                    </div>
                </form>
            </article>
        `;
    }

    function attachCommunityPostListeners(container) {
        container.querySelectorAll(".helpful-post-btn").forEach((btn) => {
            btn.addEventListener("click", async () => {
                try {
                    await apiRequest(`/api/community/posts/${btn.dataset.id}/helpful`, { method: "POST" });
                    await loadCommunityView();
                } catch (err) {
                    showToast(err.message, "error");
                }
            });
        });

        container.querySelectorAll(".reply-comment-btn").forEach((btn) => {
            btn.addEventListener("click", () => {
                const form = container.querySelector(`.community-comment-form[data-post-id="${btn.dataset.postId}"]`);
                if (!form) return;
                form.querySelector('input[name="parent_comment_id"]').value = btn.dataset.commentId;
                const indicator = form.querySelector(".reply-indicator");
                indicator.querySelector(".reply-target-text").textContent = `Replying to ${btn.dataset.alias}`;
                indicator.classList.remove("hidden");
                form.querySelector('input[type="text"]').focus();
            });
        });

        container.querySelectorAll(".cancel-reply-btn").forEach((btn) => {
            btn.addEventListener("click", () => {
                const form = btn.closest(".community-comment-form");
                form.querySelector('input[name="parent_comment_id"]').value = "";
                form.querySelector(".reply-indicator").classList.add("hidden");
            });
        });

        container.querySelectorAll(".community-comment-form").forEach((form) => {
            form.addEventListener("submit", async (e) => {
                e.preventDefault();
                const textInput = form.querySelector('input[type="text"]');
                const parentIdVal = form.querySelector('input[name="parent_comment_id"]').value;
                const body = textInput.value.trim();
                if (body.length < 2) return;

                try {
                    await apiRequest(`/api/community/posts/${form.dataset.postId}/comments`, {
                        method: "POST",
                        body: JSON.stringify({
                            body,
                            parent_comment_id: parentIdVal ? Number(parentIdVal) : null,
                        }),
                    });
                    showToast("Comment posted anonymously.", "success");
                    await loadCommunityView();
                } catch (err) {
                    showToast(err.message, "error");
                }
            });
        });

        container.querySelectorAll(".report-content-btn").forEach((btn) => {
            btn.addEventListener("click", () => {
                state.reportTarget = { type: btn.dataset.type, id: Number(btn.dataset.id) };
                $("#communityReportForm").reset();
                $("#communityReportErr").classList.add("hidden");
                $("#communityReportModal").classList.remove("hidden");
            });
        });
    }

    function setupCommunity() {
        $("#communityPostForm").addEventListener("submit", async (e) => {
            e.preventDefault();
            const errBox = $("#communityPostError");
            const okBox = $("#communityPostSuccess");
            const btn = $("#communityPostBtn");
            errBox.classList.add("hidden");
            okBox.classList.add("hidden");

            const payload = {
                category: $("#communityCategory").value,
                title: $("#communityTitle").value.trim(),
                body: $("#communityBody").value.trim(),
            };

            btn.disabled = true;
            btn.textContent = "Publishing...";
            try {
                const res = await apiRequest("/api/community/posts", {
                    method: "POST",
                    body: JSON.stringify(payload),
                });
                $("#communityPostForm").reset();
                okBox.textContent = `Published anonymously as ${res.alias}!`;
                okBox.classList.remove("hidden");
                await loadCommunityView();
            } catch (err) {
                errBox.textContent = err.message;
                errBox.classList.remove("hidden");
            } finally {
                btn.disabled = false;
                btn.textContent = "Publish Anonymously";
            }
        });

        $("#communitySearch").addEventListener("input", () => {
            clearTimeout(state.communitySearchTimer);
            state.communitySearchTimer = setTimeout(loadCommunityView, 250);
        });
        $("#communityFilterCat").addEventListener("change", loadCommunityView);
        $("#communitySort").addEventListener("change", loadCommunityView);

        $("#closeCommunityReportBtn").addEventListener("click", () => {
            $("#communityReportModal").classList.add("hidden");
        });

        $("#communityReportForm").addEventListener("submit", async (e) => {
            e.preventDefault();
            if (!state.reportTarget) return;
            const errBox = $("#communityReportErr");
            errBox.classList.add("hidden");
            try {
                await apiRequest("/api/community/report", {
                    method: "POST",
                    body: JSON.stringify({
                        target_type: state.reportTarget.type,
                        target_id: state.reportTarget.id,
                        reason: $("#communityReportReason").value.trim(),
                    }),
                });
                $("#communityReportModal").classList.add("hidden");
                showToast("Report submitted for admin moderation.", "success");
            } catch (err) {
                errBox.textContent = err.message;
                errBox.classList.remove("hidden");
            }
        });
    }

    // -----------------------------------------------------------------------
    // Modern Inbox Dashboard (Messages, Notifications, My Claims + Demo Modal)
    // -----------------------------------------------------------------------
    function formatTimeShort(isoString) {
        if (!isoString) return "";
        const d = new Date(isoString);
        if (Number.isNaN(d.getTime())) return "";
        return d.toLocaleString([], { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" });
    }

    function openInboxAuthModal() {
        $("#studentLoginError").classList.add("hidden");
        $("#studentRegError").classList.add("hidden");
        $("#inboxAuthModal").classList.remove("hidden");
    }

    function closeInboxAuthModal() {
        $("#inboxAuthModal").classList.add("hidden");
    }

    function switchInboxTab(tabName) {
        state.activeInboxTab = tabName;
        $$(".inbox-tab-btn").forEach((btn) => {
            const active = btn.dataset.inboxTab === tabName;
            btn.setAttribute("aria-selected", String(active));
            btn.classList.toggle("border-indigo-900", active);
            btn.classList.toggle("text-indigo-900", active);
            btn.classList.toggle("font-semibold", active);
            btn.classList.toggle("border-transparent", !active);
            btn.classList.toggle("text-slate-600", !active);
        });

        $$(".inbox-tab-panel").forEach((panel) => {
            panel.classList.toggle("hidden", panel.id !== `inboxTab-${tabName}`);
        });
    }

    async function checkStudentSession() {
        try {
            const info = await apiRequest("/api/auth/session");
            state.studentAuthenticated = Boolean(info.authenticated);
            state.studentUser = info.authenticated ? info : null;

            const badge = $("#inboxBadge");
            if (info.authenticated && info.unread_count > 0) {
                badge.textContent = info.unread_count;
                badge.classList.remove("hidden");
            } else {
                badge.classList.add("hidden");
            }
            return info;
        } catch (err) {
            state.studentAuthenticated = false;
            state.studentUser = null;
            $("#inboxBadge").classList.add("hidden");
            return { authenticated: false };
        }
    }

    async function loadInboxView() {
        const info = await checkStudentSession();
        if (!info.authenticated) {
            $("#inboxUnauthState").classList.remove("hidden");
            $("#studentInboxWorkspace").classList.add("hidden");
            $("#studentAliasPill").classList.add("hidden");
            $("#studentLogoutBtn").classList.add("hidden");
            $("#refreshInboxBtn").classList.add("hidden");
            $("#openInboxAuthBtn").textContent = "Sign In / Demo Mode";
            $("#tabMessagesBadge").classList.add("hidden");
            $("#tabNotifsBadge").classList.add("hidden");
            $("#tabClaimsBadge").classList.add("hidden");
            return;
        }

        $("#inboxUnauthState").classList.add("hidden");
        $("#studentInboxWorkspace").classList.remove("hidden");
        $("#studentAliasPill").classList.remove("hidden");
        $("#studentAliasPill").textContent = `Alias: ${info.community_alias || info.username}${info.is_demo ? " (Demo Mode)" : ""}`;
        $("#studentLogoutBtn").classList.remove("hidden");
        $("#refreshInboxBtn").classList.remove("hidden");
        $("#openInboxAuthBtn").textContent = "Switch Account";

        try {
            const data = await apiRequest("/api/inbox");
            state.inboxThreads = data.threads || [];
            const notifs = data.notifications || [];
            const claims = data.my_claims || [];

            // Update tab badges
            const unreadThreadMsgs = state.inboxThreads.reduce((acc, t) => acc + (t.unread_count || 0), 0);
            const unreadNotifs = notifs.filter((n) => !n.is_read).length;

            $("#tabMessagesBadge").textContent = unreadThreadMsgs;
            $("#tabMessagesBadge").classList.toggle("hidden", unreadThreadMsgs === 0);

            $("#tabNotifsBadge").textContent = unreadNotifs;
            $("#tabNotifsBadge").classList.toggle("hidden", unreadNotifs === 0);

            $("#tabClaimsBadge").textContent = claims.length;
            $("#tabClaimsBadge").classList.toggle("hidden", claims.length === 0);

            renderInboxThreads();
            renderStudentNotifications(notifs);
            renderStudentClaims(claims);
        } catch (err) {
            showToast(err.message, "error");
        }
    }

    function renderInboxThreads() {
        const threads = state.inboxThreads;
        const emptyBox = $("#inboxMessagesEmpty");
        const twoCol = $("#inboxTwoCol");
        const list = $("#inboxConversationList");
        $("#threadCountLabel").textContent = String(threads.length);

        if (!threads.length) {
            emptyBox.classList.remove("hidden");
            twoCol.classList.add("hidden");
            return;
        }

        emptyBox.classList.add("hidden");
        twoCol.classList.remove("hidden");

        // Auto-select first thread if none active or active no longer exists
        if (!state.activeThreadKey || !threads.some((t) => t.thread_key === state.activeThreadKey)) {
            state.activeThreadKey = threads[0].thread_key;
        }

        list.innerHTML = threads
            .map((t) => {
                const isSelected = t.thread_key === state.activeThreadKey;
                const thumb = t.item_image_url
                    ? `<img src="${escapeHtml(t.item_image_url)}" alt="" class="w-11 h-11 rounded-lg object-cover border border-slate-200 shrink-0">`
                    : `<div class="w-11 h-11 rounded-lg bg-slate-100 border border-slate-200 flex items-center justify-center text-[10px] text-slate-400 shrink-0">Item</div>`;
                const unreadDot =
                    t.unread_count > 0
                        ? `<span class="w-2.5 h-2.5 rounded-full bg-teal-600 shrink-0" title="Unread messages"></span>`
                        : "";

                return `
                    <button type="button" class="inbox-thread-item w-full text-left p-3.5 flex items-start gap-3 transition ${
                        isSelected ? "bg-indigo-50/80 border-l-4 border-l-indigo-900" : "bg-white hover:bg-slate-50"
                    }" data-thread-key="${escapeHtml(t.thread_key)}">
                        ${thumb}
                        <div class="flex-1 min-w-0">
                            <div class="flex items-center justify-between gap-2">
                                <strong class="text-xs font-bold text-indigo-950 truncate">${escapeHtml(t.other_user_alias)}</strong>
                                <div class="flex items-center gap-1.5 shrink-0">
                                    <span class="text-[10px] text-slate-400">${escapeHtml(formatTimeShort(t.last_timestamp))}</span>
                                    ${unreadDot}
                                </div>
                            </div>
                            <div class="text-[11px] font-medium text-slate-700 truncate">${escapeHtml(t.item_title)} <span class="font-mono text-slate-400">(${escapeHtml(t.item_reference)})</span></div>
                            <p class="text-xs text-slate-500 truncate mt-0.5">${escapeHtml(t.last_message)}</p>
                        </div>
                    </button>
                `;
            })
            .join("");

        list.querySelectorAll(".inbox-thread-item").forEach((btn) => {
            btn.addEventListener("click", () => {
                state.activeThreadKey = btn.dataset.threadKey;
                renderInboxThreads();
                // On mobile, show right pane
                $("#inboxThreadListPane").classList.add("hidden", "lg:flex");
                $("#inboxActiveThreadPane").classList.remove("hidden");
            });
        });

        renderActiveThread();
    }

    function renderActiveThread() {
        const thread = state.inboxThreads.find((t) => t.thread_key === state.activeThreadKey);
        if (!thread) {
            $("#inboxNoThreadSelected").classList.remove("hidden");
            $("#inboxActiveThreadContent").classList.add("hidden");
            return;
        }

        $("#inboxNoThreadSelected").classList.add("hidden");
        $("#inboxActiveThreadContent").classList.remove("hidden");

        $("#activeThreadAlias").textContent = thread.other_user_alias;
        $("#activeThreadRef").textContent = thread.item_reference;
        $("#activeThreadItemTitle").textContent = thread.item_title;
        $("#activeThreadZone").textContent = thread.item_zone || "Campus";

        const statusEl = $("#activeThreadStatus");
        statusEl.textContent = thread.item_status;
        statusEl.className = `inline-block text-[11px] font-semibold px-2 py-0.5 rounded-full ${getStatusBadgeClasses(thread.item_status)}`;

        $("#activeThreadThumb").innerHTML = thread.item_image_url
            ? `<img src="${escapeHtml(thread.item_image_url)}" alt="" class="w-full h-full object-cover">`
            : `<div class="w-full h-full flex items-center justify-center text-[10px] text-slate-400">Item</div>`;

        $("#activeThreadViewItemBtn").onclick = () => openItemModal(thread.item_id);

        const bubbles = $("#inboxMessageBubbles");
        bubbles.innerHTML = thread.messages
            .map((m) => {
                const timeStr = formatTimeShort(m.created_at);
                if (m.is_mine) {
                    return `
                        <div class="flex flex-col items-end">
                            <div class="max-w-[82%] bg-indigo-900 text-white rounded-2xl rounded-br-sm px-4 py-2.5 text-sm shadow-sm">
                                <p>${escapeHtml(m.body)}</p>
                            </div>
                            <span class="text-[10px] text-slate-400 mt-1">${escapeHtml(timeStr)}</span>
                        </div>
                    `;
                }
                return `
                    <div class="flex flex-col items-start">
                        <div class="max-w-[82%] bg-white border border-slate-200 text-slate-800 rounded-2xl rounded-bl-sm px-4 py-2.5 text-sm shadow-sm">
                            <div class="text-[11px] font-semibold text-teal-700 mb-0.5">${escapeHtml(m.sender_alias)}</div>
                            <p>${escapeHtml(m.body)}</p>
                        </div>
                        <span class="text-[10px] text-slate-400 mt-1">${escapeHtml(timeStr)}</span>
                    </div>
                `;
            })
            .join("");

        bubbles.scrollTop = bubbles.scrollHeight;
    }

    function renderStudentNotifications(notifs) {
        const list = $("#studentNotificationsList");
        if (!notifs.length) {
            list.innerHTML = `<div class="text-center py-8 text-sm text-slate-500">No notifications yet.</div>`;
            return;
        }
        list.innerHTML = notifs
            .map(
                (n) => `
                <div class="p-3.5 rounded-xl border ${n.is_read ? "bg-slate-50 border-slate-200" : "bg-teal-50/70 border-teal-200"} flex items-start justify-between gap-3">
                    <div>
                        <div class="flex items-center gap-2">
                            <strong class="text-sm text-indigo-950">${escapeHtml(n.title)}</strong>
                            ${!n.is_read ? '<span class="text-[10px] font-bold px-2 py-0.5 rounded-full bg-teal-600 text-white">New</span>' : ""}
                        </div>
                        <p class="text-xs text-slate-700 mt-1">${escapeHtml(n.message)}</p>
                        <span class="text-[10px] text-slate-400 block mt-1">${escapeHtml(formatTimeShort(n.created_at))}</span>
                    </div>
                    ${n.item_id ? `<button type="button" class="notif-view-item-btn px-2.5 py-1 rounded-lg border border-slate-300 bg-white hover:bg-slate-50 text-indigo-900 text-xs font-semibold shrink-0" data-item-id="${n.item_id}">View Item</button>` : ""}
                </div>
            `
            )
            .join("");

        list.querySelectorAll(".notif-view-item-btn").forEach((btn) => {
            btn.addEventListener("click", () => openItemModal(Number(btn.dataset.itemId)));
        });
    }

    function renderStudentClaims(claims) {
        const list = $("#studentClaimsList");
        if (!claims.length) {
            list.innerHTML = `
                <div class="text-center py-8">
                    <p class="text-sm text-slate-500 mb-3">You have not submitted any ownership claims yet.</p>
                    <button type="button" class="claims-browse-btn px-4 py-2 rounded-lg bg-indigo-900 text-white text-xs font-semibold">Browse Lost &amp; Found Items</button>
                </div>
            `;
            list.querySelector(".claims-browse-btn").addEventListener("click", () => navigateTo("browse"));
            return;
        }
        list.innerHTML = claims
            .map((c) => {
                const badgeCls =
                    c.claim_status === "Verified"
                        ? "bg-emerald-100 text-emerald-800"
                        : c.claim_status === "Rejected"
                        ? "bg-red-100 text-red-800"
                        : "bg-amber-100 text-amber-800";
                return `
                    <div class="flex flex-wrap items-center justify-between gap-3 p-4 rounded-xl border border-slate-200 bg-slate-50 text-sm">
                        <div>
                            <div class="flex items-center gap-2 flex-wrap">
                                <strong class="font-mono text-xs text-indigo-950">${escapeHtml(c.claim_reference)}</strong>
                                <span class="text-slate-700 font-semibold">${escapeHtml(c.item_title)}</span>
                                <span class="font-mono text-xs text-slate-500">(${escapeHtml(c.item_reference)})</span>
                            </div>
                            ${
                                c.claim_status === "Verified"
                                    ? `<div class="text-xs text-emerald-800 font-medium mt-1">Approved! Arrange collection at the College Lost-and-Found Desk / Social Welfare Dean's Office (subject to college approval).</div>`
                                    : ""
                            }
                        </div>
                        <div class="flex items-center gap-2">
                            <span class="inline-block text-xs font-semibold px-2.5 py-0.5 rounded-full ${badgeCls}">${escapeHtml(c.claim_status)}</span>
                            <button type="button" class="claim-view-item-btn px-3 py-1 rounded-lg border border-slate-300 bg-white hover:bg-slate-50 text-indigo-900 text-xs font-semibold" data-item-id="${c.item_id}">
                                View Item
                            </button>
                        </div>
                    </div>
                `;
            })
            .join("");

        list.querySelectorAll(".claim-view-item-btn").forEach((btn) => {
            btn.addEventListener("click", () => openItemModal(Number(btn.dataset.itemId)));
        });
    }

    function setupInbox() {
        $("#openInboxAuthBtn").addEventListener("click", openInboxAuthModal);
        $("#emptyOpenAuthBtn").addEventListener("click", openInboxAuthModal);
        $("#closeInboxAuthBtn").addEventListener("click", closeInboxAuthModal);
        $("#inboxAuthModal").addEventListener("click", (e) => {
            if (e.target === $("#inboxAuthModal")) closeInboxAuthModal();
        });

        $$(".inbox-tab-btn").forEach((btn) => {
            btn.addEventListener("click", () => switchInboxTab(btn.dataset.inboxTab));
        });

        $("#mobileBackToThreadsBtn").addEventListener("click", () => {
            $("#inboxThreadListPane").classList.remove("hidden");
        });

        $("#inboxComposerForm").addEventListener("submit", async (e) => {
            e.preventDefault();
            const thread = state.inboxThreads.find((t) => t.thread_key === state.activeThreadKey);
            if (!thread) return;

            const input = $("#inboxComposerInput");
            const sendBtn = $("#inboxComposerSendBtn");
            const body = input.value.trim();
            if (body.length < 2) return;

            sendBtn.disabled = true;
            try {
                await apiRequest("/api/messages/reply", {
                    method: "POST",
                    body: JSON.stringify({
                        item_id: thread.item_id,
                        recipient_user_id: thread.other_user_id,
                        body,
                    }),
                });
                input.value = "";
                await loadInboxView();
            } catch (err) {
                showToast(err.message, "error");
            } finally {
                sendBtn.disabled = false;
            }
        });

        async function doStudentLogin(username, password) {
            const errBox = $("#studentLoginError");
            errBox.classList.add("hidden");
            try {
                await apiRequest("/api/auth/login", {
                    method: "POST",
                    body: JSON.stringify({ username, password }),
                });
                closeInboxAuthModal();
                showToast("Signed in.", "success");
                await loadInboxView();
                if (state.currentView === "my-reports") await loadMyReportsView();
            } catch (err) {
                errBox.textContent = err.message;
                errBox.classList.remove("hidden");
            }
        }

        $("#studentLoginForm").addEventListener("submit", (e) => {
            e.preventDefault();
            doStudentLogin($("#studentUsername").value.trim(), $("#studentPassword").value);
        });

        $$(".demo-student-btn").forEach((btn) => {
            btn.addEventListener("click", () => {
                doStudentLogin(btn.dataset.user, btn.dataset.pass);
            });
        });

        $("#studentRegisterForm").addEventListener("submit", async (e) => {
            e.preventDefault();
            const errBox = $("#studentRegError");
            errBox.classList.add("hidden");
            try {
                await apiRequest("/api/auth/register", {
                    method: "POST",
                    body: JSON.stringify({
                        username: $("#regUsername").value.trim(),
                        display_name: $("#regDisplayName").value.trim(),
                        password: $("#regPassword").value,
                    }),
                });
                closeInboxAuthModal();
                showToast("Account created & signed in!", "success");
                await loadInboxView();
            } catch (err) {
                errBox.textContent = err.message;
                errBox.classList.remove("hidden");
            }
        });

        $("#studentLogoutBtn").addEventListener("click", async () => {
            await apiRequest("/api/auth/logout", { method: "POST" });
            state.inboxThreads = [];
            state.activeThreadKey = null;
            showToast("Signed out.");
            await loadInboxView();
            if (state.currentView === "my-reports") await loadMyReportsView();
        });

        $("#markInboxReadBtn").addEventListener("click", async () => {
            await apiRequest("/api/inbox/read", { method: "POST" });
            await loadInboxView();
        });

        $("#refreshInboxBtn").addEventListener("click", loadInboxView);
    }

    // -----------------------------------------------------------------------
    // Admin Demo Dashboard
    // -----------------------------------------------------------------------
    async function checkAdminSession() {
        try {
            const sessionInfo = await apiRequest("/api/admin/session");
            state.adminAuthenticated = Boolean(sessionInfo.authenticated);
            updateAdminUI(sessionInfo);
            if (state.adminAuthenticated) {
                await loadAdminDashboardData();
            }
        } catch (err) {
            state.adminAuthenticated = false;
            updateAdminUI({ authenticated: false });
        }
    }

    function updateAdminUI(sessionInfo) {
        if (sessionInfo.authenticated) {
            $("#adminLoginPanel").classList.add("hidden");
            $("#adminWorkspace").classList.remove("hidden");
            $("#adminUserBar").classList.remove("hidden");
            $("#adminUserLabel").textContent = `Signed in as ${sessionInfo.display_name || sessionInfo.username}`;
        } else {
            $("#adminLoginPanel").classList.remove("hidden");
            $("#adminWorkspace").classList.add("hidden");
            $("#adminUserBar").classList.add("hidden");
        }
    }

    async function loadAdminDashboardData() {
        const typeFilter = $("#adminFilterType").value;
        const statusFilter = $("#adminFilterStatus").value;
        const searchQ = $("#adminSearchInput").value.trim();

        const params = new URLSearchParams();
        if (typeFilter) params.set("type", typeFilter);
        if (statusFilter) params.set("status", statusFilter);
        if (searchQ) params.set("q", searchQ);

        try {
            const [itemsData, claimsData, stats, notifsData, commData] = await Promise.all([
                apiRequest(`/api/admin/items?${params.toString()}`),
                apiRequest("/api/admin/claims"),
                apiRequest("/api/stats"),
                apiRequest("/api/admin/notifications"),
                apiRequest("/api/admin/community"),
            ]);

            renderAdminSummary(stats, claimsData.claims || []);
            renderAdminNotifications(notifsData.notifications || []);
            renderAdminItemsTable(itemsData.items || []);
            renderAdminClaims(claimsData.claims || []);
            renderAdminCommunityModeration(commData);
        } catch (err) {
            if (err.status === 401) {
                state.adminAuthenticated = false;
                updateAdminUI({ authenticated: false });
            } else {
                showToast(err.message, "error");
            }
        }
    }

    function renderAdminCommunityModeration(commData) {
        const container = $("#adminCommunityList");
        const posts = commData.posts || [];
        const comments = commData.comments || [];

        if (!posts.length && !comments.length) {
            container.innerHTML = `<p class="text-xs text-slate-500">No community posts to moderate.</p>`;
            return;
        }

        const postRows = posts
            .map((p) => {
                const statusBadge =
                    p.status === "active"
                        ? "bg-emerald-100 text-emerald-800"
                        : "bg-red-100 text-red-800";
                return `
                    <div class="border border-slate-200 rounded-lg p-3 bg-slate-50 flex flex-wrap items-center justify-between gap-3 text-xs">
                        <div>
                            <div class="flex items-center gap-2 mb-1">
                                <strong class="text-indigo-950">[Post #${p.id}] ${escapeHtml(p.title)}</strong>
                                <span class="px-2 py-0.5 rounded-full font-semibold ${statusBadge}">${escapeHtml(p.status)}</span>
                                ${p.report_count > 0 ? `<span class="px-2 py-0.5 rounded-full bg-amber-100 text-amber-800 font-semibold">${p.report_count} report(s)</span>` : ""}
                            </div>
                            <div class="text-slate-600">By ${escapeHtml(p.author_alias)} &bull; ${escapeHtml(p.category)}</div>
                        </div>
                        <div class="flex gap-1.5">
                            ${p.status !== "hidden" ? `<button type="button" class="mod-action-btn px-2.5 py-1 rounded bg-amber-600 text-white font-semibold" data-type="post" data-id="${p.id}" data-status="hidden">Hide</button>` : ""}
                            ${p.status !== "removed" ? `<button type="button" class="mod-action-btn px-2.5 py-1 rounded bg-red-600 text-white font-semibold" data-type="post" data-id="${p.id}" data-status="removed">Remove</button>` : ""}
                            ${p.status !== "active" ? `<button type="button" class="mod-action-btn px-2.5 py-1 rounded bg-teal-600 text-white font-semibold" data-type="post" data-id="${p.id}" data-status="active">Restore</button>` : ""}
                        </div>
                    </div>
                `;
            })
            .join("");

        const commentRows = comments
            .map((c) => `
                <div class="border border-amber-200 rounded-lg p-3 bg-amber-50/50 flex flex-wrap items-center justify-between gap-3 text-xs">
                    <div>
                        <strong class="text-indigo-950">[Comment #${c.id} on Post #${c.post_id}]</strong>
                        <span class="ml-1 font-semibold">(${escapeHtml(c.status)}, ${c.report_count} reports)</span>
                        <div class="text-slate-700 mt-0.5">${escapeHtml(c.body)}</div>
                    </div>
                    <div class="flex gap-1.5">
                        ${c.status !== "hidden" ? `<button type="button" class="mod-action-btn px-2.5 py-1 rounded bg-amber-600 text-white font-semibold" data-type="comment" data-id="${c.id}" data-status="hidden">Hide</button>` : ""}
                        ${c.status !== "removed" ? `<button type="button" class="mod-action-btn px-2.5 py-1 rounded bg-red-600 text-white font-semibold" data-type="comment" data-id="${c.id}" data-status="removed">Remove</button>` : ""}
                        ${c.status !== "active" ? `<button type="button" class="mod-action-btn px-2.5 py-1 rounded bg-teal-600 text-white font-semibold" data-type="comment" data-id="${c.id}" data-status="active">Restore</button>` : ""}
                    </div>
                </div>
            `)
            .join("");

        container.innerHTML = postRows + commentRows;
        container.querySelectorAll(".mod-action-btn").forEach((btn) => {
            btn.addEventListener("click", async () => {
                try {
                    await apiRequest(`/api/admin/community/${btn.dataset.type}/${btn.dataset.id}`, {
                        method: "PATCH",
                        body: JSON.stringify({ status: btn.dataset.status }),
                    });
                    showToast(`Content marked as ${btn.dataset.status}.`, "success");
                    await loadAdminDashboardData();
                } catch (err) {
                    showToast(err.message, "error");
                }
            });
        });
    }

    function renderAdminNotifications(notifs) {
        const list = $("#adminNotificationsList");
        if (!notifs.length) {
            list.innerHTML = `<p class="text-xs text-slate-500">No admin notifications.</p>`;
            return;
        }
        list.innerHTML = notifs
            .slice(0, 6)
            .map(
                (n) => `
                <div class="p-2.5 rounded-lg border text-xs ${n.is_read ? "bg-slate-50 border-slate-200" : "bg-amber-50 border-amber-200"}">
                    <strong class="text-indigo-950">${escapeHtml(n.title)}</strong> &mdash;
                    <span class="text-slate-700">${escapeHtml(n.message)}</span>
                </div>
            `
            )
            .join("");
    }

    function renderAdminSummary(stats, claims) {
        const pendingClaims = claims.filter((c) => c.claim_status === "Pending Review").length;
        const cardCls = "bg-white border border-slate-200 rounded-lg p-3.5 shadow-sm";
        $("#adminSummaryStrip").innerHTML = `
            <div class="${cardCls}"><span class="text-xs text-slate-500 block">Total Reports</span><strong class="text-xl font-bold text-indigo-950">${stats.total_reports}</strong></div>
            <div class="${cardCls}"><span class="text-xs text-slate-500 block">Lost Items</span><strong class="text-xl font-bold text-indigo-950">${stats.lost_items}</strong></div>
            <div class="${cardCls}"><span class="text-xs text-slate-500 block">Found Items</span><strong class="text-xl font-bold text-indigo-950">${stats.found_items}</strong></div>
            <div class="${cardCls}"><span class="text-xs text-slate-500 block">Returned</span><strong class="text-xl font-bold text-indigo-950">${stats.returned_items}</strong></div>
            <div class="${cardCls}"><span class="text-xs text-slate-500 block">Pending Claims</span><strong class="text-xl font-bold text-indigo-950">${pendingClaims}</strong></div>
        `;
    }

    function renderAdminItemsTable(items) {
        const tbody = $("#adminItemsTbody");
        if (!items.length) {
            tbody.innerHTML = `<tr><td colspan="8" class="py-4 text-slate-500">No items match the selected admin filters.</td></tr>`;
            return;
        }

        const statuses = ["Pending", "Approved", "Claim Submitted", "Returned", "Closed"];

        tbody.innerHTML = items
            .map((item) => {
                const optionsHtml = statuses
                    .map(
                        (st) =>
                            `<option value="${st}" ${item.status === st ? "selected" : ""}>${st}</option>`
                    )
                    .join("");

                const thumbHtml =
                    item.image_urls && item.image_urls.length
                        ? `<img src="${escapeHtml(item.image_urls[0])}" alt="" class="w-10 h-10 rounded object-cover border border-slate-200">`
                        : `<div class="w-10 h-10 rounded bg-slate-100 border border-slate-200 flex items-center justify-center text-[10px] text-slate-400">None</div>`;

                const approveBtn =
                    item.status === "Pending"
                        ? `<button type="button" class="admin-quick-status px-2.5 py-1 rounded bg-teal-600 hover:bg-teal-700 text-white text-xs font-semibold" data-id="${item.id}" data-status="Approved">Approve</button>`
                        : "";

                const closeBtn =
                    item.status !== "Closed" && item.status !== "Returned"
                        ? `<button type="button" class="admin-quick-status px-2.5 py-1 rounded border border-red-200 bg-white hover:bg-red-50 text-red-700 text-xs font-semibold" data-id="${item.id}" data-status="Closed">Close</button>`
                        : "";

                const typeBadge =
                    item.report_type === "found"
                        ? "bg-teal-100 text-teal-800"
                        : "bg-red-100 text-red-800";

                return `
                    <tr class="hover:bg-slate-50">
                        <td class="py-2.5 px-2.5">${thumbHtml}</td>
                        <td class="py-2.5 px-2.5 font-mono text-xs text-slate-600">${escapeHtml(item.reference_code)}</td>
                        <td class="py-2.5 px-2.5">
                            <span class="font-semibold text-indigo-950">${escapeHtml(item.title)}</span>
                            ${item.is_sample ? '<span class="ml-1 inline-block text-[11px] font-semibold px-2 py-0.5 rounded-full bg-slate-200 text-slate-700">Sample</span>' : ""}
                            ${item.box_code ? `<span class="ml-1 inline-block text-[11px] font-mono font-semibold px-2 py-0.5 rounded-full bg-teal-50 border border-teal-200 text-teal-800">Box #${escapeHtml(item.box_code)}</span>` : ""}
                        </td>
                        <td class="py-2.5 px-2.5"><span class="inline-block text-xs font-semibold px-2 py-0.5 rounded-full ${typeBadge}">${item.report_type === "found" ? "Found" : "Lost"}</span></td>
                        <td class="py-2.5 px-2.5 text-slate-600">${escapeHtml(item.category)}</td>
                        <td class="py-2.5 px-2.5 text-slate-600">${escapeHtml(item.item_date)}</td>
                        <td class="py-2.5 px-2.5"><span class="inline-block text-xs font-semibold px-2 py-0.5 rounded-full ${getStatusBadgeClasses(item.status)}">${escapeHtml(item.status)}</span></td>
                        <td class="py-2.5 px-2.5">
                            <div class="flex items-center gap-1.5 flex-wrap">
                                ${approveBtn}
                                ${closeBtn}
                                <select class="admin-status-select px-2 py-1 border border-slate-300 rounded text-xs bg-white" data-id="${item.id}" aria-label="Update status for ${escapeHtml(item.reference_code)}">
                                    ${optionsHtml}
                                </select>
                            </div>
                        </td>
                    </tr>
                `;
            })
            .join("");

        tbody.querySelectorAll(".admin-quick-status").forEach((btn) => {
            btn.addEventListener("click", () => updateItemStatus(Number(btn.dataset.id), btn.dataset.status));
        });

        tbody.querySelectorAll(".admin-status-select").forEach((sel) => {
            sel.addEventListener("change", () => updateItemStatus(Number(sel.dataset.id), sel.value));
        });
    }

    async function updateItemStatus(itemId, newStatus) {
        try {
            await apiRequest(`/api/admin/items/${itemId}/status`, {
                method: "PATCH",
                body: JSON.stringify({ status: newStatus }),
            });
            showToast(`Item status updated to ${newStatus}.`, "success");
            await loadAdminDashboardData();
        } catch (err) {
            showToast(err.message, "error");
        }
    }

    function renderAdminClaims(claims) {
        const container = $("#adminClaimsList");
        if (!claims.length) {
            container.innerHTML = `<p class="text-sm text-slate-500">No ownership claims have been submitted yet.</p>`;
            return;
        }

        container.innerHTML = claims
            .map((claim) => {
                const statusClass =
                    claim.claim_status === "Verified"
                        ? "bg-emerald-100 text-emerald-800"
                        : claim.claim_status === "Rejected"
                        ? "bg-red-100 text-red-800"
                        : "bg-amber-100 text-amber-800";

                const actionButtons =
                    claim.claim_status === "Pending Review"
                        ? `
                            <button type="button" class="claim-action-btn px-3 py-1.5 rounded-lg bg-teal-600 hover:bg-teal-700 text-white text-xs font-semibold" data-claim-id="${claim.id}" data-status="Verified" data-return="true">
                                Verify &amp; Mark Returned
                            </button>
                            <button type="button" class="claim-action-btn px-3 py-1.5 rounded-lg border border-red-200 bg-white hover:bg-red-50 text-red-700 text-xs font-semibold" data-claim-id="${claim.id}" data-status="Rejected" data-return="false">
                                Reject Claim
                            </button>
                        `
                        : `<span class="text-xs text-slate-500">Reviewed (${escapeHtml(claim.claim_status)})</span>`;

                return `
                    <article class="border border-slate-200 rounded-xl p-4 bg-slate-50">
                        <div class="flex items-center justify-between gap-2 flex-wrap mb-3">
                            <div class="text-sm">
                                <strong class="text-indigo-950">${escapeHtml(claim.claim_reference)}</strong>
                                &bull; Item: <code class="font-mono text-xs bg-white px-1.5 py-0.5 rounded border border-slate-200">${escapeHtml(claim.item_reference)}</code>
                                <span class="text-slate-700">(${escapeHtml(claim.item_title)})</span>
                            </div>
                            <span class="inline-block text-xs font-semibold px-2.5 py-0.5 rounded-full ${statusClass}">${escapeHtml(claim.claim_status)}</span>
                        </div>
                        <div class="grid grid-cols-1 md:grid-cols-2 gap-3 mb-3">
                            <div class="bg-white border border-slate-200 rounded-lg p-3 text-sm space-y-1.5">
                                <strong class="block text-xs uppercase text-slate-500">Claimant's Private Explanation</strong>
                                <div class="text-slate-800">${escapeHtml(claim.ownership_explanation)}</div>
                                ${
                                    claim.supporting_info
                                        ? `<div class="text-xs text-slate-600"><strong>Supporting info:</strong> ${escapeHtml(claim.supporting_info)}</div>`
                                        : ""
                                }
                                ${
                                    claim.claimant_contact
                                        ? `<div class="text-xs text-slate-500"><strong>Contact:</strong> ${escapeHtml(claim.claimant_contact)}</div>`
                                        : ""
                                }
                            </div>
                            <div class="bg-white border border-slate-200 rounded-lg p-3 text-sm">
                                <strong class="block text-xs uppercase text-slate-500 mb-1">Item's Hidden Staff Notes</strong>
                                <div class="text-slate-800">${escapeHtml(claim.item_private_notes || "No private notes recorded on this item.")}</div>
                            </div>
                        </div>
                        <div class="flex items-center gap-2 flex-wrap">${actionButtons}</div>
                    </article>
                `;
            })
            .join("");

        container.querySelectorAll(".claim-action-btn").forEach((btn) => {
            btn.addEventListener("click", async () => {
                const claimId = Number(btn.dataset.claimId);
                const status = btn.dataset.status;
                const markReturned = btn.dataset.return === "true";
                try {
                    await apiRequest(`/api/admin/claims/${claimId}`, {
                        method: "PATCH",
                        body: JSON.stringify({ status, mark_returned: markReturned }),
                    });
                    showToast(`Claim marked as ${status}.`, "success");
                    await loadAdminDashboardData();
                } catch (err) {
                    showToast(err.message, "error");
                }
            });
        });
    }

    function setupAdmin() {
        $("#fillDemoCredsBtn").addEventListener("click", () => {
            $("#adminUsername").value = "dean_staff";
            $("#adminPassword").value = "campusfind-demo";
        });

        $("#adminLoginForm").addEventListener("submit", async (e) => {
            e.preventDefault();
            const errBox = $("#adminLoginError");
            const loginBtn = $("#adminLoginBtn");
            errBox.classList.add("hidden");

            loginBtn.disabled = true;
            loginBtn.textContent = "Signing in...";

            try {
                const res = await apiRequest("/api/admin/login", {
                    method: "POST",
                    body: JSON.stringify({
                        username: $("#adminUsername").value.trim(),
                        password: $("#adminPassword").value,
                    }),
                });
                state.adminAuthenticated = true;
                updateAdminUI(res);
                showToast("Signed in to Admin Demo.", "success");
                await loadAdminDashboardData();
            } catch (err) {
                errBox.textContent = err.message;
                errBox.classList.remove("hidden");
            } finally {
                loginBtn.disabled = false;
                loginBtn.textContent = "Sign In to Dashboard";
            }
        });

        $("#adminLogoutBtn").addEventListener("click", async () => {
            await apiRequest("/api/admin/logout", { method: "POST" });
            state.adminAuthenticated = false;
            updateAdminUI({ authenticated: false });
            $("#adminPassword").value = "";
            showToast("Signed out.");
        });

        $("#adminSearchInput").addEventListener("input", () => {
            clearTimeout(state.adminSearchTimer);
            state.adminSearchTimer = setTimeout(loadAdminDashboardData, 250);
        });
        $("#adminFilterType").addEventListener("change", loadAdminDashboardData);
        $("#adminFilterStatus").addEventListener("change", loadAdminDashboardData);
        $("#adminRefreshBtn").addEventListener("click", loadAdminDashboardData);
        $("#adminMarkReadBtn").addEventListener("click", async () => {
            await apiRequest("/api/admin/notifications/read", { method: "POST" });
            await loadAdminDashboardData();
        });

        $("#adminDropBoxForm").addEventListener("submit", async (e) => {
            e.preventDefault();
            const errBox = $("#adminDropBoxErr");
            const btn = $("#dbSubmitBtn");
            errBox.classList.add("hidden");

            const payload = {
                report_type: $("#dbType").value,
                box_code: $("#dbBoxCode").value.trim().toUpperCase(),
                title: $("#dbTitle").value.trim(),
                category: $("#dbCategory").value,
                location_zone: $("#dbZone").value,
                location: $("#dbLocation").value.trim(),
                description: $("#dbDescription").value.trim(),
            };

            btn.disabled = true;
            btn.textContent = "Logging...";
            try {
                const res = await apiRequest("/api/admin/dropbox-entry", {
                    method: "POST",
                    body: JSON.stringify(payload),
                });
                $("#adminDropBoxForm").reset();
                showToast(res.message, "success");
                await loadAdminDashboardData();
            } catch (err) {
                errBox.textContent = err.message;
                errBox.classList.remove("hidden");
            } finally {
                btn.disabled = false;
                btn.textContent = "Add Drop Box Entry";
            }
        });
    }

    // -----------------------------------------------------------------------
    // App Initialization
    // -----------------------------------------------------------------------
    function init() {
        setupNavigation();
        setupBrowseFilters();
        setupMyReports();
        setupPhotoUpload();
        setupReportForm();
        setupModalAndClaims();
        setupAnalytics();
        setupCommunity();
        setupInbox();
        setupAdmin();

        checkStudentSession();
        const initialHash = window.location.hash.replace("#", "");
        navigateTo(initialHash || "home");
    }

    document.addEventListener("DOMContentLoaded", init);
})();

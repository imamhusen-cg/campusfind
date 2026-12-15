/**
 * app.js - Frontend logic for CampusFind (College Lost-and-Found Portal).
 *
 * Features:
 * - Multi-photo upload with drag-and-drop, client-side validation, previews, replace & remove
 * - Item listings with photos/placeholders, search, category/type/zone/status filters
 * - Smart Match Finder display on Lost item submission & details modal
 * - Interactive Leaflet.js + OpenStreetMap Campus Map with predefined campus zones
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
        adminSearchTimer: null,
        adminAuthenticated: false,
        studentAuthenticated: false,
        studentUser: null,
        selectedFiles: [], // Array of File objects for Report form
        replaceIndex: null,
        leafletMap: null,
        mapMarkers: [],
        activeMapZone: "",
        lostFoundChart: null,
        categoryChart: null,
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
        const validViews = ["home", "browse", "map", "report", "analytics", "inbox", "admin"];
        const target = validViews.includes(viewName) ? viewName : "home";
        state.currentView = target;

        $$(".view-section").forEach((sec) => {
            sec.classList.toggle("hidden", sec.id !== `view-${target}`);
        });

        $$(".nav-link").forEach((link) => {
            const isActive = link.dataset.nav === target;
            link.classList.toggle("bg-indigo-50", isActive);
            link.classList.toggle("text-indigo-900", isActive);
            link.classList.toggle("font-semibold", isActive);
            if (!isActive) {
                link.classList.add("text-slate-600");
            } else {
                link.classList.remove("text-slate-600");
            }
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
        } else if (target === "map") {
            loadCampusMapView();
        } else if (target === "report") {
            prepareReportForm(options.reportType);
        } else if (target === "analytics") {
            loadAnalyticsView();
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
    // Campus Map (Leaflet.js + OpenStreetMap)
    // -----------------------------------------------------------------------
    async function loadCampusMapView() {
        if (typeof L === "undefined") {
            $("#campusMap").innerHTML = `<p class="p-6 text-sm text-slate-600">Map library failed to load (internet connection required for OpenStreetMap).</p>`;
            return;
        }

        if (!state.leafletMap) {
            state.leafletMap = L.map("campusMap").setView([12.9714, 77.5944], 17);
            L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", {
                attribution: "&copy; OpenStreetMap contributors",
                maxZoom: 19,
            }).addTo(state.leafletMap);
        } else {
            setTimeout(() => state.leafletMap.invalidateSize(), 150);
        }

        try {
            const data = await apiRequest("/api/locations");
            const locations = data.locations || [];

            // Clear old markers
            state.mapMarkers.forEach((m) => m.remove());
            state.mapMarkers = [];

            const btnContainer = $("#mapZoneButtons");
            btnContainer.innerHTML = "";

            locations.forEach((loc) => {
                const marker = L.marker([loc.lat, loc.lng]).addTo(state.leafletMap);
                marker.bindPopup(`
                    <div class="text-xs">
                        <strong>${escapeHtml(loc.label)}</strong><br>
                        Lost: ${loc.lost_count} &bull; Found: ${loc.found_count}<br>
                        <span class="text-indigo-700 font-semibold">Filtered below</span>
                    </div>
                `);
                marker.on("click", () => filterMapByZone(loc.zone));
                state.mapMarkers.push(marker);

                const isSelected = state.activeMapZone === loc.zone;
                const btn = document.createElement("button");
                btn.type = "button";
                btn.className = `w-full text-left px-3 py-2 rounded-lg border text-xs transition flex items-center justify-between ${
                    isSelected
                        ? "border-indigo-900 bg-indigo-50 text-indigo-950 font-semibold"
                        : "border-slate-200 bg-slate-50 hover:bg-slate-100 text-slate-800"
                }`;
                btn.innerHTML = `
                    <span>${escapeHtml(loc.zone)}</span>
                    <span class="text-[11px] text-slate-500">L:${loc.lost_count} / F:${loc.found_count}</span>
                `;
                btn.addEventListener("click", () => {
                    state.leafletMap.setView([loc.lat, loc.lng], 18);
                    marker.openPopup();
                    filterMapByZone(loc.zone);
                });
                btnContainer.appendChild(btn);
            });

            await filterMapByZone(state.activeMapZone);
        } catch (err) {
            showToast("Unable to load campus map locations.", "error");
        }
    }

    async function filterMapByZone(zoneName) {
        state.activeMapZone = zoneName || "";
        const heading = $("#mapFilteredHeading");
        heading.textContent = state.activeMapZone
            ? `Items Near ${state.activeMapZone}`
            : "Items Across All Campus Zones";

        // Highlight active zone button
        $$("#mapZoneButtons button").forEach((b) => {
            const matches = state.activeMapZone && b.textContent.includes(state.activeMapZone);
            b.classList.toggle("border-indigo-900", matches);
            b.classList.toggle("bg-indigo-50", matches);
            b.classList.toggle("font-semibold", matches);
        });

        const params = new URLSearchParams();
        if (state.activeMapZone) params.set("zone", state.activeMapZone);

        const grid = $("#mapItemsGrid");
        const empty = $("#mapEmptyState");
        try {
            const data = await apiRequest(`/api/items?${params.toString()}`);
            const items = data.items || [];
            if (!items.length) {
                grid.innerHTML = "";
                empty.classList.remove("hidden");
                empty.innerHTML = `<p class="text-sm">No items reported in <strong>${escapeHtml(state.activeMapZone)}</strong> yet.</p>`;
            } else {
                empty.classList.add("hidden");
                grid.innerHTML = items.map(renderItemCard).join("");
                attachCardListeners(grid);
            }
        } catch (err) {
            showToast(err.message, "error");
        }
    }

    function setupMapControls() {
        $("#mapClearZoneBtn").addEventListener("click", () => {
            if (state.leafletMap) {
                state.leafletMap.setView([12.9714, 77.5944], 17);
            }
            filterMapByZone("");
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
        try {
            const data = await apiRequest("/api/analytics");

            $("#analyticsHonestyBanner").innerHTML = `
                <strong>Data Transparency:</strong> Current metrics reflect <strong>${data.total_reports}</strong> total records in SQLite
                (<strong>${data.sample_records}</strong> demonstration sample records and <strong>${data.user_records}</strong> submitted reports).
                Sample records are not real college recovery statistics.
            `;

            $("#anTotal").textContent = data.total_reports;
            $("#anLostFound").textContent = `${data.lost_items} / ${data.found_items}`;
            $("#anReturned").textContent = data.returned_items;
            $("#anPendingClaims").textContent = data.pending_claims;
            $("#anAvgRecovery").textContent =
                data.avg_recovery_hours !== null
                    ? `${data.avg_recovery_hours} hrs`
                    : "N/A";

            if (typeof Chart === "undefined") return;

            if (state.lostFoundChart) state.lostFoundChart.destroy();
            if (state.categoryChart) state.categoryChart.destroy();

            state.lostFoundChart = new Chart($("#lostFoundChart"), {
                type: "doughnut",
                data: {
                    labels: ["Lost Items", "Found Items"],
                    datasets: [
                        {
                            data: [data.lost_items, data.found_items],
                            backgroundColor: ["#dc2626", "#0d9488"],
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
        } catch (err) {
            showToast("Failed to load analytics data.", "error");
        }
    }

    function setupAnalytics() {
        $("#refreshAnalyticsBtn").addEventListener("click", loadAnalyticsView);
    }

    // -----------------------------------------------------------------------
    // Private Student Inbox, Notifications & Auth
    // -----------------------------------------------------------------------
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
            $("#studentAuthPanel").classList.remove("hidden");
            $("#studentInboxWorkspace").classList.add("hidden");
            $("#studentUserBar").classList.add("hidden");
            return;
        }

        $("#studentAuthPanel").classList.add("hidden");
        $("#studentInboxWorkspace").classList.remove("hidden");
        $("#studentUserBar").classList.remove("hidden");
        $("#studentUserLabel").textContent = `Signed in as ${info.display_name}`;

        try {
            const data = await apiRequest("/api/inbox");
            renderStudentNotifications(data.notifications || []);
            renderStudentThreads(data.threads || []);
            renderStudentClaims(data.my_claims || []);
        } catch (err) {
            showToast(err.message, "error");
        }
    }

    function renderStudentNotifications(notifs) {
        const list = $("#studentNotificationsList");
        if (!notifs.length) {
            list.innerHTML = `<p class="text-xs text-slate-500">No notifications yet.</p>`;
            return;
        }
        list.innerHTML = notifs
            .map(
                (n) => `
                <div class="p-3 rounded-lg border ${n.is_read ? "bg-slate-50 border-slate-200" : "bg-teal-50/70 border-teal-200"}">
                    <div class="flex items-center justify-between gap-2">
                        <strong class="text-xs text-indigo-950">${escapeHtml(n.title)}</strong>
                        ${!n.is_read ? '<span class="text-[10px] font-bold px-1.5 py-0.5 rounded bg-teal-600 text-white">New</span>' : ""}
                    </div>
                    <p class="text-xs text-slate-700 mt-1">${escapeHtml(n.message)}</p>
                </div>
            `
            )
            .join("");
    }

    function renderStudentThreads(threads) {
        const list = $("#studentThreadsList");
        if (!threads.length) {
            list.innerHTML = `<p class="text-xs text-slate-500">No private conversations yet. When someone finds your lost item or a claim is approved, messages appear here.</p>`;
            return;
        }
        list.innerHTML = threads
            .map((t) => {
                const msgsHtml = t.messages
                    .map(
                        (m) => `
                        <div class="p-2.5 rounded-lg text-xs ${
                            m.is_mine
                                ? "bg-indigo-900 text-white ml-6"
                                : "bg-slate-100 text-slate-800 mr-6"
                        }">
                            <div class="font-semibold opacity-80 mb-0.5">${escapeHtml(m.sender_name)}</div>
                            <div>${escapeHtml(m.body)}</div>
                        </div>
                    `
                    )
                    .join("");

                return `
                    <article class="border border-slate-200 rounded-xl p-4 bg-slate-50">
                        <div class="flex items-center justify-between gap-2 flex-wrap mb-3">
                            <div class="text-xs">
                                <span class="font-mono bg-white px-1.5 py-0.5 rounded border border-slate-200">${escapeHtml(t.item_reference)}</span>
                                <strong class="text-indigo-950 ml-1">${escapeHtml(t.item_title)}</strong>
                                <span class="text-slate-500 ml-1">&bull; with ${escapeHtml(t.other_user_name)}</span>
                            </div>
                            <span class="inline-block text-[11px] font-semibold px-2 py-0.5 rounded-full ${getStatusBadgeClasses(t.item_status)}">${escapeHtml(t.item_status)}</span>
                        </div>
                        <div class="space-y-2 mb-3 max-h-56 overflow-y-auto">${msgsHtml}</div>
                        <form class="thread-reply-form flex gap-2" data-item-id="${t.item_id}" data-recipient-id="${t.other_user_id}">
                            <input type="text" required maxlength="800" placeholder="Write a private reply to coordinate collection..."
                                class="flex-1 px-3 py-1.5 border border-slate-300 rounded-lg text-xs bg-white focus:outline-none focus:border-indigo-900">
                            <button type="submit" class="px-3.5 py-1.5 rounded-lg bg-teal-600 hover:bg-teal-700 text-white text-xs font-semibold">
                                Send
                            </button>
                        </form>
                    </article>
                `;
            })
            .join("");

        list.querySelectorAll(".thread-reply-form").forEach((form) => {
            form.addEventListener("submit", async (e) => {
                e.preventDefault();
                const input = form.querySelector("input");
                const body = input.value.trim();
                if (body.length < 2) return;

                try {
                    await apiRequest("/api/messages/reply", {
                        method: "POST",
                        body: JSON.stringify({
                            item_id: Number(form.dataset.itemId),
                            recipient_user_id: Number(form.dataset.recipientId),
                            body,
                        }),
                    });
                    input.value = "";
                    showToast("Reply sent!", "success");
                    await loadInboxView();
                } catch (err) {
                    showToast(err.message, "error");
                }
            });
        });
    }

    function renderStudentClaims(claims) {
        const list = $("#studentClaimsList");
        if (!claims.length) {
            list.innerHTML = `<p class="text-xs text-slate-500">You have not submitted any ownership claims while signed in.</p>`;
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
                    <div class="flex flex-wrap items-center justify-between gap-2 p-3 rounded-lg border border-slate-200 bg-slate-50 text-xs">
                        <div>
                            <strong class="font-mono text-indigo-950">${escapeHtml(c.claim_reference)}</strong>
                            &bull; ${escapeHtml(c.item_reference)} (${escapeHtml(c.item_title)})
                            ${
                                c.claim_status === "Verified"
                                    ? `<div class="text-emerald-800 font-medium mt-1">Approved! Please collect at the College Lost-and-Found Desk / Social Welfare Dean's Office (subject to college approval).</div>`
                                    : ""
                            }
                        </div>
                        <span class="inline-block font-semibold px-2.5 py-0.5 rounded-full ${badgeCls}">${escapeHtml(c.claim_status)}</span>
                    </div>
                `;
            })
            .join("");
    }

    function setupInbox() {
        async function doStudentLogin(username, password) {
            const errBox = $("#studentLoginError");
            errBox.classList.add("hidden");
            try {
                await apiRequest("/api/auth/login", {
                    method: "POST",
                    body: JSON.stringify({ username, password }),
                });
                showToast("Signed in to Student Inbox.", "success");
                await loadInboxView();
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
                showToast("Account created & signed in!", "success");
                await loadInboxView();
            } catch (err) {
                errBox.textContent = err.message;
                errBox.classList.remove("hidden");
            }
        });

        $("#studentLogoutBtn").addEventListener("click", async () => {
            await apiRequest("/api/auth/logout", { method: "POST" });
            showToast("Signed out of Student Inbox.");
            await loadInboxView();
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
            const [itemsData, claimsData, stats, notifsData] = await Promise.all([
                apiRequest(`/api/admin/items?${params.toString()}`),
                apiRequest("/api/admin/claims"),
                apiRequest("/api/stats"),
                apiRequest("/api/admin/notifications"),
            ]);

            renderAdminSummary(stats, claimsData.claims || []);
            renderAdminNotifications(notifsData.notifications || []);
            renderAdminItemsTable(itemsData.items || []);
            renderAdminClaims(claimsData.claims || []);
        } catch (err) {
            if (err.status === 401) {
                state.adminAuthenticated = false;
                updateAdminUI({ authenticated: false });
            } else {
                showToast(err.message, "error");
            }
        }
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
    }

    // -----------------------------------------------------------------------
    // App Initialization
    // -----------------------------------------------------------------------
    function init() {
        setupNavigation();
        setupBrowseFilters();
        setupMapControls();
        setupPhotoUpload();
        setupReportForm();
        setupModalAndClaims();
        setupAnalytics();
        setupInbox();
        setupAdmin();

        checkStudentSession();
        const initialHash = window.location.hash.replace("#", "");
        navigateTo(initialHash || "home");
    }

    document.addEventListener("DOMContentLoaded", init);
})();

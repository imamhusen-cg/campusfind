/**
 * app.js - Frontend logic for CampusFind (College Lost-and-Found Portal).
 *
 * Uses vanilla JavaScript and Fetch API to communicate with the Flask + SQLite backend.
 * Dynamic HTML snippets use Tailwind CSS utility classes to match index.html.
 */

(function () {
    "use strict";

    // -----------------------------------------------------------------------
    // State & DOM Helpers
    // -----------------------------------------------------------------------
    const state = {
        currentView: "home",
        activeModalItemId: null,
        searchTimer: null,
        adminAuthenticated: false,
    };

    const $ = (selector) => document.querySelector(selector);
    const $$ = (selector) => document.querySelectorAll(selector);

    /** Escape HTML special characters to prevent XSS when rendering user data. */
    function escapeHtml(value) {
        if (value === null || value === undefined) return "";
        return String(value)
            .replace(/&/g, "&amp;")
            .replace(/</g, "&lt;")
            .replace(/>/g, "&gt;")
            .replace(/"/g, "&quot;")
            .replace(/'/g, "&#39;");
    }

    /** Map item status text to Tailwind CSS badge classes. */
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

    /** Display a temporary toast notification in the bottom-right corner. */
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

        setTimeout(() => {
            toast.remove();
        }, 3800);
    }

    /** Wrapper around fetch() that parses JSON and throws readable errors. */
    async function apiRequest(url, options = {}) {
        const config = {
            headers: { "Content-Type": "application/json" },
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
        const validViews = ["home", "browse", "report", "admin"];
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

        // Close mobile menu after click
        $("#mainNav").classList.add("hidden");
        $("#mainNav").classList.remove("flex");
        $("#mobileMenuBtn").setAttribute("aria-expanded", "false");

        if (window.location.hash !== `#${target}`) {
            history.replaceState(null, "", `#${target}`);
        }

        // Load view-specific data
        if (target === "home") {
            loadHomeData();
        } else if (target === "browse") {
            loadBrowseItems();
        } else if (target === "report") {
            prepareReportForm(options.reportType);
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
            btn.addEventListener("click", () => {
                navigateTo(btn.dataset.navBtn);
            });
        });

        $("#heroReportLostBtn").addEventListener("click", () => {
            navigateTo("report", { reportType: "lost" });
        });

        $("#heroReportFoundBtn").addEventListener("click", () => {
            navigateTo("report", { reportType: "found" });
        });

        // Mobile hamburger toggle
        $("#mobileMenuBtn").addEventListener("click", () => {
            const nav = $("#mainNav");
            const willOpen = nav.classList.contains("hidden");
            nav.classList.toggle("hidden", !willOpen);
            nav.classList.toggle("flex", willOpen);
            $("#mobileMenuBtn").setAttribute("aria-expanded", String(willOpen));
        });
    }

    // -----------------------------------------------------------------------
    // Item Card Renderer (shared between Home & Browse)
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

        const actionLabel =
            item.report_type === "found" && !["Returned", "Closed"].includes(item.status)
                ? "View Details / Claim"
                : "View Details";

        return `
            <article class="bg-white border border-slate-200 hover:border-slate-300 rounded-xl p-5 shadow-sm hover:shadow-md transition flex flex-col gap-2.5">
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
                    <div><strong>Date:</strong> ${escapeHtml(item.item_date)}</div>
                    <div><strong>Location:</strong> ${escapeHtml(item.location)}</div>
                </div>
                <p class="text-sm text-slate-700 line-clamp-3">${escapeHtml(item.description)}</p>
                <div class="mt-auto pt-3 border-t border-slate-100 flex items-center justify-between">
                    <button type="button" class="view-item-btn px-3.5 py-1.5 rounded-lg border border-slate-300 bg-white hover:bg-slate-50 hover:border-indigo-900 text-indigo-900 text-xs font-semibold transition" data-item-id="${item.id}">
                        ${actionLabel}
                    </button>
                </div>
            </article>
        `;
    }

    function attachCardListeners(container) {
        container.querySelectorAll(".view-item-btn").forEach((btn) => {
            btn.addEventListener("click", () => {
                openItemModal(Number(btn.dataset.itemId));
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
        const status = $("#filterStatus").value;
        const sort = $("#sortOrder").value;

        if (q) params.set("q", q);
        if (type) params.set("type", type);
        if (category) params.set("category", category);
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

        ["#filterType", "#filterCategory", "#filterStatus", "#sortOrder"].forEach((sel) => {
            $(sel).addEventListener("change", loadBrowseItems);
        });

        $("#clearFiltersBtn").addEventListener("click", () => {
            $("#searchInput").value = "";
            $("#filterType").value = "";
            $("#filterCategory").value = "";
            $("#filterStatus").value = "";
            $("#sortOrder").value = "newest";
            loadBrowseItems();
        });
    }

    // -----------------------------------------------------------------------
    // Report an Item Page
    // -----------------------------------------------------------------------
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
        $$("#reportForm .field-error").forEach((el) => {
            el.textContent = "";
        });
    }

    function setupReportForm() {
        const form = $("#reportForm");
        const submitBtn = $("#reportSubmitBtn");

        $("#submitAnotherBtn").addEventListener("click", () => {
            $("#reportSuccessCard").classList.add("hidden");
            form.classList.remove("hidden");
            form.reset();
            prepareReportForm();
            clearReportErrors();
        });

        form.addEventListener("reset", () => {
            clearReportErrors();
            setTimeout(() => prepareReportForm(), 0);
        });

        form.addEventListener("submit", async (e) => {
            e.preventDefault();
            clearReportErrors();

            const reportType = form.querySelector('input[name="report_type"]:checked')?.value || "";
            const payload = {
                report_type: reportType,
                title: $("#reportTitle").value.trim(),
                category: $("#reportCategory").value,
                item_date: $("#reportDate").value,
                location: $("#reportLocation").value.trim(),
                description: $("#reportDescription").value.trim(),
                private_notes: $("#reportPrivateNotes").value.trim(),
                contact_info: $("#reportContact").value.trim(),
            };

            const clientErrors = {};
            if (!["lost", "found"].includes(payload.report_type)) {
                clientErrors.report_type = "Please choose Lost or Found.";
            }
            if (payload.title.length < 3) {
                clientErrors.title = "Please enter an item name (at least 3 characters).";
            }
            if (!payload.category) {
                clientErrors.category = "Please select a category.";
            }
            if (!payload.item_date) {
                clientErrors.item_date = "Please choose the date.";
            }
            if (payload.location.length < 3) {
                clientErrors.location = "Please enter an approximate campus location.";
            }
            if (payload.description.length < 10) {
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

            submitBtn.disabled = true;
            submitBtn.textContent = "Submitting...";

            try {
                const res = await apiRequest("/api/items", {
                    method: "POST",
                    body: JSON.stringify(payload),
                });

                $("#generatedRefCode").textContent = res.item.reference_code;
                form.classList.add("hidden");
                $("#reportSuccessCard").classList.remove("hidden");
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
    // Item Details & Claim Modal
    // -----------------------------------------------------------------------
    async function openItemModal(itemId) {
        state.activeModalItemId = itemId;
        const modal = $("#itemModal");
        modal.classList.remove("hidden");

        $("#claimForm").reset();
        $("#claimForm").classList.remove("hidden");
        $("#claimSuccessBox").classList.add("hidden");
        $("#claimErrorBox").classList.add("hidden");
        $("#modalClaimSection").classList.add("hidden");
        $("#modalNonClaimNote").classList.add("hidden");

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
            $("#modalLocation").textContent = item.location;
            $("#modalStatus").textContent = item.status;
            $("#modalDescription").textContent = item.description;

            const canClaim =
                item.report_type === "found" && !["Returned", "Closed"].includes(item.status);

            if (canClaim) {
                $("#modalClaimSection").classList.remove("hidden");
            } else if (item.report_type === "lost") {
                $("#modalNonClaimNote").classList.remove("hidden");
                $("#modalNonClaimNote").innerHTML = `
                    <strong>Did you find this item?</strong> Please submit a <em>Found Item</em> report or bring it
                    to the Social Welfare Dean's office and mention reference <strong>${escapeHtml(item.reference_code)}</strong>.
                `;
            } else {
                $("#modalNonClaimNote").classList.remove("hidden");
                $("#modalNonClaimNote").innerHTML = `
                    This item is currently marked as <strong>${escapeHtml(item.status)}</strong> and is no longer accepting new claims.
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
            const contact = $("#claimContact").value.trim();

            if (explanation.length < 12) {
                errorBox.textContent = "Please provide at least 12 characters explaining how you can identify this item.";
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
                submitBtn.textContent = "Submit Ownership Claim";
            }
        });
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
        const params = new URLSearchParams();
        if (typeFilter) params.set("type", typeFilter);
        if (statusFilter) params.set("status", statusFilter);

        try {
            const [itemsData, claimsData, stats] = await Promise.all([
                apiRequest(`/api/admin/items?${params.toString()}`),
                apiRequest("/api/admin/claims"),
                apiRequest("/api/stats"),
            ]);

            renderAdminSummary(stats, claimsData.claims || []);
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
            tbody.innerHTML = `<tr><td colspan="7" class="py-4 text-slate-500">No items match the selected admin filters.</td></tr>`;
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
                        <td class="py-3 px-2.5 font-mono text-xs text-slate-600">${escapeHtml(item.reference_code)}</td>
                        <td class="py-3 px-2.5">
                            <span class="font-semibold text-indigo-950">${escapeHtml(item.title)}</span>
                            ${item.is_sample ? '<span class="ml-1 inline-block text-[11px] font-semibold px-2 py-0.5 rounded-full bg-slate-200 text-slate-700">Sample</span>' : ""}
                        </td>
                        <td class="py-3 px-2.5"><span class="inline-block text-xs font-semibold px-2 py-0.5 rounded-full ${typeBadge}">${item.report_type === "found" ? "Found" : "Lost"}</span></td>
                        <td class="py-3 px-2.5 text-slate-600">${escapeHtml(item.category)}</td>
                        <td class="py-3 px-2.5 text-slate-600">${escapeHtml(item.item_date)}</td>
                        <td class="py-3 px-2.5"><span class="inline-block text-xs font-semibold px-2 py-0.5 rounded-full ${getStatusBadgeClasses(item.status)}">${escapeHtml(item.status)}</span></td>
                        <td class="py-3 px-2.5">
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
            btn.addEventListener("click", () => {
                updateItemStatus(Number(btn.dataset.id), btn.dataset.status);
            });
        });

        tbody.querySelectorAll(".admin-status-select").forEach((sel) => {
            sel.addEventListener("change", () => {
                updateItemStatus(Number(sel.dataset.id), sel.value);
            });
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
                            <div class="bg-white border border-slate-200 rounded-lg p-3 text-sm">
                                <strong class="block text-xs uppercase text-slate-500 mb-1">Claimant's Private Explanation</strong>
                                <div class="text-slate-800">${escapeHtml(claim.ownership_explanation)}</div>
                                ${
                                    claim.claimant_contact
                                        ? `<div class="text-xs text-slate-500 mt-2">Contact: ${escapeHtml(claim.claimant_contact)}</div>`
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

        $("#adminFilterType").addEventListener("change", loadAdminDashboardData);
        $("#adminFilterStatus").addEventListener("change", loadAdminDashboardData);
        $("#adminRefreshBtn").addEventListener("click", loadAdminDashboardData);
    }

    // -----------------------------------------------------------------------
    // App Initialization
    // -----------------------------------------------------------------------
    function init() {
        setupNavigation();
        setupBrowseFilters();
        setupReportForm();
        setupModalAndClaims();
        setupAdmin();

        const initialHash = window.location.hash.replace("#", "");
        navigateTo(initialHash || "home");
    }

    document.addEventListener("DOMContentLoaded", init);
})();

window.EventSync = (function () {
    function getCsrfToken() {
        const meta = document.querySelector('meta[name="csrf-token"]');
        return meta ? meta.getAttribute("content") : "";
    }

    function showToast(message, type = "info") {
        const container = document.getElementById("es-toast-container");
        if (!container) return;

        const colorMap = {
            success: "text-bg-success",
            danger: "text-bg-danger",
            warning: "text-bg-warning",
            info: "text-bg-primary",
        };
        const cls = colorMap[type] || "text-bg-primary";

        const toastEl = document.createElement("div");
        toastEl.className = `toast align-items-center ${cls} border-0 shadow`;
        toastEl.setAttribute("role", "alert");
        toastEl.innerHTML = `
            <div class="d-flex">
                <div class="toast-body fw-medium"></div>
                <button type="button" class="btn-close btn-close-white me-2 m-auto" data-bs-dismiss="toast" aria-label="Close"></button>
            </div>
        `;
        toastEl.querySelector(".toast-body").textContent = message;
        container.appendChild(toastEl);

        if (window.bootstrap && window.bootstrap.Toast) {
            const instance = new window.bootstrap.Toast(toastEl, { delay: 4500 });
            instance.show();
            toastEl.addEventListener("hidden.bs.toast", () => toastEl.remove());
        }
    }

    async function postJson(url, payload) {
        const response = await fetch(url, {
            method: "POST",
            headers: {
                "Content-Type": "application/json",
                "X-CSRFToken": getCsrfToken(),
                "X-Requested-With": "XMLHttpRequest",
            },
            body: JSON.stringify(payload),
        });
        const data = await response.json();
        return { ok: response.ok, status: response.status, data };
    }

    function escapeHtml(text) {
        if (text === null || text === undefined) return "";
        const div = document.createElement("div");
        div.textContent = String(text);
        return div.innerHTML;
    }

    return { getCsrfToken, showToast, postJson, escapeHtml };
})();

document.addEventListener("DOMContentLoaded", function () {
    // Auto-show server flash messages as subtle toasts if present, plus keep inline alerts dismissible
    document.querySelectorAll("form[data-loading]").forEach((form) => {
        form.addEventListener("submit", function () {
            const btn = form.querySelector('button[type="submit"]');
            if (btn && !btn.disabled) {
                btn.dataset.originalHtml = btn.innerHTML;
                btn.disabled = true;
                btn.innerHTML = '<span class="spinner-border spinner-border-sm me-2" role="status"></span>Processing...';
            }
        });
    });
});

(function () {
    "use strict";

    // Follow the OS theme live when the user preference is "system".
    function applySystemTheme() {
        if (document.documentElement.getAttribute("data-theme-preference") !== "system") {
            return;
        }
        var dark = window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)").matches;
        document.documentElement.setAttribute("data-bs-theme", dark ? "dark" : "light");
    }

    if (window.matchMedia) {
        window.matchMedia("(prefers-color-scheme: dark)").addEventListener("change", applySystemTheme);
    }

    // Confirmation dialogs are kept out of inline event handlers, so their
    // messages can be translated and safely HTML-escaped.
    document.addEventListener("submit", function (event) {
        var form = event.target;
        if (form && form.matches && form.matches("form[data-confirm]")) {
            if (!window.confirm(form.getAttribute("data-confirm"))) {
                event.preventDefault();
            }
        }
    });

    // Desktop-only emergency gateway change on the reservations page.
    var bulkRoot = document.querySelector("[data-bulk-gateway]");
    if (bulkRoot) {
        var bulkOpenButton = document.querySelector("[data-bulk-gateway-open]");
        var bulkCancelButton = bulkRoot.querySelector("[data-bulk-gateway-cancel]");
        var bulkForm = bulkRoot.querySelector("[data-bulk-gateway-form]");
        var bulkGatewayInput = bulkRoot.querySelector("#bulk_gateway");
        var bulkApplyButton = bulkRoot.querySelector("[data-bulk-gateway-apply]");
        var bulkCount = bulkRoot.querySelector("[data-bulk-gateway-count]");
        var bulkBoxes = Array.prototype.slice.call(
            document.querySelectorAll("[data-bulk-gateway-index]")
        );
        var bulkSelectAll = document.querySelector("[data-bulk-gateway-select-all]");
        var bulkTemplate = bulkCount ? (bulkCount.getAttribute("data-template") || "") : "";

        var checkedBulkBoxes = function () {
            return bulkBoxes.filter(function (box) {
                return box.checked;
            });
        };
        var updateBulkCount = function () {
            var count = checkedBulkBoxes().length;
            if (bulkCount) {
                bulkCount.textContent = bulkTemplate.replace("__count__", String(count));
            }
            if (bulkApplyButton) {
                bulkApplyButton.disabled = count === 0;
            }
            if (bulkSelectAll) {
                bulkSelectAll.checked = bulkBoxes.length > 0 && count === bulkBoxes.length;
                bulkSelectAll.indeterminate = count > 0 && count < bulkBoxes.length;
            }
        };
        var setBulkMode = function (active) {
            document.body.classList.toggle("bulk-gateway-active", active);
            bulkRoot.setAttribute("data-bulk-open", active ? "true" : "false");
            if (bulkOpenButton) {
                bulkOpenButton.setAttribute("aria-expanded", active ? "true" : "false");
            }
            if (!active) {
                bulkBoxes.forEach(function (box) {
                    box.checked = false;
                });
            } else if (bulkGatewayInput) {
                bulkGatewayInput.focus();
            }
            updateBulkCount();
        };

        if (bulkOpenButton) {
            bulkOpenButton.addEventListener("click", function () {
                setBulkMode(true);
            });
        }
        if (bulkCancelButton) {
            bulkCancelButton.addEventListener("click", function () {
                setBulkMode(false);
            });
        }
        if (bulkSelectAll) {
            bulkSelectAll.addEventListener("change", function () {
                bulkBoxes.forEach(function (box) {
                    box.checked = bulkSelectAll.checked;
                });
                updateBulkCount();
            });
        }
        bulkBoxes.forEach(function (box) {
            box.addEventListener("change", updateBulkCount);
        });
        if (bulkForm) {
            bulkForm.addEventListener("submit", function (event) {
                if (checkedBulkBoxes().length === 0) {
                    event.preventDefault();
                    if (bulkGatewayInput) {
                        bulkGatewayInput.focus();
                    }
                }
            });
        }
        setBulkMode(bulkRoot.getAttribute("data-bulk-open") === "true");
    }
})();

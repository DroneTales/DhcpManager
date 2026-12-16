(function () {
    "use strict";

    var key = "dhcpm-theme";

    function systemTheme() {
        if (window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)").matches) {
            return "dark";
        }
        return "light";
    }

    function resolvedTheme() {
        var stored = null;
        try {
            stored = window.localStorage.getItem(key);
        } catch (e) {
            stored = null;
        }
        if (stored === "light" || stored === "dark") {
            return stored;
        }
        return systemTheme();
    }

    function applyTheme() {
        document.documentElement.setAttribute("data-bs-theme", resolvedTheme());
        var icon = document.getElementById("theme-icon");
        if (icon) {
            icon.className = document.documentElement.getAttribute("data-bs-theme") === "dark"
                ? "fa-solid fa-sun"
                : "fa-solid fa-moon";
        }
    }

    window.dhcpmToggleTheme = function () {
        var next = resolvedTheme() === "dark" ? "light" : "dark";
        try {
            window.localStorage.setItem(key, next);
        } catch (e) {
            // Theme simply will not persist if localStorage is unavailable.
        }
        applyTheme();
    };

    applyTheme();
    if (window.matchMedia) {
        window.matchMedia("(prefers-color-scheme: dark)").addEventListener("change", applyTheme);
    }
})();


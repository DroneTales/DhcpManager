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
})();

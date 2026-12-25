// Maira Bijouterie — global JS helpers.
// Toast notifications, image skeleton loading, and QuickMarket 1-tap cart add.

document.addEventListener("DOMContentLoaded", function () {
    initToasts();
    initSkeletons();
    initQuickAdd();
    initOnceForms();
    initWhatsAppFab();
    initDealsCarousel();
    initSeeMore();
    initThemeSwitcher();
});

function initThemeSwitcher() {
    var switcher = document.getElementById("qm-theme-switcher");
    if (!switcher) return;

    function applyTheme(themeName) {
        document.documentElement.setAttribute("data-theme", themeName);
        try {
            localStorage.setItem("maira_demo_theme", themeName);
        } catch (e) {}
        switcher.querySelectorAll("[data-set-theme]").forEach(function (btn) {
            btn.classList.toggle("active", btn.getAttribute("data-set-theme") === themeName);
        });
    }

    var current = document.documentElement.getAttribute("data-theme") || "emerald-gold";
    applyTheme(current);

    switcher.addEventListener("click", function (event) {
        var btn = event.target.closest("[data-set-theme]");
        if (!btn) return;
        applyTheme(btn.getAttribute("data-set-theme"));
    });
}

function initDealsCarousel() {
    var track = document.getElementById("qm-deals-track");
    if (!track) return;

    var prev = document.querySelector("[data-qm-deals-prev]");
    var next = document.querySelector("[data-qm-deals-next]");
    var reduceMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;

    function step() {
        var card = track.querySelector(".qm-deal-card");
        if (!card) return 300;
        var styles = window.getComputedStyle(track);
        var gap = parseFloat(styles.columnGap || styles.gap) || 0;
        return card.getBoundingClientRect().width + gap;
    }

    function update() {
        var maxScroll = track.scrollWidth - track.clientWidth;
        if (prev) prev.disabled = track.scrollLeft <= 2;
        if (next) next.disabled = track.scrollLeft >= maxScroll - 2;
    }

    function scrollByStep(direction) {
        track.scrollBy({
            left: step() * direction,
            behavior: reduceMotion ? "auto" : "smooth",
        });
    }

    if (prev) prev.addEventListener("click", function () { scrollByStep(-1); });
    if (next) next.addEventListener("click", function () { scrollByStep(1); });

    track.addEventListener("scroll", update, { passive: true });
    window.addEventListener("resize", update);
    update();
}

function initSeeMore() {
    var grid = document.querySelector("[data-qm-product-grid]");
    var wrap = document.querySelector("[data-qm-see-more-wrap]");
    var btn = document.querySelector("[data-qm-see-more]");
    if (!grid || !wrap || !btn) return;

    var cards = grid.querySelectorAll(".qm-product-card");
    if (cards.length <= 8) return;

    grid.classList.add("is-collapsed");
    wrap.classList.remove("d-none");

    btn.addEventListener("click", function () {
        grid.classList.remove("is-collapsed");
        btn.setAttribute("aria-expanded", "true");
        wrap.classList.add("d-none");
    });
}

function initWhatsAppFab() {
    var fab = document.getElementById("qm-wa-fab");
    if (!fab) return;
    fab.addEventListener("click", function () {
        fab.classList.add("is-clicked");
        window.setTimeout(function () {
            fab.classList.remove("is-clicked");
        }, 2400);
    });
}

function initToasts() {
    document.querySelectorAll(".message-toast").forEach(function (toastEl) {
        const toast = new bootstrap.Toast(toastEl, { delay: 3500 });
        toast.show();
    });
}

function initSkeletons() {
    var selectors = [
        ".product-card-img-wrap img",
        ".qm-product-img-wrap img",
        ".package-card-img-wrap img",
    ];
    document.querySelectorAll(selectors.join(",")).forEach(function (img) {
        var wrap = img.closest("a") || img.parentElement;
        if (img.complete && img.naturalWidth > 0) {
            return;
        }
        wrap.classList.add("skeleton");
        img.addEventListener("load", function () {
            wrap.classList.remove("skeleton");
        });
        img.addEventListener("error", function () {
            wrap.classList.remove("skeleton");
        });
    });
}

function updateCartIndicators(count) {
    ["qm-nav-cart-badge", "qm-bottom-cart-badge", "qm-dh-cart-badge"].forEach(function (id) {
        var badge = document.getElementById(id);
        if (!badge) return;
        badge.textContent = count;
        if (count > 0) {
            badge.classList.remove("d-none");
        } else {
            badge.classList.add("d-none");
        }
    });

    var stickyBar = document.getElementById("qm-sticky-cart");
    var stickyCount = document.getElementById("qm-sticky-cart-count");
    if (stickyBar && stickyCount) {
        stickyCount.textContent = count;
        if (count > 0) {
            stickyBar.classList.remove("d-none");
        } else {
            stickyBar.classList.add("d-none");
        }
    }
}

// Prevent double-click/Enter double submits on checkout-style forms.
// Server-side idempotency (Quick Order tokens) is the real guarantee; this
// only gives instant feedback and avoids the duplicate request.
function initOnceForms() {
    document.addEventListener("submit", function (event) {
        var form = event.target.closest("form[data-qm-once]");
        if (!form) return;
        if (form.dataset.qmSubmitting === "1") {
            event.preventDefault();
            return;
        }
        form.dataset.qmSubmitting = "1";
        window.setTimeout(function () {
            form.querySelectorAll("button[type='submit'], input[type='submit']").forEach(function (btn) {
                btn.disabled = true;
            });
        }, 0);
    });

    // Restoring from bfcache (Back button) should re-enable the form.
    window.addEventListener("pageshow", function () {
        document.querySelectorAll("form[data-qm-once]").forEach(function (form) {
            delete form.dataset.qmSubmitting;
            form.querySelectorAll("button[type='submit'], input[type='submit']").forEach(function (btn) {
                btn.disabled = false;
            });
        });
    });
}

function initQuickAdd() {
    document.addEventListener("submit", function (event) {
        var form = event.target.closest("form[data-qm-quick-add]");
        if (!form) return;

        event.preventDefault();
        var btn = form.querySelector("button[type='submit']");
        var originalText = btn ? btn.textContent : "+ Add";
        if (btn) {
            btn.disabled = true;
            btn.textContent = "...";
        }

        fetch(form.action + "?ajax=1", {
            method: "POST",
            body: new FormData(form),
            headers: { "X-Requested-With": "XMLHttpRequest" },
            credentials: "same-origin",
        })
            .then(function (res) {
                return res.json().then(function (data) {
                    return { ok: res.ok, data: data };
                });
            })
            .then(function (result) {
                if (result.ok && result.data.ok) {
                    updateCartIndicators(result.data.cart_count);
                    if (btn) {
                        btn.textContent = "Added ✓";
                        setTimeout(function () {
                            btn.textContent = originalText;
                            btn.disabled = false;
                        }, 900);
                    }
                } else if (result.data && result.data.redirect_url) {
                    window.location.href = result.data.redirect_url;
                } else if (btn) {
                    btn.textContent = originalText;
                    btn.disabled = false;
                }
            })
            .catch(function () {
                if (btn) {
                    btn.textContent = originalText;
                    btn.disabled = false;
                }
                form.submit();
            });
    });
}

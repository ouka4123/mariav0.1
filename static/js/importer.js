/* Importer dashboard: photo editor, repeatable rows and variation previews. */
(function () {
    "use strict";

    function mediaMap() {
        var node = document.getElementById("qi-media-map");
        if (!node) {
            return {};
        }
        try {
            return JSON.parse(node.textContent || "{}");
        } catch (error) {
            return {};
        }
    }

    /* ---------------------------------------------------------------- editor */
    function initEditor() {
        var modal = document.getElementById("qi-image-editor");
        if (!modal) {
            return;
        }
        var stage = modal.querySelector("#qi-crop-stage");
        var canvas = modal.querySelector("#qi-crop-canvas");
        var box = modal.querySelector("#qi-crop-box");
        var label = modal.querySelector("#qi-editor-label");
        var form = modal.querySelector("#qi-edit-form");
        var ctx = canvas.getContext("2d");

        var state = {
            image: null,
            rotation: 0,
            crop: { x: 0, y: 0, w: 1000, h: 1000 },
        };
        var drag = null;

        function field(name) {
            return form.querySelector('[name="' + name + '"]');
        }

        function clamp(value, low, high) {
            return Math.max(low, Math.min(high, value));
        }

        function draw() {
            if (!state.image) {
                return;
            }
            var image = state.image;
            var rotated = state.rotation % 180 !== 0;
            var width = rotated ? image.naturalHeight : image.naturalWidth;
            var height = rotated ? image.naturalWidth : image.naturalHeight;
            canvas.width = width;
            canvas.height = height;
            ctx.clearRect(0, 0, width, height);
            ctx.save();
            ctx.translate(width / 2, height / 2);
            ctx.rotate((state.rotation * Math.PI) / 180);
            ctx.drawImage(
                image,
                -image.naturalWidth / 2,
                -image.naturalHeight / 2
            );
            ctx.restore();
            syncCrop();
        }

        function syncCrop() {
            var crop = state.crop;
            box.style.left = crop.x / 10 + "%";
            box.style.top = crop.y / 10 + "%";
            box.style.width = crop.w / 10 + "%";
            box.style.height = crop.h / 10 + "%";
            field("x").value = Math.round(crop.x);
            field("y").value = Math.round(crop.y);
            field("width").value = Math.round(crop.w);
            field("height").value = Math.round(crop.h);
        }

        function point(event) {
            var rect = canvas.getBoundingClientRect();
            return {
                x: clamp(((event.clientX - rect.left) / rect.width) * 1000, 0, 1000),
                y: clamp(((event.clientY - rect.top) / rect.height) * 1000, 0, 1000),
            };
        }

        function insideCrop(p) {
            var c = state.crop;
            return p.x >= c.x && p.x <= c.x + c.w && p.y >= c.y && p.y <= c.y + c.h;
        }

        function startDrag(event) {
            if (!state.image) {
                return;
            }
            event.preventDefault();
            var p = point(event);
            var mode = "new";
            if (event.target.classList.contains("qi-crop-handle")) {
                mode = "resize";
            } else if (insideCrop(p)) {
                mode = "move";
            }
            drag = {
                mode: mode,
                origin: p,
                start: Object.assign({}, state.crop),
            };
            if (mode === "new") {
                state.crop = { x: p.x, y: p.y, w: 1, h: 1 };
                syncCrop();
            }
            window.addEventListener("pointermove", moveDrag);
            window.addEventListener("pointerup", endDrag);
        }

        function moveDrag(event) {
            if (!drag) {
                return;
            }
            var p = point(event);
            var c = drag.start;
            if (drag.mode === "move") {
                state.crop.x = clamp(
                    c.x + (p.x - drag.origin.x),
                    0,
                    1000 - c.w
                );
                state.crop.y = clamp(
                    c.y + (p.y - drag.origin.y),
                    0,
                    1000 - c.h
                );
            } else if (drag.mode === "resize") {
                state.crop.w = clamp(p.x - c.x, 40, 1000 - c.x);
                state.crop.h = clamp(p.y - c.y, 40, 1000 - c.y);
            } else {
                state.crop.x = Math.min(drag.origin.x, p.x);
                state.crop.y = Math.min(drag.origin.y, p.y);
                state.crop.w = Math.max(1, Math.abs(p.x - drag.origin.x));
                state.crop.h = Math.max(1, Math.abs(p.y - drag.origin.y));
            }
            syncCrop();
        }

        function endDrag() {
            drag = null;
            window.removeEventListener("pointermove", moveDrag);
            window.removeEventListener("pointerup", endDrag);
        }

        function open(button) {
            var source = button.getAttribute("data-edit-src");
            var image = new Image();
            image.onload = function () {
                state.image = image;
                state.rotation = 0;
                state.crop = { x: 0, y: 0, w: 1000, h: 1000 };
                field("asset_id").value = button.getAttribute("data-edit-asset");
                field("make_main").checked = false;
                field("variation").value = "";
                var rotation = field("rotation");
                rotation.value = "0";
                label.textContent = button.getAttribute("data-edit-label") || "";
                modal.hidden = false;
                draw();
            };
            image.src = source;
        }

        function close() {
            modal.hidden = true;
            state.image = null;
        }

        stage.addEventListener("pointerdown", startDrag);
        modal.querySelectorAll("[data-editor-close]").forEach(function (button) {
            button.addEventListener("click", close);
        });
        modal.querySelectorAll("[data-editor-rotate]").forEach(function (button) {
            button.addEventListener("click", function () {
                state.rotation =
                    (state.rotation + parseInt(button.dataset.editorRotate, 10) + 360) % 360;
                field("rotation").value = String(state.rotation);
                state.crop = { x: 0, y: 0, w: 1000, h: 1000 };
                draw();
            });
        });
        modal.querySelector("[data-editor-reset]").addEventListener("click", function () {
            state.crop = { x: 0, y: 0, w: 1000, h: 1000 };
            syncCrop();
        });

        document.querySelectorAll("[data-edit-asset]").forEach(function (button) {
            button.addEventListener("click", function () {
                open(button);
            });
        });
    }

    /* --------------------------------------------------------- repeatable rows */
    function initAddRows() {
        document.querySelectorAll("[data-add-form]").forEach(function (button) {
            button.addEventListener("click", function () {
                var prefix = button.dataset.addForm;
                var container = document.getElementById(prefix + "-forms");
                var template = document.getElementById(prefix + "-empty");
                var total = document.querySelector(
                    'input[name="' + prefix + '-TOTAL_FORMS"]'
                );
                if (!container || !template || !total) {
                    return;
                }
                var index = parseInt(total.value, 10) || 0;
                var html = template.innerHTML.replace(/__prefix__/g, index);
                var wrapper = document.createElement("div");
                wrapper.innerHTML = html;
                while (wrapper.firstElementChild) {
                    container.appendChild(wrapper.firstElementChild);
                }
                total.value = index + 1;
                attachPreviews(container);
            });
        });
    }

    /* ------------------------------------------------------- variation preview */
    function attachPreviews(root) {
        var map = mediaMap();
        (root || document)
            .querySelectorAll("select[data-variation-photo]")
            .forEach(function (select) {
                if (select.dataset.previewBound) {
                    return;
                }
                select.dataset.previewBound = "1";
                var row = select.closest(".qi-variation-row");
                var preview = row ? row.querySelector("[data-variation-preview]") : null;
                function refresh() {
                    if (!preview) {
                        return;
                    }
                    var url = map[select.value];
                    if (url) {
                        preview.src = url;
                        preview.hidden = false;
                    } else {
                        preview.removeAttribute("src");
                        preview.hidden = true;
                    }
                }
                select.addEventListener("change", refresh);
                refresh();
            });

        (root || document)
            .querySelectorAll('[data-file-preview]')
            .forEach(function (input) {
                if (input.dataset.previewBound) {
                    return;
                }
                input.dataset.previewBound = "1";
                var target = document.getElementById(input.dataset.filePreview);
                if (!target) {
                    return;
                }
                input.addEventListener("change", function () {
                    var file = input.files && input.files[0];
                    if (!file) {
                        return;
                    }
                    target.src = URL.createObjectURL(file);
                    target.hidden = false;
                });
            });
    }

    document.addEventListener("DOMContentLoaded", function () {
        initEditor();
        initAddRows();
        attachPreviews(document);
    });
})();

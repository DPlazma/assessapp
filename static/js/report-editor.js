(function () {
    "use strict";

    const form = document.getElementById("report-editor-form")
        || document.getElementById("policy-editor-form");
    if (!form) return;

    const blocksRoot = document.getElementById("pe-blocks");
    const outlineRoot = document.getElementById("pe-outline");
    const hiddenInput = document.getElementById("pe-body-json");
    const addBtn = document.getElementById("pe-add-block");
    const addType = document.getElementById("pe-add-type");
    const mediaUrl = (window.PE_MEDIA_URL || "/media/").replace(/\/?$/, "/");
    const policyId = form.dataset.policyId || "new";
    const collapseKey = `pe-collapsed-${policyId}`;

    function readJsonScript(id, fallback) {
        const el = document.getElementById(id);
        if (!el) return fallback;
        try {
            return JSON.parse(el.textContent);
        } catch (err) {
            return fallback;
        }
    }

    function newId() {
        return Math.random().toString(16).slice(2, 14);
    }

    const sectionTypes = readJsonScript("pe-section-types", {
        heading_text: { label: "Section" },
        subheading_text: { label: "Sub-heading" },
        table: { label: "Table" },
        image: { label: "Image gallery" },
        evidence: { label: "Evidence picker" },
    });

    function typeLabel(type) {
        return (sectionTypes[type] && sectionTypes[type].label) || type;
    }

    function looksLikeHtml(value) {
        return /<[a-zA-Z/]/.test(value || "");
    }

    function plainToEditorHtml(text) {
        const escaped = String(text || "")
            .replace(/&/g, "&amp;")
            .replace(/</g, "&lt;")
            .replace(/>/g, "&gt;");
        if (!escaped.trim()) return "<p><br></p>";
        return escaped
            .split(/\n{2,}/)
            .map((para) => `<p>${para.replace(/\n/g, "<br>")}</p>`)
            .join("");
    }

    function contentForEditor(raw) {
        if (!raw) return "<p><br></p>";
        if (looksLikeHtml(raw)) return raw;
        return plainToEditorHtml(raw);
    }

    function normalizeGalleryImages(b) {
        const images = [];
        if (Array.isArray(b && b.images)) {
            b.images.forEach((entry) => {
                if (!entry || typeof entry !== "object") return;
                images.push({
                    id: entry.id || newId(),
                    image: entry.image || "",
                    caption: entry.caption || "",
                });
            });
        }
        if (b && b.image) {
            const exists = images.some((i) => i.image === b.image);
            if (!exists) {
                images.unshift({
                    id: newId(),
                    image: b.image,
                    caption: b.caption || "",
                });
            } else if (b.caption && images[0] && !images[0].caption) {
                images[0].caption = b.caption;
            }
        }
        return images;
    }

    function normalizeBlock(b) {
        const type = b && b.type && sectionTypes[b.type] ? b.type : "heading_text";
        const block = {
            id: (b && b.id) || newId(),
            type,
            title: (b && b.title) || (type === "heading_text" || type === "subheading_text" ? "Section" : typeLabel(type)),
        };
        if (type === "heading_text" || type === "subheading_text") {
            block.content = (b && b.content) || "";
        } else if (type === "table") {
            block.headers = Array.isArray(b && b.headers) && b.headers.length
                ? b.headers.map(String)
                : ["Column A", "Column B"];
            block.rows = Array.isArray(b && b.rows) && b.rows.length
                ? b.rows.map((r) => (Array.isArray(r) ? r.map(String) : [String(r)]))
                : [["", ""]];
        } else if (type === "image") {
            block.images = normalizeGalleryImages(b);
        } else if (type === "evidence") {
            let ids = (b && b.evidence_ids) || [];
            if (typeof ids === "string") {
                ids = ids.split(/[,;\s]+/).filter(Boolean);
            }
            block.evidence_ids = (Array.isArray(ids) ? ids : [])
                .map((v) => parseInt(v, 10))
                .filter((n) => !Number.isNaN(n));
        }
        return block;
    }

    let blocks = readJsonScript("pe-initial-blocks", []);
    if (!Array.isArray(blocks)) blocks = [];
    blocks = blocks.map(normalizeBlock);
    let dragIndex = null;

    function loadCollapsed() {
        try {
            const raw = sessionStorage.getItem(collapseKey);
            if (raw === null) return null;
            const list = JSON.parse(raw);
            return new Set(Array.isArray(list) ? list : []);
        } catch (err) {
            return new Set();
        }
    }

    function persistCollapsed() {
        try {
            sessionStorage.setItem(collapseKey, JSON.stringify([...collapsedIds]));
        } catch (err) {
            /* ignore */
        }
    }

    const storedCollapsed = loadCollapsed();
    const collapsedIds =
        storedCollapsed === null
            ? new Set(blocks.length > 3 ? blocks.map((b) => b.id) : [])
            : storedCollapsed;
    if (storedCollapsed === null) persistCollapsed();

    function escapeText(value) {
        return String(value).replace(/&/g, "&amp;").replace(/</g, "&lt;");
    }
    function escapeAttr(value) {
        return String(value)
            .replace(/&/g, "&amp;")
            .replace(/"/g, "&quot;")
            .replace(/</g, "&lt;");
    }

    function syncHidden() {
        hiddenInput.value = JSON.stringify(blocks);
    }

    function syncRichTextFromDom() {
        blocksRoot.querySelectorAll(".pe-rte").forEach((el) => {
            const id = el.dataset.blockId;
            const block = blocks.find((b) => b.id === id);
            if (block) block.content = el.innerHTML;
        });
    }

    function renderOutline() {
        if (!outlineRoot) return;
        let html = "<ol class='mb-0 ps-3'>";
        let open = false;
        let any = false;
        blocks.forEach((b) => {
            if (b.type === "heading_text" && b.title) {
                if (open) html += "</ol></li>";
                html += `<li>${escapeText(b.title)}<ol class="mt-1 mb-1">`;
                open = true;
                any = true;
            } else if (b.type === "subheading_text" && b.title) {
                if (!open) {
                    html += `<li class="text-muted">—<ol class="mt-1 mb-1">`;
                    open = true;
                }
                html += `<li>${escapeText(b.title)}</li>`;
                any = true;
            }
        });
        if (open) html += "</ol></li>";
        if (!any) {
            html += "<li class='text-muted'>Add sections / sub-headings for the contents list</li>";
        }
        html += "</ol>";
        outlineRoot.innerHTML = html;
    }

    function renderTableEditor(block) {
        const headers = block.headers || ["Column A", "Column B"];
        const rows = block.rows || [["", ""]];
        let html = `<div class="table-responsive"><table class="table table-sm table-bordered pe-table">`;
        html += "<thead><tr>";
        headers.forEach((h, hi) => {
            html += `<th>
                <div class="d-flex gap-1 align-items-start">
                    <input type="text" class="form-control form-control-sm pe-th" data-hi="${hi}" value="${escapeAttr(h)}">
                    <button type="button" class="btn btn-sm btn-outline-danger pe-del-col" data-hi="${hi}" title="Delete column"${headers.length <= 1 ? " disabled" : ""}>
                        <i class="bi bi-x"></i>
                    </button>
                </div>
            </th>`;
        });
        html += `<th style="width:2.5rem;"></th></tr></thead><tbody>`;
        rows.forEach((row, ri) => {
            html += `<tr data-ri="${ri}">`;
            headers.forEach((_, ci) => {
                html += `<td><input type="text" class="form-control form-control-sm pe-td" data-ri="${ri}" data-ci="${ci}" value="${escapeAttr(row[ci] || "")}"></td>`;
            });
            html += `<td><button type="button" class="btn btn-sm btn-outline-danger pe-del-row" data-ri="${ri}" title="Delete row"${rows.length <= 1 ? " disabled" : ""}><i class="bi bi-x"></i></button></td></tr>`;
        });
        html += `</tbody></table></div>
            <div class="d-flex gap-2">
                <button type="button" class="btn btn-sm btn-outline-secondary pe-add-row">Add row</button>
                <button type="button" class="btn btn-sm btn-outline-secondary pe-add-col">Add column</button>
            </div>`;
        return html;
    }

    function bindTableEditor(card, block) {
        card.querySelectorAll(".pe-th").forEach((input) => {
            input.addEventListener("input", (e) => {
                block.headers[Number(e.target.dataset.hi)] = e.target.value;
                syncHidden();
            });
        });
        card.querySelectorAll(".pe-td").forEach((input) => {
            input.addEventListener("input", (e) => {
                const ri = Number(e.target.dataset.ri);
                const ci = Number(e.target.dataset.ci);
                if (!block.rows[ri]) block.rows[ri] = [];
                block.rows[ri][ci] = e.target.value;
                syncHidden();
            });
        });
        card.querySelectorAll(".pe-del-row").forEach((btn) => {
            btn.addEventListener("click", () => {
                if (block.rows.length <= 1) return;
                block.rows.splice(Number(btn.dataset.ri), 1);
                render();
            });
        });
        card.querySelectorAll(".pe-del-col").forEach((btn) => {
            btn.addEventListener("click", () => {
                if (block.headers.length <= 1) return;
                const hi = Number(btn.dataset.hi);
                block.headers.splice(hi, 1);
                block.rows.forEach((row) => {
                    if (Array.isArray(row)) row.splice(hi, 1);
                });
                render();
            });
        });
        const addRow = card.querySelector(".pe-add-row");
        if (addRow) {
            addRow.addEventListener("click", () => {
                block.rows.push(block.headers.map(() => ""));
                render();
            });
        }
        const addCol = card.querySelector(".pe-add-col");
        if (addCol) {
            addCol.addEventListener("click", () => {
                block.headers.push(`Column ${block.headers.length + 1}`);
                block.rows.forEach((r) => r.push(""));
                render();
            });
        }
    }

    function renderGalleryEditor(block) {
        const images = block.images || [];
        let html = `<div class="pe-gallery d-flex flex-column gap-2 mb-2">`;
        if (!images.length) {
            html += `<p class="text-muted small mb-0">No images yet — add one below.</p>`;
        }
        images.forEach((item, ii) => {
            const imgSrc = item.image ? mediaUrl + item.image.replace(/^\//, "") : "";
            html += `
                <div class="border rounded p-2 pe-gallery-item" data-ii="${ii}">
                    <div class="d-flex flex-wrap align-items-start gap-2">
                        <div class="flex-grow-1" style="min-width:12rem;">
                            ${imgSrc ? `<img src="${escapeAttr(imgSrc)}" alt="" class="img-fluid rounded border mb-2" style="max-height:8rem;">` : `<div class="text-muted small mb-2"><i class="bi bi-image me-1"></i>No file yet</div>`}
                            <input type="file" class="form-control form-control-sm mb-2 pe-image-file" name="block_image_${escapeAttr(block.id)}_${escapeAttr(item.id)}" accept="image/png,image/jpeg,image/webp,image/gif">
                            <textarea class="form-control form-control-sm pe-item-caption" rows="2" data-ii="${ii}" placeholder="Text under this image (optional)">${escapeText(item.caption || "")}</textarea>
                        </div>
                        <button type="button" class="btn btn-sm btn-outline-danger pe-del-image" data-ii="${ii}" title="Remove image">
                            <i class="bi bi-trash"></i>
                        </button>
                    </div>
                </div>`;
        });
        html += `</div>
            <button type="button" class="btn btn-sm btn-outline-secondary pe-add-image">
                <i class="bi bi-plus-lg me-1"></i>Add image
            </button>`;
        return html;
    }

    function bindGalleryEditor(card, block) {
        card.querySelectorAll(".pe-item-caption").forEach((input) => {
            input.addEventListener("input", (e) => {
                const ii = Number(e.target.dataset.ii);
                if (!block.images[ii]) return;
                block.images[ii].caption = e.target.value;
                syncHidden();
            });
        });
        card.querySelectorAll(".pe-del-image").forEach((btn) => {
            btn.addEventListener("click", () => {
                block.images.splice(Number(btn.dataset.ii), 1);
                render();
            });
        });
        const addBtnLocal = card.querySelector(".pe-add-image");
        if (addBtnLocal) {
            addBtnLocal.addEventListener("click", () => {
                block.images.push({ id: newId(), image: "", caption: "" });
                render();
            });
        }
    }

    function richTextToolbarHtml() {
        return `
            <div class="btn-group btn-group-sm pe-rte-toolbar mb-1" role="group" aria-label="Formatting">
                <button type="button" class="btn btn-outline-secondary" data-cmd="bold" title="Bold"><i class="bi bi-type-bold"></i></button>
                <button type="button" class="btn btn-outline-secondary" data-cmd="italic" title="Italic"><i class="bi bi-type-italic"></i></button>
                <button type="button" class="btn btn-outline-secondary" data-cmd="underline" title="Underline"><i class="bi bi-type-underline"></i></button>
                <button type="button" class="btn btn-outline-secondary" data-cmd="insertUnorderedList" title="Bullet list"><i class="bi bi-list-ul"></i></button>
                <button type="button" class="btn btn-outline-secondary" data-cmd="insertOrderedList" title="Numbered list"><i class="bi bi-list-ol"></i></button>
                <button type="button" class="btn btn-outline-secondary" data-cmd="removeFormat" title="Clear formatting"><i class="bi bi-eraser"></i></button>
            </div>`;
    }

    function bindRichText(card, block) {
        const editor = card.querySelector(".pe-rte");
        if (!editor) return;
        editor.addEventListener("input", () => {
            block.content = editor.innerHTML;
            syncHidden();
        });
        editor.addEventListener("paste", (e) => {
            e.preventDefault();
            const text = (e.clipboardData || window.clipboardData).getData("text/plain");
            document.execCommand("insertText", false, text);
        });
        card.querySelectorAll(".pe-rte-toolbar [data-cmd]").forEach((btn) => {
            btn.addEventListener("mousedown", (e) => e.preventDefault());
            btn.addEventListener("click", () => {
                editor.focus();
                document.execCommand(btn.dataset.cmd, false, null);
                block.content = editor.innerHTML;
                syncHidden();
            });
        });
    }

    function renderTextEditor(block) {
        const isSub = block.type === "subheading_text";
        return `
            <input type="text" class="form-control form-control-sm mb-2 pe-title"
                   value="${escapeAttr(block.title)}"
                   placeholder="${isSub ? "Sub-heading" : "Section heading"}">
            ${richTextToolbarHtml()}
            <div class="form-control pe-rte" contenteditable="true" data-block-id="${escapeAttr(block.id)}"
                 role="textbox" aria-multiline="true">${contentForEditor(block.content)}</div>
        `;
    }

    function render() {
        syncRichTextFromDom();
        blocksRoot.innerHTML = "";
        if (!blocks.length) {
            blocksRoot.innerHTML = `<p class="text-muted small mb-0">No body blocks yet — add a section, sub-heading, table, or gallery below.</p>`;
        }
        blocks.forEach((block, index) => {
            const card = document.createElement("div");
            card.className = "card mb-3";
            card.draggable = true;
            card.dataset.index = String(index);
            card.dataset.blockId = block.id;
            const isCollapsed = collapsedIds.has(block.id);

            let bodyHtml = "";
            if (block.type === "heading_text" || block.type === "subheading_text") {
                bodyHtml = renderTextEditor(block);
            } else if (block.type === "table") {
                bodyHtml = `
                    <input type="text" class="form-control form-control-sm mb-2 pe-title" value="${escapeAttr(block.title)}" placeholder="Table title">
                    ${renderTableEditor(block)}
                `;
            } else if (block.type === "image") {
                bodyHtml = `
                    <input type="text" class="form-control form-control-sm mb-2 pe-title" value="${escapeAttr(block.title)}" placeholder="Gallery title">
                    ${renderGalleryEditor(block)}
                `;
            } else if (block.type === "evidence") {
                const idsText = (block.evidence_ids || []).join(", ");
                bodyHtml = `
                    <input type="text" class="form-control form-control-sm mb-2 pe-title" value="${escapeAttr(block.title)}" placeholder="Evidence section title">
                    <label class="form-label small">Evidence IDs (comma-separated)</label>
                    <input type="text" class="form-control form-control-sm pe-evidence-ids"
                           value="${escapeAttr(idsText)}"
                           placeholder="e.g. 12, 45, 67">
                    <p class="form-text mb-0">Pick IDs from the student’s evidence list in the sidebar, or the Evidence gallery.</p>
                `;
            }

            const summary = block.title || typeLabel(block.type);
            const isTextBlock =
                block.type === "heading_text" || block.type === "subheading_text";
            let levelControls = "";
            if (isTextBlock) {
                if (block.type === "heading_text") {
                    levelControls = `
                        <button type="button" class="btn btn-sm btn-outline-secondary pe-demote"
                                title="Demote to sub-heading">
                            <i class="bi bi-indent"></i> Sub-heading
                        </button>`;
                } else {
                    levelControls = `
                        <button type="button" class="btn btn-sm btn-outline-secondary pe-promote"
                                title="Promote to section">
                            <i class="bi bi-unindent"></i> Section
                        </button>`;
                }
            }
            card.innerHTML = `
                <div class="card-body">
                    <div class="d-flex align-items-start gap-2">
                        <div class="text-muted pt-1 pe-drag-handle" title="Drag to reorder"><i class="bi bi-grip-vertical"></i></div>
                        <div class="flex-grow-1">
                            <div class="d-flex flex-wrap align-items-center gap-2 mb-2">
                                <button type="button" class="btn btn-sm btn-outline-secondary pe-toggle" title="${isCollapsed ? "Expand" : "Collapse"}">
                                    <i class="bi ${isCollapsed ? "bi-chevron-right" : "bi-chevron-down"}"></i>
                                </button>
                                <span class="badge text-bg-light border">${escapeText(typeLabel(block.type))}</span>
                                ${levelControls}
                                ${isCollapsed ? `<span class="pe-collapsed-title text-truncate" style="max-width:18rem;">${escapeText(summary)}</span>` : ""}
                                <button type="button" class="btn btn-sm btn-outline-danger ms-auto pe-delete"><i class="bi bi-trash"></i></button>
                            </div>
                            <div class="pe-block-body"${isCollapsed ? " hidden" : ""}>
                                ${bodyHtml}
                            </div>
                        </div>
                    </div>
                </div>
            `;

            const titleInput = card.querySelector(".pe-title");
            if (titleInput) {
                titleInput.addEventListener("input", (e) => {
                    block.title = e.target.value;
                    syncHidden();
                    renderOutline();
                });
            }
            if (isTextBlock) {
                bindRichText(card, block);
            }
            if (block.type === "table") bindTableEditor(card, block);
            if (block.type === "image") bindGalleryEditor(card, block);
            const evidenceInput = card.querySelector(".pe-evidence-ids");
            if (evidenceInput) {
                evidenceInput.addEventListener("input", (e) => {
                    block.evidence_ids = String(e.target.value || "")
                        .split(/[,;\s]+/)
                        .map((v) => parseInt(v, 10))
                        .filter((n) => !Number.isNaN(n));
                    syncHidden();
                });
            }

            const demoteBtn = card.querySelector(".pe-demote");
            if (demoteBtn) {
                demoteBtn.addEventListener("click", () => {
                    syncRichTextFromDom();
                    block.type = "subheading_text";
                    syncHidden();
                    render();
                });
            }
            const promoteBtn = card.querySelector(".pe-promote");
            if (promoteBtn) {
                promoteBtn.addEventListener("click", () => {
                    syncRichTextFromDom();
                    block.type = "heading_text";
                    syncHidden();
                    render();
                });
            }

            card.querySelector(".pe-toggle").addEventListener("click", () => {
                syncRichTextFromDom();
                if (collapsedIds.has(block.id)) collapsedIds.delete(block.id);
                else collapsedIds.add(block.id);
                persistCollapsed();
                render();
            });

            card.querySelector(".pe-delete").addEventListener("click", () => {
                syncRichTextFromDom();
                blocks.splice(index, 1);
                collapsedIds.delete(block.id);
                persistCollapsed();
                render();
            });

            card.addEventListener("dragstart", (e) => {
                if (e.target.closest("input, textarea, button, select, a, label, .pe-rte, .pe-rte-toolbar")) {
                    e.preventDefault();
                    return;
                }
                syncRichTextFromDom();
                dragIndex = index;
                card.classList.add("opacity-50");
            });
            card.addEventListener("dragend", () => {
                dragIndex = null;
                card.classList.remove("opacity-50");
            });
            card.addEventListener("dragover", (e) => e.preventDefault());
            card.addEventListener("drop", (e) => {
                e.preventDefault();
                if (dragIndex === null || dragIndex === index) return;
                syncRichTextFromDom();
                const moved = blocks.splice(dragIndex, 1)[0];
                blocks.splice(index, 0, moved);
                render();
            });

            blocksRoot.appendChild(card);
        });
        syncHidden();
        renderOutline();
    }

    addBtn.addEventListener("click", () => {
        syncRichTextFromDom();
        const type = (addType && addType.value) || "heading_text";
        if (type === "heading_text") {
            blocks.push(normalizeBlock({ type, title: "New section", content: "" }));
        } else if (type === "subheading_text") {
            blocks.push(normalizeBlock({ type, title: "New sub-heading", content: "" }));
        } else if (type === "table") {
            blocks.push(normalizeBlock({ type, title: "Table" }));
        } else if (type === "evidence") {
            blocks.push(normalizeBlock({ type, title: "Evidence", evidence_ids: [] }));
        } else {
            blocks.push(
                normalizeBlock({
                    type,
                    title: "Image gallery",
                    images: [{ id: newId(), image: "", caption: "" }],
                })
            );
        }
        render();
        blocksRoot.lastElementChild?.scrollIntoView({ behavior: "smooth", block: "nearest" });
    });

    const collapseAllBtn = document.getElementById("pe-collapse-all");
    const expandAllBtn = document.getElementById("pe-expand-all");
    if (collapseAllBtn) {
        collapseAllBtn.addEventListener("click", () => {
            syncRichTextFromDom();
            blocks.forEach((b) => collapsedIds.add(b.id));
            persistCollapsed();
            render();
        });
    }
    if (expandAllBtn) {
        expandAllBtn.addEventListener("click", () => {
            syncRichTextFromDom();
            collapsedIds.clear();
            persistCollapsed();
            render();
        });
    }

    form.addEventListener("submit", () => {
        syncRichTextFromDom();
        syncHidden();
    });
    render();
})();

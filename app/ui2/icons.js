// 선 아이콘 (16×16, 굵기 1.6, 글자색을 따름) — 메뉴·도구줄·재생 줄에서 같은 모양으로 쓴다
(function () {
  const P = {
    undo: '<path d="M6 4 3 7l3 3"/><path d="M3 7h6.5a3.5 3.5 0 0 1 0 7H7"/>',
    redo: '<path d="m10 4 3 3-3 3"/><path d="M13 7H6.5a3.5 3.5 0 0 0 0 7H9"/>',
    trimv: '<rect x="1.5" y="4" width="5" height="8" rx="1"/><rect x="9.5" y="4" width="5" height="8" rx="1"/><path d="M8 2v12"/>',
    split: '<path d="M8 2v12"/><path d="M5 5 3 8l2 3"/><path d="m11 5 2 3-2 3"/>',
    del: '<path d="M3 4.5h10"/><path d="M6.5 4.5V3h3v1.5"/><path d="M4.5 4.5l.6 9h5.8l.6-9"/>',
    ripple: '<path d="M2.5 4.5h7"/><path d="M4 4.5l.5 8h3.5"/><path d="M9.5 9.5h4"/><path d="m11.5 7.5 2 2-2 2"/>',
    insert: '<path d="M8 2.5v11"/><path d="M2.5 5.5h3v5h-3"/><path d="M13.5 5.5h-3v5h3"/>',
    markIn: '<path d="M6 3H4v10h2"/><path d="M9 8h4"/><path d="m11 6 2 2-2 2"/>',
    markOut: '<path d="M10 3h2v10h-2"/><path d="M7 8H3"/><path d="m5 6-2 2 2 2"/>',
    mute: '<path d="M2.5 6h2.5L8 3.5v9L5 10H2.5z"/><path d="m10.5 6 3 4"/><path d="m13.5 6-3 4"/>',
    magnet: '<path d="M4 3v5a4 4 0 0 0 8 0V3"/><path d="M4 5.5h2.2"/><path d="M9.8 5.5H12"/><path d="M6.2 3v5a1.8 1.8 0 0 0 3.6 0V3"/>',
    zoomOut: '<circle cx="7" cy="7" r="4.5"/><path d="m10.5 10.5 3 3"/><path d="M5 7h4"/>',
    zoomIn: '<circle cx="7" cy="7" r="4.5"/><path d="m10.5 10.5 3 3"/><path d="M5 7h4"/><path d="M7 5v4"/>',
    fit: '<path d="M2.5 5.5v-3h3"/><path d="M10.5 2.5h3v3"/><path d="M13.5 10.5v3h-3"/><path d="M5.5 13.5h-3v-3"/>',
    compare: '<rect x="2" y="3.5" width="5" height="9" rx="1"/><rect x="9" y="3.5" width="5" height="9" rx="1"/>',
    export: '<path d="M8 10V2.5"/><path d="M5 5.5l3-3 3 3"/><path d="M3 9.5v3.5h10V9.5"/>',
    import: '<path d="M8 2.5V10"/><path d="M5 7l3 3 3-3"/><path d="M3 9.5v3.5h10V9.5"/>',
    media: '<rect x="2" y="3" width="12" height="10" rx="1.2"/><path d="M2 6h12"/><path d="M5 3v3"/><path d="M8 3v3"/><path d="M11 3v3"/>',
    trans: '<rect x="2" y="4" width="7" height="8" rx="1"/><path d="M11 4h2a1 1 0 0 1 1 1v6a1 1 0 0 1-1 1h-2"/><path d="M9 4l2 8"/>',
    gfx: '<path d="M3 4V3h7v1"/><path d="M6.5 3v8"/><path d="M5 11h3"/><path d="M10 13l4-4"/><circle cx="10" cy="13" r="1"/><circle cx="14" cy="9" r="1"/>',
    check: '<circle cx="7" cy="7" r="4.5"/><path d="m10.5 10.5 3 3"/><path d="M7 4.8v2.6"/><path d="M7 9.2v.1"/>',
    seam: '<rect x="2" y="2.5" width="12" height="11" rx="1.2"/><path d="M2 6h12"/><path d="M6 6v7.5"/><path d="m8.2 9.6 1.3 1.3 2.4-2.6"/>',
    home: '<path d="M4 3v10"/><path d="M12 3.5 6.5 8l5.5 4.5z"/>',
    end: '<path d="M12 3v10"/><path d="M4 3.5 9.5 8 4 12.5z"/>',
    back: '<path d="M11 3.5 5.5 8l5.5 4.5z"/>',
    fwd: '<path d="M5 3.5 10.5 8 5 12.5z"/>',
    play: '<path d="M5 2.8 13 8l-8 5.2z" fill="currentColor" stroke="none"/>',
    pause: '<path d="M5 3v10M11 3v10" stroke-width="2.2"/>',
    plus: '<path d="M8 3v10"/><path d="M3 8h10"/>',
  };
  window.ICON = (name, cls = "") =>
    `<svg class="ic ${cls}" viewBox="0 0 16 16" width="16" height="16" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${P[name] || ""}</svg>`;
  window.fillIcons = (root = document) => root.querySelectorAll("[data-icon]").forEach(el => {
    if (el.querySelector("svg.ic")) return;
    el.insertAdjacentHTML("afterbegin", window.ICON(el.dataset.icon));
  });
})();

(() => {
  const paths = {
    grid: '<rect x="3" y="3" width="7" height="7" rx="1.4"/><rect x="14" y="3" width="7" height="7" rx="1.4"/><rect x="3" y="14" width="7" height="7" rx="1.4"/><rect x="14" y="14" width="7" height="7" rx="1.4"/>',
    users: '<circle cx="9" cy="8" r="3.5"/><path d="M2 20v-2a7 7 0 0 1 14 0v2m0-15a3.5 3.5 0 0 1 0 7m2 2a5 5 0 0 1 4 5"/>',
    layers: '<path d="m3 7 9-5 9 5-9 5-9-5zm0 5 9 5 9-5m-18 5 9 5 9-5"/>',
    file: '<path d="M6 3h8l4 4v14H6zm8 0v5h4M9 12h6m-6 4h6"/>',
    clock: '<circle cx="12" cy="12" r="9"/><path d="M12 6v6l4 2"/>',
    team: '<circle cx="9" cy="8" r="3"/><path d="M3 20v-2a6 6 0 0 1 12 0v2m0-15a3 3 0 0 1 0 6m3 3c2 0 3 2 3 4v2"/>',
    activity: '<path d="M2 12h5l3-8 4 16 3-8h5"/>',
    bell: '<path d="M5 16c2-2 2-4 2-7a5 5 0 0 1 10 0c0 3 0 5 2 7l1 1H4l1-1zm5 4a2 2 0 0 0 4 0"/>',
    menu: '<path d="M3 6h18M3 12h18M3 18h18"/>',
    chevron: '<path d="m9 5 7 7-7 7"/>',
    down: '<path d="m6 9 6 6 6-6"/>',
    plus: '<path d="M12 5v14M5 12h14"/>',
    upload: '<path d="M12 16V3m-5 5 5-5 5 5M4 16v5h16v-5"/>',
    search: '<circle cx="10.5" cy="10.5" r="6.5"/><path d="m16 16 5 5"/>',
    filter: '<path d="M4 7h9m4 0h3M4 17h3m4 0h9"/><circle cx="15" cy="7" r="2"/><circle cx="9" cy="17" r="2"/>',
    calendar: '<rect x="3" y="5" width="18" height="16" rx="2"/><path d="M7 3v4m10-4v4M3 10h18"/>',
    trend: '<path d="m3 17 6-6 4 3 8-9m-6 0h6v6"/>',
    bolt: '<path d="m13 2-9 12h7l-1 8 10-13h-7l1-7z"/>',
    award: '<circle cx="12" cy="9" r="6"/><path d="m8 14-2 8 6-3 6 3-2-8"/>',
    briefcase: '<rect x="3" y="7" width="18" height="14" rx="2"/><path d="M8 7V4h8v3M3 12c6 3 12 3 18 0m-9 0v3"/>',
    home: '<path d="m2 11 10-8 10 8m-17 0v10h14V11m-9 10v-7h4v7"/>',
    check: '<path d="m4 12 5 5L20 6"/>',
    close: '<path d="m6 6 12 12M18 6 6 18"/>',
    arrow: '<path d="M4 12h16m-6-6 6 6-6 6"/>',
    settings: '<path d="M5 5v14m7-14v14m7-14v14"/><circle cx="5" cy="9" r="2"/><circle cx="12" cy="16" r="2"/><circle cx="19" cy="8" r="2"/>',
    logout: '<path d="M11 4H4v16h7m-2-8h12m-5-5 5 5-5 5"/>',
    mail: '<rect x="3" y="5" width="18" height="14" rx="2"/><path d="m3 6 9 7 9-7"/>',
    chart: '<path d="M3 3v18h18M7 17v-5m5 5V7m5 10V9"/>',
    solar: '<circle cx="12" cy="12" r="4"/><path d="M12 1v3m0 16v3M1 12h3m16 0h3M4 4l2 2m12 12 2 2M4 20l2-2M18 6l2-2"/>',
    wallet: '<rect x="3" y="6" width="18" height="14" rx="2"/><path d="m4 6 12-4v4m5 6h-6v4h6"/>',
    target: '<circle cx="12" cy="12" r="9"/><circle cx="12" cy="12" r="5"/><circle cx="12" cy="12" r="1"/>',
    shield: '<path d="m12 2 8 3v6c0 5-4 8-8 11-4-3-8-6-8-11V5l8-3zm-4 10 3 3 5-6"/>',
    panel: '<rect x="3" y="4" width="18" height="16" rx="2"/><path d="M9 4v16"/>',
    leaf: '<path d="M3 20C3 10 7 4 20 3c0 12-5 17-13 15m-4 3 12-12"/>'
  };
  window.skyIcon = (name, size = 18) => '<svg aria-hidden="true" viewBox="0 0 24 24" width="' + Number(
    size) + '" height="' + Number(size) +
    '" fill="none" stroke="currentColor" stroke-width="1.65" stroke-linecap="round" stroke-linejoin="round">' +
    (paths[name] || paths.file) + '</svg>';
})();

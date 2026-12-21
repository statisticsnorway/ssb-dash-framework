window.dash_clientside = window.dash_clientside || {};
window.dash_clientside.aarsregnskap = {
    zoom: function(n_plus, n_minus) {
        if (!n_plus && !n_minus) return window.dash_clientside.no_update;
        const container = document.getElementById('tab-aarsregnskap-img-container');
        const label = document.getElementById('tab-aarsregnskap-zoom-label');
        if (!container) return window.dash_clientside.no_update;
        let zoom = parseFloat(container.dataset.zoom || 100);
        const triggered = window.dash_clientside.callback_context.triggered[0].prop_id;
        if (triggered.includes('zoom-in')) zoom = Math.min(zoom + 10, 300);
        if (triggered.includes('zoom-out')) zoom = Math.max(zoom - 10, 20);
        container.dataset.zoom = zoom;
        container.querySelectorAll('img').forEach(img => img.style.width = zoom + '%');
        label.textContent = zoom + '%';
        return zoom;
    }
};

window.dashAgGridFunctions = window.dashAgGridFunctions || {};

/* -----------------------------------------------------------------------
 * Right-click → copy cell value for all AG Grid tables in the app.
 * Applies globally.
 * ----------------------------------------------------------------------- */
(function () {
    function showCopyNotification(value) {
        var container = document.getElementById('alert-container-bottom-left');
        if (!container) return;
        var now = new Date();
        var ts = now.getFullYear() + '-' +
            String(now.getMonth() + 1).padStart(2, '0') + '-' +
            String(now.getDate()).padStart(2, '0') + ' ' +
            String(now.getHours()).padStart(2, '0') + ':' +
            String(now.getMinutes()).padStart(2, '0') + ':' +
            String(now.getSeconds()).padStart(2, '0');
        var el = document.createElement('div');
        el.className = 'alert alert-info mb-2';
        el.setAttribute('role', 'alert');
        var small = document.createElement('small');
        small.className = 'text-muted';
        small.textContent = ts + ': ';
        el.appendChild(small);
        el.appendChild(document.createTextNode('Kopiert: ' + value));
        container.appendChild(el);
        setTimeout(function () { if (el.parentNode) el.parentNode.removeChild(el); }, 4000);
    }

    document.addEventListener('contextmenu', function (e) {
        if (typeof e.target.closest !== 'function') return;
        var cell = e.target.closest('.ag-cell') || e.target.closest('[col-id]');
        if (!cell) return;
        e.preventDefault();
        e.stopPropagation();
        var valueEl = cell.querySelector('.ag-cell-value') || cell;
        var value = (valueEl.textContent || '').trim();
        navigator.clipboard.writeText(value).catch(function () {
            var ta = document.createElement('textarea');
            ta.value = value;
            ta.style.cssText = 'position:fixed;opacity:0';
            document.body.appendChild(ta);
            ta.select();
            document.execCommand('copy');
            document.body.removeChild(ta);
        });
        showCopyNotification(value);
    }, true);

    console.log('[ag-grid copy] context menu listener registered');
}());
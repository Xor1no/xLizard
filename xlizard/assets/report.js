(function () {
    'use strict';
    var DATA = XLIZARD_DATA;
    var COLORS = ['#43e97b', '#ff9800', '#ff057c', '#4facfe', '#9b5de5', '#00d4ff', '#ffd166'];
    var FONT = '12px -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif';
    var scatterState = typeof WeakMap === 'function' ? new WeakMap() : null;

    function palette() {
        var dark = document.body.getAttribute('data-theme') !== 'light';
        return {
            dark: dark,
            text: dark ? '#eef1ff' : '#1a1a2a',
            muted: dark ? '#aab0c8' : '#555b73',
            grid: dark ? 'rgba(255,255,255,0.12)' : 'rgba(0,0,0,0.12)'
        };
    }

    function prepare(canvas) {
        var rect = canvas.getBoundingClientRect();
        var width = Math.max(Math.round(rect.width), 220);
        var height = Math.max(Math.round(rect.height), 180);
        var dpr = Math.min(window.devicePixelRatio || 1, 2);
        canvas.width = Math.round(width * dpr);
        canvas.height = Math.round(height * dpr);
        var ctx = canvas.getContext('2d');
        ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
        ctx.clearRect(0, 0, width, height);
        ctx.textBaseline = 'middle';
        return { ctx: ctx, width: width, height: height };
    }

    function formatted(value) {
        if (typeof value !== 'number' || !isFinite(value)) return String(value);
        if (Math.abs(value) >= 100) return value.toFixed(0);
        if (Math.abs(value) >= 10) return value.toFixed(1);
        return value.toFixed(2);
    }

    function drawDoughnut(canvas, labels, values, colors, centerLabel) {
        var c = prepare(canvas), ctx = c.ctx, w = c.width, h = c.height, theme = palette();
        var total = values.reduce(function (a, b) { return a + (Number(b) || 0); }, 0);
        var columns = labels.length > 4 ? 2 : 1;
        var rows = Math.ceil(labels.length / columns);
        var legendHeight = rows * 20 + 8;
        var chartHeight = Math.max(90, h - legendHeight);
        var cx = w / 2, cy = chartHeight / 2 + 2;
        var radius = Math.max(20, Math.min(w / 2 - 14, chartHeight / 2 - 8));
        var inner = radius * 0.58;
        if (total <= 0) {
            ctx.beginPath();
            ctx.arc(cx, cy, (radius + inner) / 2, 0, Math.PI * 2);
            ctx.lineWidth = radius - inner;
            ctx.strokeStyle = theme.grid;
            ctx.stroke();
        } else {
            var start = -Math.PI / 2;
            values.forEach(function (value, index) {
                var angle = (Number(value) || 0) / total * Math.PI * 2;
                if (angle <= 0) return;
                ctx.beginPath();
                ctx.moveTo(cx, cy);
                ctx.arc(cx, cy, radius, start, start + angle);
                ctx.closePath();
                ctx.fillStyle = colors[index % colors.length];
                ctx.fill();
                start += angle;
            });
            ctx.globalCompositeOperation = 'destination-out';
            ctx.beginPath();
            ctx.arc(cx, cy, inner, 0, Math.PI * 2);
            ctx.fill();
            ctx.globalCompositeOperation = 'source-over';
        }
        ctx.fillStyle = theme.text;
        ctx.textAlign = 'center';
        ctx.font = '600 13px -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif';
        ctx.fillText(total > 0 ? formatted(total) : 'No data', cx, cy - 6);
        ctx.fillStyle = theme.muted;
        ctx.font = FONT;
        ctx.fillText(centerLabel, cx, cy + 12);

        ctx.textAlign = 'left';
        ctx.font = FONT;
        var legendTop = h - legendHeight + 8;
        var columnWidth = (w - 20) / columns;
        labels.forEach(function (label, index) {
            var column = index % columns;
            var row = Math.floor(index / columns);
            var x = 10 + column * columnWidth;
            var y = legendTop + row * 20 + 7;
            ctx.fillStyle = colors[index % colors.length];
            ctx.fillRect(x, y - 4, 9, 9);
            ctx.fillStyle = theme.text;
            ctx.fillText(String(label) + '  ' + formatted(Number(values[index]) || 0), x + 14, y);
        });
    }

    function drawBars(canvas, labels, values, colors) {
        var c = prepare(canvas), ctx = c.ctx, w = c.width, h = c.height, theme = palette();
        var left = Math.min(116, Math.max(76, w * 0.3)), right = 48, top = 10, bottom = 8;
        var rowHeight = (h - top - bottom) / Math.max(labels.length, 1);
        var maxValue = Math.max.apply(null, values.concat([1]));
        ctx.font = FONT;
        labels.forEach(function (label, index) {
            var y = top + rowHeight * index + rowHeight / 2;
            ctx.fillStyle = theme.text;
            ctx.textAlign = 'right';
            ctx.fillText(label, left - 8, y);
            ctx.fillStyle = theme.grid;
            ctx.fillRect(left, y - 6, w - left - right, 12);
            var width = Math.max(1, (Number(values[index]) || 0) / maxValue * (w - left - right));
            ctx.fillStyle = colors[index % colors.length];
            ctx.fillRect(left, y - 6, width, 12);
            ctx.textAlign = 'left';
            ctx.fillStyle = theme.text;
            var text = formatted(Number(values[index]) || 0);
            var tx = left + width + 5;
            if (tx + ctx.measureText(text).width > w - 2) tx = Math.max(left + 2, left + width - ctx.measureText(text).width - 4);
            ctx.fillText(text, tx, y);
        });
    }

    function drawScatter(canvas, points) {
        var c = prepare(canvas), ctx = c.ctx, w = c.width, h = c.height, theme = palette();
        var left = 46, right = 16, top = 14, bottom = 38;
        var plotW = w - left - right, plotH = h - top - bottom;
        var maxX = Math.max.apply(null, points.map(function (p) { return p.x; }).concat([1]));
        var maxY = Math.max.apply(null, points.map(function (p) { return p.y; }).concat([1]));
        ctx.strokeStyle = theme.grid;
        ctx.lineWidth = 1;
        ctx.font = FONT;
        ctx.fillStyle = theme.muted;
        var ticks = 4;
        for (var t = 0; t <= ticks; t++) {
            var gy = top + plotH - plotH * t / ticks;
            ctx.beginPath(); ctx.moveTo(left, gy); ctx.lineTo(left + plotW, gy); ctx.stroke();
            ctx.textAlign = 'right';
            ctx.fillText(formatted(maxY * t / ticks), left - 6, gy);
            var gx = left + plotW * t / ticks;
            ctx.beginPath(); ctx.moveTo(gx, top); ctx.lineTo(gx, top + plotH); ctx.stroke();
            ctx.textAlign = 'center';
            ctx.fillText(formatted(maxX * t / ticks), gx, top + plotH + 12);
        }
        ctx.fillStyle = theme.muted;
        ctx.textAlign = 'center';
        ctx.fillText('Pointer operations', left + plotW / 2, h - 8);
        ctx.save();
        ctx.translate(12, top + plotH / 2);
        ctx.rotate(-Math.PI / 2);
        ctx.fillText('Block depth', 0, 0);
        ctx.restore();
        var rendered = [];
        points.forEach(function (p) {
            var sx = left + (Number(p.x) || 0) / maxX * plotW;
            var sy = top + plotH - (Number(p.y) || 0) / maxY * plotH;
            ctx.beginPath();
            ctx.arc(sx, sy, 5, 0, Math.PI * 2);
            ctx.fillStyle = 'rgba(103,126,234,0.78)';
            ctx.fill();
            ctx.strokeStyle = '#7f9cff';
            ctx.stroke();
            rendered.push({ sx: sx, sy: sy, point: p });
        });
        if (scatterState) scatterState.set(canvas, rendered);
    }

    function renderCharts() {
        var D = DATA.dashboard;
        var byId = function (id) { return document.getElementById(id); };
        if (!D || !byId('complexityChart')) return;
        drawDoughnut(byId('complexityChart'),
            ['Low', 'Medium', 'High'],
            [D.complexity_distribution.low, D.complexity_distribution.medium, D.complexity_distribution.high],
            ['#43e97b', '#ff9800', '#ff057c'], 'functions');
        drawBars(byId('metricsChart'),
            ['Complexity', 'Comments %', 'Depth', 'Pointers', 'Directives', 'Logical', 'Conditional'],
            [D.avg_metrics.complexity, D.avg_metrics.comments, D.avg_metrics.depth,
             D.avg_metrics.pointers, D.avg_metrics.directives, D.avg_metrics.logical_ops,
             D.avg_metrics.conditionals],
            ['#677eea', '#43e97b', '#4facfe', '#ff9800', '#9b5de5', '#00d4ff', '#ffd166']);
        var ranges = D.comment_ranges || {};
        var rangeLabels = Object.keys(ranges).map(function (key) { return key + '%'; });
        drawDoughnut(byId('commentsChart'), rangeLabels,
            Object.keys(ranges).map(function (key) { return ranges[key]; }),
            ['#677eea', '#43e97b', '#ff9800', '#ff057c', '#4facfe', '#9b5de5'], 'files');
        drawScatter(byId('depthPointersChart'), D.depth_pointers_data || []);
        if (byId('compositionChart') && D.code_ratio) {
            drawDoughnut(byId('compositionChart'),
                ['Code lines', 'Comment-only', 'Blank'],
                [D.code_ratio.code, D.code_ratio.comments, D.code_ratio.empty],
                ['#4facfe', '#43e97b', '#ffb74d'], 'physical lines');
        }
    }

    function setupCharts() {
        var tooltip = document.createElement('div');
        tooltip.className = 'custom-tooltip';
        document.body.appendChild(tooltip);
        var scatter = document.getElementById('depthPointersChart');
        if (scatter) {
            scatter.addEventListener('mousemove', function (event) {
                var points = scatterState ? scatterState.get(scatter) : null;
                if (!points) return;
                var rect = scatter.getBoundingClientRect();
                var x = event.clientX - rect.left, y = event.clientY - rect.top;
                var best = null, bestDist = 100;
                points.forEach(function (item) {
                    var d = (item.sx - x) * (item.sx - x) + (item.sy - y) * (item.sy - y);
                    if (d < bestDist) { bestDist = d; best = item; }
                });
                if (!best) { tooltip.classList.remove('visible'); return; }
                tooltip.textContent = best.point.file + ' — depth ' + best.point.y + ', pointers ' + best.point.x;
                tooltip.style.left = (window.scrollX + event.clientX + 12) + 'px';
                tooltip.style.top = (window.scrollY + event.clientY + 12) + 'px';
                tooltip.classList.add('visible');
            });
            scatter.addEventListener('mouseleave', function () { tooltip.classList.remove('visible'); });
        }
        var timer = null;
        window.addEventListener('resize', function () {
            clearTimeout(timer);
            timer = setTimeout(renderCharts, 120);
        });
    }

    function setupTheme() {
        var button = document.getElementById('themeToggle');
        function apply(theme) {
            document.body.setAttribute('data-theme', theme);
            if (button) button.setAttribute('aria-label', 'Switch to ' + (theme === 'dark' ? 'light' : 'dark') + ' theme');
            renderCharts();
        }
        var saved = null;
        try { saved = window.localStorage.getItem('xlizard-theme'); } catch (ignore) { saved = null; }
        if (saved === 'light' || saved === 'dark') apply(saved);
        if (button) button.addEventListener('click', function () {
            var next = document.body.getAttribute('data-theme') === 'dark' ? 'light' : 'dark';
            try { window.localStorage.setItem('xlizard-theme', next); } catch (ignore) { /* file:// may deny storage */ }
            apply(next);
        });
    }

    function setupTabs() {
        var items = document.querySelectorAll('.nav-item');
        var contents = document.querySelectorAll('.tab-content');
        items.forEach(function (item) {
            item.addEventListener('click', function () {
                var id = item.getAttribute('data-tab');
                items.forEach(function (other) {
                    var active = other === item;
                    other.classList.toggle('active', active);
                    other.setAttribute('aria-selected', active ? 'true' : 'false');
                });
                contents.forEach(function (content) { content.classList.toggle('active', content.id === id); });
                if (id === 'dashboardTab') renderCharts();
            });
        });
    }

    function setupFiles() {
        var headers = document.querySelectorAll('.file-header');
        headers.forEach(function (header) {
            header.addEventListener('click', function () {
                var content = header.nextElementSibling;
                if (!content) return;
                var expanded = content.classList.toggle('expanded');
                header.classList.toggle('expanded', expanded);
                header.setAttribute('aria-expanded', expanded ? 'true' : 'false');
            });
        });
    }

    function setupSearch() {
        var input = document.getElementById('searchInput');
        var clear = document.getElementById('clearSearch');
        var status = document.getElementById('searchStatus');
        if (!input) return;
        var cards = Array.prototype.slice.call(document.querySelectorAll('.file-card'));
        var groups = Array.prototype.slice.call(document.querySelectorAll('.directory-group'));
        function perform() {
            var term = input.value.trim().toLowerCase();
            var shown = 0;
            cards.forEach(function (card) {
                var haystack = (card.getAttribute('data-search') || '').toLowerCase();
                var match = !term || haystack.indexOf(term) !== -1;
                card.style.display = match ? '' : 'none';
                if (match) {
                    shown += 1;
                    if (term) {
                        var header = card.querySelector('.file-header'), content = card.querySelector('.file-content');
                        if (header && content) {
                            content.classList.add('expanded');
                            header.classList.add('expanded');
                            header.setAttribute('aria-expanded', 'true');
                        }
                    }
                }
            });
            groups.forEach(function (group) {
                group.style.display = group.querySelector('.file-card:not([style*="display: none"])') ? '' : 'none';
            });
            if (clear) clear.style.display = term ? 'inline-flex' : 'none';
            if (status) status.textContent = term ? (shown + ' of ' + cards.length + ' files match') : '';
        }
        input.addEventListener('input', perform);
        if (clear) clear.addEventListener('click', function () {
            input.value = ''; perform(); input.focus();
        });
        document.addEventListener('keydown', function (event) {
            var tag = (event.target && event.target.tagName) || '';
            if (event.key === '/' && tag !== 'INPUT' && tag !== 'TEXTAREA') {
                event.preventDefault(); input.focus();
            }
            if (event.key === 'Escape' && document.activeElement === input) {
                input.value = ''; perform();
            }
        });
        perform();
    }

    function setupTooltips() {
        var tooltip = document.querySelector('.custom-tooltip');
        document.querySelectorAll('.tooltip-icon').forEach(function (icon) {
            if (!tooltip) return;
            icon.setAttribute('tabindex', '0');
            function show() {
                var text = icon.getAttribute('data-tooltip');
                if (!text) return;
                tooltip.textContent = text;
                tooltip.classList.add('visible');
                var rect = icon.getBoundingClientRect();
                tooltip.style.left = (window.scrollX + rect.left + rect.width / 2) + 'px';
                tooltip.style.top = (window.scrollY + rect.bottom + 8) + 'px';
            }
            function hide() { tooltip.classList.remove('visible'); }
            icon.addEventListener('mouseenter', show);
            icon.addEventListener('mouseleave', hide);
            icon.addEventListener('focus', show);
            icon.addEventListener('blur', hide);
        });
    }

    function setupScrollTop() {
        var button = document.getElementById('scrollToTop');
        if (!button) return;
        window.addEventListener('scroll', function () {
            button.classList.toggle('visible', window.scrollY > 300);
        }, { passive: true });
        button.addEventListener('click', function () {
            window.scrollTo({ top: 0, behavior: 'smooth' });
        });
    }

    document.addEventListener('DOMContentLoaded', function () {
        setupCharts();
        setupTheme();
        setupTabs();
        setupFiles();
        setupSearch();
        setupTooltips();
        setupScrollTop();
        renderCharts();
    });
})();

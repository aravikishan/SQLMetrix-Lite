/**
 * SQLMetrix Lite -- Single Page Application
 *
 * Handles: view switching, NL query input, SQL generation/execution,
 * schema browsing, connection management, query history, and charting.
 */

(function () {
    'use strict';

    // ── State ───────────────────────────────────────────────────────

    const state = {
        currentView: 'query',
        currentSQL: '',
        schema: null,
        connections: [],
        history: [],
        chartInstance: null,
    };

    // ── DOM references ──────────────────────────────────────────────

    const $ = (sel) => document.querySelector(sel);
    const $$ = (sel) => document.querySelectorAll(sel);

    // ── API helpers ─────────────────────────────────────────────────

    async function api(method, path, body) {
        const opts = {
            method,
            headers: { 'Content-Type': 'application/json' },
        };
        if (body) opts.body = JSON.stringify(body);
        const resp = await fetch('/api' + path, opts);
        const data = await resp.json();
        if (!resp.ok) throw { status: resp.status, data };
        return data;
    }

    // ── View switching ──────────────────────────────────────────────

    function switchView(view) {
        state.currentView = view;
        $$('.view').forEach((v) => v.classList.remove('active'));
        $$('.nav-item').forEach((n) => n.classList.remove('active'));
        const viewEl = $('#view' + view.charAt(0).toUpperCase() + view.slice(1));
        if (viewEl) viewEl.classList.add('active');
        const navEl = document.querySelector(`[data-view="${view}"]`);
        if (navEl) navEl.classList.add('active');

        const titles = {
            query: 'Natural Language Query',
            schema: 'Schema Browser',
            connections: 'Connection Profiles',
            history: 'Query History',
        };
        $('#pageTitle').textContent = titles[view] || '';

        if (view === 'schema') loadSchema();
        if (view === 'connections') loadConnections();
        if (view === 'history') loadHistory();
    }

    // ── Navigation ──────────────────────────────────────────────────

    $$('.nav-item').forEach((item) => {
        item.addEventListener('click', (e) => {
            e.preventDefault();
            switchView(item.dataset.view);
        });
    });

    // Sidebar toggle (mobile)
    const sidebarToggle = $('#sidebarToggle');
    if (sidebarToggle) {
        sidebarToggle.addEventListener('click', () => {
            $('#sidebar').classList.toggle('open');
        });
    }

    // ── Quick query chips ───────────────────────────────────────────

    $$('.chip').forEach((chip) => {
        chip.addEventListener('click', () => {
            $('#nlInput').value = chip.dataset.query;
        });
    });

    // ── Generate SQL ────────────────────────────────────────────────

    $('#btnGenerate').addEventListener('click', generateSQL);

    async function generateSQL() {
        const nl = $('#nlInput').value.trim();
        if (!nl) return;

        showLoading('Generating SQL with Cloudflare AI...');
        try {
            const data = await api('POST', '/queries/generate', {
                natural_language: nl,
                connection_id: 1,
            });

            state.currentSQL = data.query.generated_sql;
            $('#sqlCode').textContent = state.currentSQL;

            // Show meta
            const gen = data.generation;
            let metaText = `Source: ${gen.source || 'unknown'}`;
            if (gen.time_ms) metaText += ` | ${gen.time_ms.toFixed(0)}ms`;
            $('#sqlMeta').textContent = metaText;

            // Validation badge
            const valEl = $('#sqlValidation');
            if (data.validation.valid) {
                valEl.innerHTML = '<span class="validation-ok"><i class="fas fa-check-circle"></i> Query is safe to execute</span>';
            } else {
                valEl.innerHTML = '<span class="validation-error"><i class="fas fa-exclamation-circle"></i> ' +
                    data.validation.errors.join('; ') + '</span>';
            }

            $('#sqlOutput').style.display = 'block';
            $('#resultsPanel').style.display = 'none';
        } catch (err) {
            alert('Generation failed: ' + (err.data?.detail || 'Unknown error'));
        } finally {
            hideLoading();
        }
    }

    // Allow Enter (Ctrl+Enter) to trigger generation
    $('#nlInput').addEventListener('keydown', (e) => {
        if (e.ctrlKey && e.key === 'Enter') {
            e.preventDefault();
            generateSQL();
        }
    });

    // ── Execute SQL ─────────────────────────────────────────────────

    $('#btnExecute').addEventListener('click', executeSQL);

    async function executeSQL() {
        if (!state.currentSQL) return;
        showLoading('Executing query...');
        try {
            const data = await api('POST', '/queries/execute', {
                sql: state.currentSQL,
                connection_id: 1,
                natural_language: $('#nlInput').value.trim(),
            });

            const exec = data.execution;
            renderResults(exec.columns || [], exec.results || [], exec.row_count, exec.execution_time_ms);
            $('#resultsPanel').style.display = 'block';
        } catch (err) {
            const detail = err.data?.detail;
            const msg = typeof detail === 'object' ? (detail.message || JSON.stringify(detail)) : (detail || 'Execution failed');
            alert(msg);
        } finally {
            hideLoading();
        }
    }

    // ── Render results table ────────────────────────────────────────

    function renderResults(columns, rows, rowCount, timeMs) {
        // Meta
        $('#resultsMeta').textContent = `${rowCount} rows | ${timeMs.toFixed(1)}ms`;

        // Table head
        const thead = $('#dataTableHead');
        thead.innerHTML = '<tr>' + columns.map((c) => `<th>${escapeHtml(c)}</th>`).join('') + '</tr>';

        // Table body
        const tbody = $('#dataTableBody');
        tbody.innerHTML = rows
            .map(
                (row) =>
                    '<tr>' +
                    row.map((cell) => `<td>${escapeHtml(String(cell ?? ''))}</td>`).join('') +
                    '</tr>'
            )
            .join('');

        // Build chart if data is suitable
        buildChart(columns, rows);

        // Activate table tab
        activateTab('table');
    }

    // ── Chart ───────────────────────────────────────────────────────

    function buildChart(columns, rows) {
        if (state.chartInstance) {
            state.chartInstance.destroy();
            state.chartInstance = null;
        }
        if (!rows.length || columns.length < 2) return;

        // Find a text column (label) and a numeric column (value)
        let labelIdx = -1;
        let valueIdx = -1;
        for (let i = 0; i < columns.length; i++) {
            const sample = rows[0][i];
            if (typeof sample === 'number' || !isNaN(Number(sample))) {
                if (valueIdx === -1) valueIdx = i;
            } else {
                if (labelIdx === -1) labelIdx = i;
            }
        }
        if (labelIdx === -1) labelIdx = 0;
        if (valueIdx === -1) valueIdx = 1;

        const labels = rows.slice(0, 20).map((r) => String(r[labelIdx] ?? ''));
        const values = rows.slice(0, 20).map((r) => Number(r[valueIdx]) || 0);

        const canvas = $('#resultsChart');
        const ctx = canvas.getContext('2d');
        state.chartInstance = new Chart(ctx, {
            type: 'bar',
            data: {
                labels,
                datasets: [
                    {
                        label: columns[valueIdx],
                        data: values,
                        backgroundColor: 'rgba(59, 130, 246, 0.6)',
                        borderColor: 'rgba(59, 130, 246, 1)',
                        borderWidth: 1,
                    },
                ],
            },
            options: {
                responsive: true,
                maintainAspectRatio: false,
                plugins: {
                    legend: { display: true, position: 'top' },
                },
                scales: {
                    y: { beginAtZero: true },
                    x: { ticks: { maxRotation: 45 } },
                },
            },
        });
    }

    // ── Tabs ────────────────────────────────────────────────────────

    $$('.tab').forEach((tab) => {
        tab.addEventListener('click', () => activateTab(tab.dataset.tab));
    });

    function activateTab(name) {
        $$('.tab').forEach((t) => t.classList.toggle('active', t.dataset.tab === name));
        $$('.tab-content').forEach((tc) => tc.classList.remove('active'));
        const content = name === 'table' ? $('#tabTable') : $('#tabChart');
        if (content) content.classList.add('active');
    }

    // ── Copy / Edit SQL ─────────────────────────────────────────────

    $('#btnCopy').addEventListener('click', () => {
        navigator.clipboard.writeText(state.currentSQL).then(() => {
            const btn = $('#btnCopy');
            btn.innerHTML = '<i class="fas fa-check"></i> Copied!';
            setTimeout(() => {
                btn.innerHTML = '<i class="fas fa-copy"></i> Copy SQL';
            }, 1500);
        });
    });

    $('#btnEdit').addEventListener('click', () => {
        const newSql = prompt('Edit SQL:', state.currentSQL);
        if (newSql !== null && newSql.trim()) {
            state.currentSQL = newSql.trim();
            $('#sqlCode').textContent = state.currentSQL;
        }
    });

    // ── Schema browser ──────────────────────────────────────────────

    async function loadSchema() {
        try {
            const tablesData = await api('GET', '/schema/tables');
            const schemaData = await api('GET', '/schema');
            state.schema = schemaData.schema;

            const listEl = $('#tableList');
            listEl.innerHTML = tablesData.tables
                .map(
                    (t) =>
                        `<div class="table-item" data-table="${escapeHtml(t.name)}">` +
                        `<span><i class="fas fa-table" style="margin-right:.4rem;color:var(--text-muted)"></i>${escapeHtml(t.name)}</span>` +
                        `<span class="row-count">${t.row_count}</span>` +
                        `</div>`
                )
                .join('');

            $$('.table-item').forEach((item) => {
                item.addEventListener('click', () => showTableSchema(item.dataset.table));
            });
        } catch (err) {
            console.error('Failed to load schema', err);
        }
    }

    function showTableSchema(tableName) {
        $$('.table-item').forEach((i) => i.classList.toggle('active', i.dataset.table === tableName));
        const cols = state.schema[tableName];
        if (!cols) return;

        $('#schemaPlaceholder').style.display = 'none';
        $('#columnTableWrapper').style.display = 'block';
        $('#selectedTableName').textContent = tableName;

        const tbody = $('#columnTableBody');
        tbody.innerHTML = cols
            .map(
                (c, idx) =>
                    `<tr>` +
                    `<td>${idx + 1}</td>` +
                    `<td><strong>${escapeHtml(c.column_name)}</strong></td>` +
                    `<td><code>${escapeHtml(c.column_type)}</code></td>` +
                    `<td>${c.is_primary_key ? '<i class="fas fa-key" style="color:var(--warning)"></i>' : ''}</td>` +
                    `<td>${c.is_nullable ? 'Yes' : 'No'}</td>` +
                    `</tr>`
            )
            .join('');
    }

    // ── Connections ─────────────────────────────────────────────────

    async function loadConnections() {
        try {
            const data = await api('GET', '/connections');
            state.connections = data.connections;
            renderConnections();
        } catch (err) {
            console.error('Failed to load connections', err);
        }
    }

    function renderConnections() {
        const el = $('#connectionsList');
        if (!state.connections.length) {
            el.innerHTML = '<p style="color:var(--text-muted)">No connections configured.</p>';
            return;
        }
        el.innerHTML = state.connections
            .map(
                (c) =>
                    `<div class="connection-card">` +
                    `<div class="conn-info">` +
                    `<h4><i class="fas fa-database" style="margin-right:.4rem;color:var(--accent)"></i>${escapeHtml(c.name)}</h4>` +
                    `<p>${escapeHtml(c.db_type)} @ ${escapeHtml(c.host || 'localhost')}${c.description ? ' - ' + escapeHtml(c.description) : ''}</p>` +
                    `</div>` +
                    `<div class="conn-actions">` +
                    `<button class="btn btn-danger btn-sm" onclick="deleteConnection(${c.id})">` +
                    `<i class="fas fa-trash"></i></button>` +
                    `</div>` +
                    `</div>`
            )
            .join('');
    }

    window.deleteConnection = async function (id) {
        if (!confirm('Delete this connection?')) return;
        try {
            await api('DELETE', `/connections/${id}`);
            loadConnections();
        } catch (err) {
            alert('Delete failed.');
        }
    };

    // Add connection modal
    $('#btnAddConnection').addEventListener('click', () => {
        $('#modalAddConnection').style.display = 'flex';
    });

    $('#btnCancelConnection').addEventListener('click', () => {
        $('#modalAddConnection').style.display = 'none';
    });

    $('#formAddConnection').addEventListener('submit', async (e) => {
        e.preventDefault();
        const fd = new FormData(e.target);
        const body = {
            name: fd.get('name'),
            db_type: fd.get('db_type'),
            host: fd.get('host'),
            description: fd.get('description'),
        };
        try {
            await api('POST', '/connections', body);
            $('#modalAddConnection').style.display = 'none';
            e.target.reset();
            loadConnections();
        } catch (err) {
            alert('Failed to create connection: ' + (err.data?.detail || 'Unknown'));
        }
    });

    // Close modal on backdrop click
    $$('.modal-backdrop').forEach((bd) => {
        bd.addEventListener('click', () => {
            bd.parentElement.style.display = 'none';
        });
    });

    // ── History ─────────────────────────────────────────────────────

    async function loadHistory() {
        try {
            const data = await api('GET', '/history?limit=50');
            state.history = data.history;
            renderHistory();
        } catch (err) {
            console.error('Failed to load history', err);
        }
    }

    function renderHistory() {
        const el = $('#historyList');
        if (!state.history.length) {
            el.innerHTML = '<p style="color:var(--text-muted)">No query history yet.</p>';
            return;
        }
        el.innerHTML = state.history
            .map(
                (h) =>
                    `<div class="history-item">` +
                    `<div class="hist-header">` +
                    `<span class="status-badge ${h.status}">${escapeHtml(h.status)}</span>` +
                    `<button class="btn btn-outline btn-sm" onclick="deleteHistoryEntry(${h.id})"><i class="fas fa-trash"></i></button>` +
                    `</div>` +
                    (h.natural_language ? `<p style="margin-bottom:.5rem;font-size:.88rem"><em>${escapeHtml(h.natural_language)}</em></p>` : '') +
                    `<div class="hist-sql">${escapeHtml(h.sql_query)}</div>` +
                    `<div class="hist-meta">` +
                    `<span><i class="fas fa-clock"></i> ${formatDate(h.executed_at)}</span>` +
                    (h.row_count !== null ? `<span><i class="fas fa-table"></i> ${h.row_count} rows</span>` : '') +
                    (h.execution_time_ms ? `<span><i class="fas fa-bolt"></i> ${h.execution_time_ms.toFixed(1)}ms</span>` : '') +
                    `</div>` +
                    `</div>`
            )
            .join('');
    }

    window.deleteHistoryEntry = async function (id) {
        try {
            await api('DELETE', `/history/${id}`);
            loadHistory();
        } catch (err) {
            alert('Failed to delete history entry.');
        }
    };

    $('#btnRefreshHistory').addEventListener('click', loadHistory);

    // ── Loading overlay ─────────────────────────────────────────────

    function showLoading(text) {
        $('#loadingText').textContent = text || 'Loading...';
        $('#loadingOverlay').style.display = 'flex';
    }

    function hideLoading() {
        $('#loadingOverlay').style.display = 'none';
    }

    // ── Helpers ──────────────────────────────────────────────────────

    function escapeHtml(str) {
        const div = document.createElement('div');
        div.appendChild(document.createTextNode(str));
        return div.innerHTML;
    }

    function formatDate(isoStr) {
        if (!isoStr) return '';
        const d = new Date(isoStr);
        return d.toLocaleString();
    }

    // ── Init ────────────────────────────────────────────────────────

    switchView('query');
})();

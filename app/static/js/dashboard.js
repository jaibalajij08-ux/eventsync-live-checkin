(function () {
    const root = document.getElementById("live-dashboard-root");
    if (!root) return;

    const apiUrl = root.dataset.apiUrl;
    const pollIntervalMs = 3500;

    const statusDot = document.getElementById("live-status-dot");
    const statusText = document.getElementById("live-status-text");
    const lastUpdatedEl = document.getElementById("live-last-updated");

    const kpiEvents = document.getElementById("kpi-total-events");
    const kpiParticipants = document.getElementById("kpi-registered-participants");
    const kpiAttendance = document.getElementById("kpi-attendance-count");
    const kpiSeats = document.getElementById("kpi-available-seats");
    const kpiPct = document.getElementById("kpi-attendance-pct");
    const sessionStatsBody = document.getElementById("session-stats-tbody");
    const recentCheckinsBody = document.getElementById("recent-checkins-tbody");

    function setConnectionState(connected) {
        if (!statusDot || !statusText) return;
        statusDot.classList.toggle("connected", connected);
        statusDot.classList.toggle("disconnected", !connected);
        statusText.textContent = connected ? "Live Connected" : "Disconnected (Retrying...)";
        statusText.classList.toggle("text-success", connected);
        statusText.classList.toggle("text-danger", !connected);
    }

    function renderSessionStats(sessions) {
        if (!sessionStatsBody) return;
        if (!sessions || sessions.length === 0) {
            sessionStatsBody.innerHTML = `
                <tr>
                    <td colspan="6" class="text-center text-muted py-4">
                        No sessions configured for the selected filter.
                    </td>
                </tr>`;
            return;
        }
        sessionStatsBody.innerHTML = sessions
            .map((s) => {
                const barClass =
                    s.percentage >= 90 ? "bg-danger" : s.percentage >= 65 ? "bg-warning" : "bg-primary";
                const gateBadge = s.is_checkin_open
                    ? '<span class="badge bg-success-subtle text-success">Open</span>'
                    : '<span class="badge bg-secondary-subtle text-secondary">Closed</span>';
                return `
                    <tr>
                        <td>
                            <div class="fw-semibold">${EventSync.escapeHtml(s.title)}</div>
                            <small class="text-muted">${EventSync.escapeHtml(s.event_title)} &middot; ${EventSync.escapeHtml(s.room || "Main Hall")}</small>
                        </td>
                        <td><small>${EventSync.escapeHtml(s.start_time)}</small></td>
                        <td class="fw-semibold">${s.accepted} / ${s.capacity}</td>
                        <td><span class="badge bg-primary-subtle text-primary">${s.available_seats} left</span></td>
                        <td style="min-width: 150px;">
                            <div class="d-flex align-items-center gap-2">
                                <div class="progress flex-grow-1" style="height: 8px;">
                                    <div class="progress-bar ${barClass}" style="width: ${s.percentage}%"></div>
                                </div>
                                <small class="fw-semibold">${s.percentage}%</small>
                            </div>
                        </td>
                        <td>${gateBadge}</td>
                    </tr>`;
            })
            .join("");
    }

    function renderRecentCheckins(items) {
        if (!recentCheckinsBody) return;
        if (!items || items.length === 0) {
            recentCheckinsBody.innerHTML = `
                <tr>
                    <td colspan="4" class="text-center text-muted py-4">
                        No accepted check-ins recorded yet.
                    </td>
                </tr>`;
            return;
        }
        recentCheckinsBody.innerHTML = items
            .map(
                (c) => `
                <tr>
                    <td>
                        <div class="fw-semibold">${EventSync.escapeHtml(c.participant_name)}</div>
                        <span class="es-code-pill">${EventSync.escapeHtml(c.participant_code)}</span>
                    </td>
                    <td>
                        <div class="small fw-medium">${EventSync.escapeHtml(c.session_title)}</div>
                        <small class="text-muted">${EventSync.escapeHtml(c.event_title)}</small>
                    </td>
                    <td><small>${EventSync.escapeHtml(c.checker_name)}</small></td>
                    <td><small class="text-muted">${EventSync.escapeHtml(c.checked_in_at)}</small></td>
                </tr>`
            )
            .join("");
    }

    async function pollDashboard() {
        try {
            const resp = await fetch(apiUrl, { headers: { Accept: "application/json" } });
            if (!resp.ok) throw new Error("Polling failed");
            const data = await resp.json();

            if (kpiEvents) kpiEvents.textContent = data.total_events;
            if (kpiParticipants) kpiParticipants.textContent = data.registered_participants;
            if (kpiAttendance) kpiAttendance.textContent = data.attendance_count;
            if (kpiSeats) kpiSeats.textContent = data.available_seats;
            if (kpiPct) kpiPct.textContent = `${data.attendance_percentage}%`;
            if (lastUpdatedEl) lastUpdatedEl.textContent = data.last_updated;

            renderSessionStats(data.session_stats);
            renderRecentCheckins(data.recent_checkins);
            setConnectionState(true);
        } catch (_err) {
            setConnectionState(false);
        }
    }

    setInterval(pollDashboard, pollIntervalMs);
})();

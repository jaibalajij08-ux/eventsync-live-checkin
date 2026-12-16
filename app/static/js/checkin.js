(function () {
    const form = document.getElementById("volunteer-checkin-form");
    if (!form) return;

    const eventSelect = document.getElementById("checkin-event-select");
    const sessionSelect = document.getElementById("checkin-session-select");
    const tokenInput = document.getElementById("checkin-token-input");
    const submitBtn = document.getElementById("checkin-submit-btn");
    const resultBox = document.getElementById("checkin-result-box");
    const seatMeta = document.getElementById("selected-session-meta");
    const recentBody = document.getElementById("volunteer-recent-tbody");

    const sessionsDataEl = document.getElementById("all-sessions-data");
    const allSessions = sessionsDataEl ? JSON.parse(sessionsDataEl.textContent) : [];

    function updateSessionMeta() {
        if (!sessionSelect || !seatMeta) return;
        const sid = parseInt(sessionSelect.value, 10);
        const found = allSessions.find((s) => s.id === sid);
        if (!found) {
            seatMeta.textContent = "Select a session to view seat availability.";
            return;
        }
        const gate = found.is_open ? "Open" : "Closed";
        seatMeta.innerHTML = `Room: <strong>${EventSync.escapeHtml(found.room || "Main Hall")}</strong> &middot; Seats: <strong>${found.accepted}/${found.capacity}</strong> (${found.available} available) &middot; Gate: <strong>${gate}</strong>`;
    }

    function filterSessionsByEvent() {
        if (!eventSelect || !sessionSelect) return;
        const eid = parseInt(eventSelect.value, 10);
        const matching = allSessions.filter((s) => s.event_id === eid);
        const prevValue = sessionSelect.value;

        sessionSelect.innerHTML = "";
        if (matching.length === 0) {
            const opt = document.createElement("option");
            opt.value = "";
            opt.textContent = "No sessions available for this event";
            sessionSelect.appendChild(opt);
        } else {
            matching.forEach((s) => {
                const opt = document.createElement("option");
                opt.value = String(s.id);
                opt.textContent = `${s.title} (${s.accepted}/${s.capacity})`;
                if (String(s.id) === prevValue) opt.selected = true;
                sessionSelect.appendChild(opt);
            });
        }
        updateSessionMeta();
    }

    if (eventSelect) {
        eventSelect.addEventListener("change", filterSessionsByEvent);
    }
    if (sessionSelect) {
        sessionSelect.addEventListener("change", updateSessionMeta);
    }
    updateSessionMeta();

    function showResult(ok, message, checkin) {
        if (!resultBox) return;
        resultBox.classList.remove("d-none", "alert-success", "alert-danger");
        resultBox.classList.add(ok ? "alert-success" : "alert-danger");

        if (ok && checkin) {
            resultBox.innerHTML = `
                <div class="d-flex align-items-start gap-3">
                    <i class="bi bi-check-circle-fill fs-3"></i>
                    <div>
                        <div class="fw-bold">CHECK-IN ACCEPTED</div>
                        <div>${EventSync.escapeHtml(message)}</div>
                        <div class="small mt-1">
                            Session: <strong>${EventSync.escapeHtml(checkin.session_title)}</strong> &middot;
                            Occupied: <strong>${checkin.accepted_count}/${checkin.capacity}</strong>
                        </div>
                    </div>
                </div>
            `;
        } else {
            resultBox.innerHTML = `
                <div class="d-flex align-items-start gap-3">
                    <i class="bi bi-x-octagon-fill fs-3"></i>
                    <div>
                        <div class="fw-bold">CHECK-IN REJECTED</div>
                        <div>${EventSync.escapeHtml(message)}</div>
                    </div>
                </div>
            `;
        }
    }

    form.addEventListener("submit", async function (e) {
        e.preventDefault();
        const sessionId = sessionSelect ? sessionSelect.value : "";
        const eventId = eventSelect ? eventSelect.value : "";
        const tokenVal = tokenInput ? tokenInput.value.trim() : "";

        if (!sessionId) {
            EventSync.showToast("Please select a workshop session.", "warning");
            return;
        }
        if (!tokenVal) {
            EventSync.showToast("Please enter the participant's check-in token.", "warning");
            return;
        }

        const origHtml = submitBtn.innerHTML;
        submitBtn.disabled = true;
        submitBtn.innerHTML = '<span class="spinner-border spinner-border-sm me-2"></span>Validating...';

        try {
            const { data } = await EventSync.postJson(form.action, {
                event_id: eventId,
                session_id: sessionId,
                token: tokenVal,
            });
            showResult(Boolean(data.ok), data.message || "Processed.", data.checkin);
            EventSync.showToast(data.message || "Check-in processed", data.ok ? "success" : "danger");

            if (data.ok && data.checkin) {
                const sid = parseInt(sessionId, 10);
                const found = allSessions.find((s) => s.id === sid);
                if (found) {
                    found.accepted = data.checkin.accepted_count;
                    found.available = data.checkin.available_seats;
                    const opt = sessionSelect.querySelector(`option[value="${sid}"]`);
                    if (opt) opt.textContent = `${found.title} (${found.accepted}/${found.capacity})`;
                    updateSessionMeta();
                }

                if (recentBody) {
                    const emptyRow = recentBody.querySelector("tr[data-empty]");
                    if (emptyRow) emptyRow.remove();
                    const row = document.createElement("tr");
                    row.innerHTML = `
                        <td>
                            <div class="fw-semibold">${EventSync.escapeHtml(data.checkin.participant_name)}</div>
                            <span class="es-code-pill">${EventSync.escapeHtml(data.checkin.participant_code)}</span>
                        </td>
                        <td><small>${EventSync.escapeHtml(data.checkin.session_title)}</small></td>
                        <td><span class="badge bg-success-subtle text-success">Accepted</span></td>
                        <td><small class="text-muted">${EventSync.escapeHtml(data.checkin.checked_in_at)}</small></td>
                    `;
                    recentBody.prepend(row);
                }

                tokenInput.value = "";
                tokenInput.focus();
            }
        } catch (_err) {
            showResult(false, "Network or server error while validating check-in.");
            EventSync.showToast("Network error while validating check-in.", "danger");
        } finally {
            submitBtn.disabled = false;
            submitBtn.innerHTML = origHtml;
        }
    });
})();

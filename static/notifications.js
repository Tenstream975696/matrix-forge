(function () {
    const BADGE_STYLE = "background-color: #00ffcc; color: #0d0e12; font-weight: bold; border-radius: 999px; padding: 2px 8px; font-size: 0.75rem; margin-left: 6px; box-shadow: 0 0 8px rgba(0, 255, 204, 0.45);";

    async function refreshUnreadBadge() {
        const link = document.getElementById("friendsNavLink");
        if (!link) return;
        try {
            const res = await fetch("/api/unread_count");
            if (!res.ok) return;
            const data = await res.json();
            const total = Number(data.unread_total) || 0;
            let badge = document.getElementById("navUnreadBadge");
            if (total > 0) {
                if (!badge) {
                    badge = document.createElement("span");
                    badge.id = "navUnreadBadge";
                    badge.setAttribute("style", BADGE_STYLE);
                    link.appendChild(badge);
                }
                badge.textContent = String(total);
            } else if (badge) {
                badge.remove();
            }
        } catch (err) {
            // Ignore transient network errors during background polling
        }
    }

    setInterval(refreshUnreadBadge, 5000);
})();

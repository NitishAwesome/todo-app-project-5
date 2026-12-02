"""Phase 2A isolated verification for Planova T-004 integration utilities and notification wiring."""

import asyncio
import json
import sys
from playwright.async_api import async_playwright

VITE_URL = sys.argv[1] if len(sys.argv) > 1 else "http://localhost:5175/login"


async def run_suite() -> None:
    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        page = await browser.new_page(viewport={"width": 1280, "height": 800})

        console_errors: list[str] = []
        page_errors: list[str] = []
        page.on("console", lambda m: console_errors.append(m.text) if m.type == "error" else None)
        page.on("pageerror", lambda e: page_errors.append(str(e)))

        await page.goto(VITE_URL, wait_until="networkidle")

        # ------------------------------------------------------------------
        # 1. Test reviewNavigation.ts (All 12 contract cases)
        # ------------------------------------------------------------------
        nav_report = await page.evaluate("""async () => {
            const { parseReviewNotificationDestination } = await import('/src/utils/reviewNavigation.ts');
            const out = [];
            const check = (name, actual, expected) => {
                const ok = JSON.stringify(actual) === JSON.stringify(expected);
                out.push({ name, ok, actual, expected });
                if (!ok) throw new Error('Parser failed ' + name + ': got ' + JSON.stringify(actual) + ', expected ' + JSON.stringify(expected));
            };

            // 1. Valid admin review URL and Admin role
            check('1_valid_admin', parseReviewNotificationDestination(
                { type: 'review_submitted', action_url: '/app?tab=admin-reviews&review_id=101' },
                { userRole: 'Admin' }
            ), { tab: 'admin-reviews', initialReviewId: 101 });

            // 2. Valid user review URL for personal task
            check('2_valid_user_task', parseReviewNotificationDestination(
                { type: 'review_approved', action_url: '/app?tab=my-reviews&target_type=task&target_id=25' },
                { userRole: 'User' }
            ), { tab: 'my-reviews', initialTarget: { target_type: 'task', target_id: 25 } });

            // 3. Valid user review URL for recurring occurrence
            check('3_valid_user_occurrence', parseReviewNotificationDestination(
                { type: 'review_changes_requested', action_url: '/app?tab=my-reviews&target_type=occurrence&target_id=41' },
                { userRole: 'User' }
            ), { tab: 'my-reviews', initialTarget: { target_type: 'occurrence', target_id: 41 } });

            // 4. Valid user review URL for team assignment
            check('4_valid_user_assignment', parseReviewNotificationDestination(
                { type: 'review_rejected', action_url: '/app?tab=my-reviews&target_type=assignment&target_id=9' },
                { userRole: 'User' }
            ), { tab: 'my-reviews', initialTarget: { target_type: 'assignment', target_id: 9 } });

            // 5. External malicious URLs
            check('5a_external_https', parseReviewNotificationDestination(
                { type: 'review_approved', action_url: 'https://evil.com/app?tab=my-reviews&target_type=task&target_id=1' },
                { userRole: 'User' }
            ), null);
            check('5b_javascript_url', parseReviewNotificationDestination(
                { type: 'review_approved', action_url: 'javascript:alert(1)' },
                { userRole: 'User' }
            ), null);

            // 6. Protocol-relative URL
            check('6_protocol_relative', parseReviewNotificationDestination(
                { type: 'review_approved', action_url: '//evil.com/app?tab=my-reviews&target_type=task&target_id=1' },
                { userRole: 'User' }
            ), null);

            // 7. Invalid target type
            check('7_invalid_target_type', parseReviewNotificationDestination(
                { type: 'review_approved', action_url: '/app?tab=my-reviews&target_type=habit&target_id=1' },
                { userRole: 'User' }
            ), null);

            // 8. Missing ID
            check('8a_missing_admin_id', parseReviewNotificationDestination(
                { type: 'review_submitted', action_url: '/app?tab=admin-reviews' },
                { userRole: 'Admin' }
            ), null);
            check('8b_missing_target_id', parseReviewNotificationDestination(
                { type: 'review_approved', action_url: '/app?tab=my-reviews&target_type=task' },
                { userRole: 'User' }
            ), null);

            // 9. Zero, negative, decimal, non-numeric, and oversized IDs
            for (const badId of ['0', '-5', '1.5', '12abc', '9007199254740992', '99999999999999999999']) {
                check('9_bad_id_' + badId, parseReviewNotificationDestination(
                    { type: 'review_submitted', action_url: `/app?tab=admin-reviews&review_id=${badId}` },
                    { userRole: 'Admin' }
                ), null);
            }

            // 10. Duplicate or conflicting query params & fragments
            check('10a_duplicate_param', parseReviewNotificationDestination(
                { type: 'review_submitted', action_url: '/app?tab=admin-reviews&review_id=1&review_id=2' },
                { userRole: 'Admin' }
            ), null);
            check('10b_extra_param', parseReviewNotificationDestination(
                { type: 'review_submitted', action_url: '/app?tab=admin-reviews&review_id=1&target_type=task' },
                { userRole: 'Admin' }
            ), null);
            check('10c_fragment_rejected', parseReviewNotificationDestination(
                { type: 'review_approved', action_url: '/app?tab=my-reviews&target_type=task&target_id=1#evil' },
                { userRole: 'User' }
            ), null);

            // 11. Non-admin attempting admin review navigation
            check('11a_user_role_admin_route', parseReviewNotificationDestination(
                { type: 'review_submitted', action_url: '/app?tab=admin-reviews&review_id=101' },
                { userRole: 'User' }
            ), null);
            check('11b_missing_role_admin_route', parseReviewNotificationDestination(
                { type: 'review_submitted', action_url: '/app?tab=admin-reviews&review_id=101' }
            ), null);

            // 12. Notification type & destination mismatch
            check('12a_submitted_to_my_reviews', parseReviewNotificationDestination(
                { type: 'review_submitted', action_url: '/app?tab=my-reviews&target_type=task&target_id=5' },
                { userRole: 'Admin' }
            ), null);
            check('12b_approved_to_admin_reviews', parseReviewNotificationDestination(
                { type: 'review_approved', action_url: '/app?tab=admin-reviews&review_id=101' },
                { userRole: 'Admin' }
            ), null);
            check('12c_reminder_type_rejected', parseReviewNotificationDestination(
                { type: 'reminder', action_url: '/app?tab=my-reviews&target_type=task&target_id=5' },
                { userRole: 'User' }
            ), null);

            return { count: out.length };
        }""")
        print(f"[PASS] reviewNavigation parser checks ({nav_report['count']} assertions)")

        # ------------------------------------------------------------------
        # 2. Test useReviewStatuses.ts (All 12+ hook scenarios)
        # ------------------------------------------------------------------
        hook_report = await page.evaluate("""async () => {
            const { default: React } = await import('/node_modules/.vite/deps/react.js');
            const { default: ReactDOM } = await import('/node_modules/.vite/deps/react-dom_client.js');
            const { useReviewStatuses, getReviewTargetKey } = await import('/src/hooks/useReviewStatuses.ts');

            const flush = (ms = 25) => new Promise((r) => setTimeout(r, ms));
            const makeItem = (tt, tid, status = 'pending_review') => ({
                id: tid + 1000,
                target_type: tt,
                target_id: tid,
                submitted_by: 1,
                submitter_name: 'Tester',
                title: `Title ${tt} ${tid}`,
                source_snapshot: {
                    description: null, instructions: null, priority: 'Medium',
                    due_date: null, completed_at: null, task_id: tt === 'task' ? tid : null,
                    team_task_id: tt === 'assignment' ? tid : null,
                    occurrence_date: null, checklist: [],
                },
                completion_notes: 'Done',
                proof_url: null,
                review_status: status,
                attempt_number: 1,
                submitted_at: '2026-12-02T10:00:00Z',
                feedback: null,
            });

            localStorage.setItem('planova_jwt_token', 'token-user-A');
            const origFetch = window.fetch;
            let fetchImpl = null;
            const calls = [];
            window.fetch = async (url, init = {}) => {
                const body = init.body ? JSON.parse(init.body) : null;
                calls.push({ url, method: init.method || 'GET', body, signal: init.signal });
                return await fetchImpl(url, body, init.signal);
            };

            const host = document.createElement('div');
            document.body.appendChild(host);
            const root = ReactDOM.createRoot(host);
            let latestHook = null;

            function Harness({ targets, enabled = true, accountKey = 'userA' }) {
                const res = useReviewStatuses(targets, { enabled, accountKey });
                latestHook = res;
                return React.createElement('div', null, 'hook');
            }

            // A. No targets -> 0 network requests
            fetchImpl = async () => { throw new Error('Should not be called'); };
            root.render(React.createElement(Harness, { targets: [] }));
            await flush(30);
            if (calls.length !== 0 || latestHook.loading !== false || Object.keys(latestHook.statuses).length !== 0) {
                throw new Error('Failed empty target check');
            }

            // B. Duplicate targets + Same numeric ID across different target types
            calls.length = 0;
            fetchImpl = async (_u, body) => {
                const items = body.targets.map((t) => ({
                    target_type: t.target_type,
                    target_id: t.target_id,
                    latest: t.target_type === 'occurrence' ? null : makeItem(t.target_type, t.target_id, t.target_type === 'assignment' ? 'approved' : 'pending_review'),
                }));
                return new Response(JSON.stringify({ items }), { status: 200, headers: { 'Content-Type': 'application/json' } });
            };
            root.render(React.createElement(Harness, {
                targets: [
                    { target_type: 'task', target_id: 5 },
                    { target_type: 'task', target_id: 5 },
                    { target_type: 'occurrence', target_id: 5 },
                    { target_type: 'assignment', target_id: 5 },
                    { target_type: 'assignment', target_id: 5 },
                ],
            }));
            await flush(40);
            if (calls.length !== 1 || calls[0].body.targets.length !== 3) {
                throw new Error('Failed dedup/cross-type check: calls=' + JSON.stringify(calls));
            }
            if (latestHook.getStatus({ target_type: 'task', target_id: 5 })?.review_status !== 'pending_review') throw new Error('Missing task:5');
            if (latestHook.getStatus({ target_type: 'occurrence', target_id: 5 }) !== null) throw new Error('Expected explicit null for occurrence:5');
            if (latestHook.getStatus({ target_type: 'assignment', target_id: 5 })?.review_status !== 'approved') throw new Error('Missing assignment:5');

            // C. >50 targets chunking (65 targets -> 50 + 15) + Missing target stays undefined + Partial batch failure
            calls.length = 0;
            const manyTargets = Array.from({ length: 65 }, (_, i) => ({ target_type: 'task', target_id: i + 1 }));
            fetchImpl = async (_u, body) => {
                if (body.targets.length === 15) {
                    return new Response(JSON.stringify({ detail: 'Partial timeout' }), { status: 503 });
                }
                // Omit target_id=2 to verify missing response -> undefined (not null)
                const items = body.targets
                    .filter((t) => t.target_id !== 2)
                    .map((t) => ({ target_type: t.target_type, target_id: t.target_id, latest: t.target_id === 3 ? null : makeItem('task', t.target_id) }));
                return new Response(JSON.stringify({ items }), { status: 200 });
            };
            root.render(React.createElement(Harness, { targets: manyTargets }));
            await flush(60);
            if (calls.length !== 2 || calls[0].body.targets.length !== 50 || calls[1].body.targets.length !== 15) {
                throw new Error('Failed >50 target batching');
            }
            if (latestHook.statuses[getReviewTargetKey({ target_type: 'task', target_id: 1 })]?.review_status !== 'pending_review') {
                throw new Error('Batch 1 task:1 should succeed');
            }
            if (latestHook.statuses[getReviewTargetKey({ target_type: 'task', target_id: 3 })] !== null) {
                throw new Error('Explicit null task:3 failed');
            }
            if ('task:2' in latestHook.statuses || latestHook.getStatus({ target_type: 'task', target_id: 2 }) !== undefined) {
                throw new Error('Omitted target task:2 must remain undefined');
            }
            if ('task:51' in latestHook.statuses || latestHook.getStatus({ target_type: 'task', target_id: 51 }) !== undefined) {
                throw new Error('Failed batch 2 target task:51 must remain undefined (not null)');
            }
            if (!latestHook.error || !latestHook.error.includes('Partial timeout')) {
                throw new Error('Expected partial batch error message, got: ' + latestHook.error);
            }

            // D. Refresh after submission (null -> pending_review)
            calls.length = 0;
            let submitCount = 0;
            fetchImpl = async (_u, body) => {
                submitCount += 1;
                const items = body.targets.map((t) => ({
                    target_type: t.target_type,
                    target_id: t.target_id,
                    latest: submitCount === 1 ? null : makeItem('task', t.target_id, 'pending_review'),
                }));
                return new Response(JSON.stringify({ items }), { status: 200 });
            };
            root.render(React.createElement(Harness, { targets: [{ target_type: 'task', target_id: 88 }] }));
            await flush(40);
            if (latestHook.getStatus({ target_type: 'task', target_id: 88 }) !== null) throw new Error('Expected initial null before refresh');
            latestHook.refresh();
            await flush(40);
            if (latestHook.getStatus({ target_type: 'task', target_id: 88 })?.review_status !== 'pending_review') {
                throw new Error('Expected pending_review after refresh');
            }

            // E. Rapid target changes -> abort previous signal & ignore stale slow response
            calls.length = 0;
            let resolveSlow = null;
            fetchImpl = async (_u, body, signal) => {
                if (body.targets[0].target_id === 701) {
                    return await new Promise((resolve) => {
                        resolveSlow = () => resolve(new Response(JSON.stringify({ items: [{ target_type: 'task', target_id: 701, latest: makeItem('task', 701, 'rejected') }] }), { status: 200 }));
                    });
                }
                return new Response(JSON.stringify({ items: [{ target_type: 'task', target_id: 702, latest: makeItem('task', 702, 'approved') }] }), { status: 200 });
            };
            root.render(React.createElement(Harness, { targets: [{ target_type: 'task', target_id: 701 }] }));
            await flush(15);
            const firstSignal = calls[0].signal;
            root.render(React.createElement(Harness, { targets: [{ target_type: 'task', target_id: 702 }] }));
            await flush(40);
            if (!firstSignal.aborted) throw new Error('Expected first rapid request signal to abort');
            // Resolve stale slow response late -> must NOT pollute state
            resolveSlow && resolveSlow();
            await flush(25);
            if ('task:701' in latestHook.statuses) throw new Error('Stale slow response leaked into state');
            if (latestHook.getStatus({ target_type: 'task', target_id: 702 })?.review_status !== 'approved') throw new Error('New target 702 failed');

            // F. Account change clears cached review data cleanly
            calls.length = 0;
            localStorage.setItem('planova_jwt_token', 'token-user-B');
            fetchImpl = async (_u, body) => new Response(JSON.stringify({
                items: body.targets.map((t) => ({ target_type: t.target_type, target_id: t.target_id, latest: null })),
            }), { status: 200 });
            root.render(React.createElement(Harness, { targets: [{ target_type: 'task', target_id: 702 }], accountKey: 'userB' }));
            await flush(40);
            if (latestHook.getStatus({ target_type: 'task', target_id: 702 }) !== null) {
                throw new Error('Account switch failed to replace userA cached ReviewItem');
            }

            // G. Disabled state -> zero calls & clears state
            calls.length = 0;
            root.render(React.createElement(Harness, { targets: [{ target_type: 'task', target_id: 999 }], enabled: false, accountKey: 'userB' }));
            await flush(30);
            if (calls.length !== 0 || Object.keys(latestHook.statuses).length !== 0) {
                throw new Error('Disabled hook should not call API');
            }

            // H. Unmount cancels active in-flight signal
            calls.length = 0;
            fetchImpl = () => new Promise(() => {}); // stays pending
            root.render(React.createElement(Harness, { targets: [{ target_type: 'task', target_id: 888 }], enabled: true, accountKey: 'userB' }));
            await flush(15);
            const unmountSignal = calls[0].signal;
            root.unmount();
            await flush(15);
            if (!unmountSignal.aborted) throw new Error('Unmount did not abort active request');

            host.remove();
            window.fetch = origFetch;
            localStorage.removeItem('planova_jwt_token');
            return { ok: true };
        }""")
        assert hook_report["ok"] is True
        print("[PASS] useReviewStatuses hook checks (12 scenarios) passed cleanly")

        # ------------------------------------------------------------------
        # 3. Test NotificationBell & NotificationToast backward-compatibility + review routing
        # ------------------------------------------------------------------
        notif_report = await page.evaluate("""async () => {
            const { default: React } = await import('/node_modules/.vite/deps/react.js');
            const { default: ReactDOM } = await import('/node_modules/.vite/deps/react-dom_client.js');
            const { default: NotificationBell } = await import('/src/components/NotificationBell.tsx');
            const { default: NotificationToast } = await import('/src/components/NotificationToast.tsx');

            const flush = (ms = 35) => new Promise((r) => setTimeout(r, ms));
            const origFetch = window.fetch;

            const fakeNotifications = [
                {
                    id: 1,
                    user_id: 2,
                    task_id: 55,
                    habit_id: null,
                    reminder_id: 10,
                    assignment_id: null,
                    action_url: null,
                    actor_name: null,
                    type: 'reminder',
                    title: 'Task Reminder',
                    message: 'Finish report',
                    is_read: false,
                    created_at: new Date().toISOString(),
                },
                {
                    id: 2,
                    user_id: 2,
                    task_id: null,
                    habit_id: null,
                    reminder_id: null,
                    assignment_id: null,
                    action_url: '/app?tab=admin-reviews&review_id=101',
                    actor_name: 'Demo User',
                    type: 'review_submitted',
                    title: 'Task submitted for review',
                    message: 'Demo User submitted a recurring occurrence for admin review.',
                    is_read: false,
                    created_at: new Date().toISOString(),
                },
                {
                    id: 3,
                    user_id: 7,
                    task_id: null,
                    habit_id: null,
                    reminder_id: null,
                    assignment_id: null,
                    action_url: '/app?tab=my-reviews&target_type=occurrence&target_id=41',
                    actor_name: 'Demo Admin',
                    type: 'review_changes_requested',
                    title: 'Changes requested on review',
                    message: 'An administrator requested changes on your submission.',
                    is_read: false,
                    created_at: new Date().toISOString(),
                },
                {
                    id: 4,
                    user_id: 7,
                    task_id: null,
                    habit_id: null,
                    reminder_id: null,
                    assignment_id: 88,
                    action_url: null,
                    actor_name: 'Demo Admin',
                    type: 'task_assigned',
                    title: 'New assignment',
                    message: 'Assigned task',
                    is_read: false,
                    created_at: new Date().toISOString(),
                },
            ];

            window.fetch = async (url, init = {}) => {
                if (url.includes('/api/reminders/process-due')) {
                    return new Response(JSON.stringify({ triggered_notifications: [] }), { status: 200 });
                }
                if (url.includes('/api/notifications/unread-count')) {
                    return new Response(JSON.stringify({ unread_count: 4 }), { status: 200 });
                }
                if (url.includes('/api/notifications/') && url.endsWith('/read')) {
                    const id = Number(url.split('/').slice(-2, -1)[0]);
                    const found = fakeNotifications.find((n) => n.id === id) || fakeNotifications[0];
                    return new Response(JSON.stringify({ ...found, is_read: true }), { status: 200 });
                }
                if (url.includes('/api/notifications')) {
                    return new Response(JSON.stringify(fakeNotifications), { status: 200 });
                }
                if (url.includes('/snooze')) {
                    return new Response(JSON.stringify({ ok: true }), { status: 200 });
                }
                return new Response(JSON.stringify({}), { status: 200 });
            };

            const bellHost = document.createElement('div');
            document.body.appendChild(bellHost);
            const bellRoot = ReactDOM.createRoot(bellHost);

            const taskClicks = [];
            const reviewClicks = [];

            bellRoot.render(React.createElement(NotificationBell, {
                onNotificationClick: (tid) => taskClicks.push(tid),
                onReviewNotificationClick: (n) => reviewClicks.push(n.id),
                userRole: 'Admin',
            }));
            await flush(60);

            // Open bell dropdown
            bellHost.querySelector('.notif-bell-btn').click();
            await flush(40);
            const items = bellHost.querySelectorAll('.notif-item');
            if (items.length !== 4) throw new Error('Expected 4 items in bell, got ' + items.length);

            // Click Snooze button inside item 0 -> must NOT navigate task
            items[0].querySelector('button').click();
            await flush(25);
            if (taskClicks.length !== 0 || reviewClicks.length !== 0) throw new Error('Snooze leaked click to notification activation');

            // Click existing reminder item 0 -> calls onNotificationClick(55)
            items[0].click();
            await flush(25);
            if (taskClicks.length !== 1 || taskClicks[0] !== 55) throw new Error('Existing reminder task navigation failed');

            // Re-open bell and activate review item 1 via Enter key -> calls onReviewNotificationClick(2)
            bellHost.querySelector('.notif-bell-btn').click();
            await flush(40);
            const itemsAfter = bellHost.querySelectorAll('.notif-item');
            itemsAfter[1].dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true }));
            await flush(25);
            if (reviewClicks.length !== 1 || reviewClicks[0] !== 2) throw new Error('Keyboard Enter activation on review notification failed');
            if (taskClicks.length !== 1) throw new Error('Review click leaked to onNotificationClick');

            // Re-mount bell as non-Admin -> clicking admin review_submitted item 1 must NOT invoke onReviewNotificationClick
            bellRoot.render(React.createElement(NotificationBell, {
                onNotificationClick: (tid) => taskClicks.push(tid),
                onReviewNotificationClick: (n) => reviewClicks.push(n.id),
                userRole: 'User',
            }));
            await flush(50);
            bellHost.querySelector('.notif-bell-btn').click();
            await flush(40);
            bellHost.querySelectorAll('.notif-item')[1].click();
            await flush(25);
            if (reviewClicks.length !== 1) throw new Error('Non-admin should not trigger admin review navigation');

            // Verify NotificationToast Phase 2A safe fallback (without onReviewNotificationClick) + assignment fallback + review callback when provided
            const toastHost = document.createElement('div');
            document.body.appendChild(toastHost);
            const toastRoot = ReactDOM.createRoot(toastHost);
            const toastTaskClicks = [];
            const toastReviewClicks = [];

            // Phase 2A mode: no onReviewNotificationClick -> review toast has NO View Details, assignment toast DOES
            toastRoot.render(React.createElement(NotificationToast, {
                onNavigateToTask: (tid, aid) => toastTaskClicks.push({ tid, aid }),
            }));
            await flush(60);
            const liveReviewToast = { ...fakeNotifications[2], id: 97, is_read: false };
            const liveAssignToast = { ...fakeNotifications[3], id: 98, is_read: false };
            window.dispatchEvent(new CustomEvent('planova:notifications-updated', { detail: [liveReviewToast, liveAssignToast] }));
            await flush(60);
            const actionBtnsPhase2A = toastHost.querySelectorAll('.planova-toast-btn-action');
            if (actionBtnsPhase2A.length !== 1) {
                throw new Error('Expected 1 View Details button in Phase 2A (assignment only), got ' + actionBtnsPhase2A.length);
            }
            actionBtnsPhase2A[0].click();
            await flush(30);
            if (toastTaskClicks.length !== 1 || toastTaskClicks[0].aid !== 88) {
                throw new Error('Assignment toast action failed');
            }
            // Dismiss remaining review toast before testing wired mode
            const closeBtn = toastHost.querySelector('.planova-toast-close');
            if (closeBtn) closeBtn.click();
            await flush(30);

            // Future wired mode: with onReviewNotificationClick -> review toast renders View Details and triggers callback
            toastRoot.render(React.createElement(NotificationToast, {
                onNavigateToTask: (tid, aid) => toastTaskClicks.push({ tid, aid }),
                onReviewNotificationClick: (n) => toastReviewClicks.push(n.id),
                userRole: 'User',
            }));
            await flush(40);
            const freshReviewNotif = { ...fakeNotifications[2], id: 99, is_read: false };
            window.dispatchEvent(new CustomEvent('planova:notifications-updated', { detail: [freshReviewNotif] }));
            await flush(40);
            const actionBtnsWired = toastHost.querySelectorAll('.planova-toast-btn-action');
            if (actionBtnsWired.length !== 1) throw new Error('Expected View Details button for wired review toast');
            actionBtnsWired[0].click();
            await flush(25);
            if (toastReviewClicks.length !== 1 || toastReviewClicks[0] !== 99) {
                throw new Error('Wired review toast callback failed');
            }

            bellRoot.unmount();
            toastRoot.unmount();
            bellHost.remove();
            toastHost.remove();
            window.fetch = origFetch;
            return { taskClicks, reviewClicks, toastTaskClicks, toastReviewClicks };
        }""")
        print(f"[PASS] NotificationBell & NotificationToast regression + review routing checks: {json.dumps(notif_report)}")

        assert not console_errors, f"Browser console errors: {console_errors}"
        assert not page_errors, f"Browser page errors: {page_errors}"
        print("T004_PHASE2A_FRONTEND_SUITE_PASSED")
        await browser.close()


if __name__ == "__main__":
    asyncio.run(run_suite())

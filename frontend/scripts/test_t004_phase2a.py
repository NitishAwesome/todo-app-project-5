"""Phase 2A.1 isolated verification for Planova T-004 integration utilities and notification wiring."""

import asyncio
import json
import sys
from playwright.async_api import async_playwright

VITE_URL = sys.argv[1] if len(sys.argv) > 1 else "http://localhost:5176/login"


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
        # 2. Test useReviewStatuses.ts (Hardened isolation, malformed guards, refresh & abort lifecycle)
        # ------------------------------------------------------------------
        hook_report = await page.evaluate("""async () => {
            const { default: React } = await import('/node_modules/.vite/deps/react.js');
            const { default: ReactDOM } = await import('/node_modules/.vite/deps/react-dom_client.js');
            const reactDomPkg = await import('/node_modules/.vite/deps/react-dom.js');
            const flushSync = reactDomPkg.flushSync || (reactDomPkg.default && reactDomPkg.default.flushSync);
            const { useReviewStatuses, getReviewTargetKey } = await import('/src/hooks/useReviewStatuses.ts');

            const flush = (ms = 35) => new Promise((r) => setTimeout(r, ms));
            const makeItem = (tt, tid, status = 'pending_review', notes = 'Done') => ({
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
                completion_notes: notes,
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
            const renderSnapshots = [];

            function Harness({ targets, enabled = true, accountKey = 'userA' }) {
                const res = useReviewStatuses(targets, { enabled, accountKey });
                latestHook = res;
                renderSnapshots.push({
                    accountKey,
                    enabled,
                    loading: res.loading,
                    statuses: { ...res.statuses },
                    error: res.error,
                });
                return React.createElement('div', null, 'hook');
            }

            // A. No targets -> 0 network requests
            fetchImpl = async () => { throw new Error('Should not be called'); };
            root.render(React.createElement(Harness, { targets: [] }));
            await flush(35);
            if (calls.length !== 0 || latestHook.loading !== false || Object.keys(latestHook.statuses).length !== 0) {
                throw new Error('Failed empty target check');
            }

            // B. Duplicate targets + cross-type isolation + explicit null vs malformed/missing/mismatched
            calls.length = 0;
            fetchImpl = async (_u, body) => {
                return new Response(JSON.stringify({
                    items: [
                        // Valid explicit null
                        { target_type: 'occurrence', target_id: 5, latest: null },
                        // Valid item
                        { target_type: 'assignment', target_id: 5, latest: makeItem('assignment', 5, 'approved', 'Assignment OK') },
                        // Mismatched target inside ReviewItem -> MUST be rejected (undefined, never approved!)
                        { target_type: 'task', target_id: 5, latest: makeItem('occurrence', 5, 'approved', 'Wrong type') },
                        // Malformed undefined / missing latest -> MUST stay undefined (never null!)
                        { target_type: 'task', target_id: 6 },
                        // Malformed non-object latest -> MUST stay undefined (never null!)
                        { target_type: 'task', target_id: 7, latest: 'bad-payload' },
                        // Note: task:8 is intentionally omitted -> stays undefined
                    ],
                }), { status: 200, headers: { 'Content-Type': 'application/json' } });
            };
            root.render(React.createElement(Harness, {
                targets: [
                    { target_type: 'task', target_id: 5 },
                    { target_type: 'task', target_id: 5 },
                    { target_type: 'task', target_id: 6 },
                    { target_type: 'task', target_id: 7 },
                    { target_type: 'task', target_id: 8 },
                    { target_type: 'occurrence', target_id: 5 },
                    { target_type: 'assignment', target_id: 5 },
                    { target_type: 'assignment', target_id: 5 },
                ],
            }));
            await flush(45);
            if (calls.length !== 1 || calls[0].body.targets.length !== 6) {
                throw new Error('Failed dedup/cross-type check: ' + JSON.stringify(calls));
            }
            if (latestHook.getStatus({ target_type: 'occurrence', target_id: 5 }) !== null) {
                throw new Error('Explicit null occurrence:5 should stay confirmed null');
            }
            if (latestHook.getStatus({ target_type: 'assignment', target_id: 5 })?.review_status !== 'approved') {
                throw new Error('Valid assignment:5 missing');
            }
            for (const unkId of [5, 6, 7, 8]) {
                const val = latestHook.getStatus({ target_type: 'task', target_id: unkId });
                if (val !== undefined) {
                    throw new Error(`Expected task:${unkId} to remain undefined, got ${JSON.stringify(val)}`);
                }
            }

            // C. >50 targets chunking + partial batch failure keeps failed keys undefined
            calls.length = 0;
            const manyTargets = Array.from({ length: 65 }, (_, i) => ({ target_type: 'task', target_id: i + 1 }));
            fetchImpl = async (_u, body) => {
                if (body.targets.length === 15) {
                    return new Response(JSON.stringify({ detail: 'Partial timeout' }), { status: 503 });
                }
                const items = body.targets
                    .filter((t) => t.target_id !== 2)
                    .map((t) => ({ target_type: t.target_type, target_id: t.target_id, latest: t.target_id === 3 ? null : makeItem('task', t.target_id) }));
                return new Response(JSON.stringify({ items }), { status: 200 });
            };
            root.render(React.createElement(Harness, { targets: manyTargets }));
            await flush(60);
            if (calls.length !== 2 || calls[0].body.targets.length !== 50 || calls[1].body.targets.length !== 15) {
                throw new Error('Failed >50 batch chunking');
            }
            if (latestHook.statuses[getReviewTargetKey({ target_type: 'task', target_id: 3 })] !== null) {
                throw new Error('Explicit null task:3 failed');
            }
            if ('task:2' in latestHook.statuses || 'task:51' in latestHook.statuses) {
                throw new Error('Omitted / failed keys must remain undefined');
            }

            // D. Refresh clears stale actionable state (null / changes_requested) immediately & when refresh fails
            calls.length = 0;
            let refreshMode = 'initial_null';
            fetchImpl = async (_u, body) => {
                if (refreshMode === 'initial_null') {
                    return new Response(JSON.stringify({ items: [{ target_type: 'task', target_id: 88, latest: null }] }), { status: 200 });
                }
                if (refreshMode === 'fail_refresh') {
                    return new Response(JSON.stringify({ detail: 'Refresh failed' }), { status: 503 });
                }
                return new Response(JSON.stringify({ items: [{ target_type: 'task', target_id: 88, latest: makeItem('task', 88, 'approved') }] }), { status: 200 });
            };
            root.render(React.createElement(Harness, { targets: [{ target_type: 'task', target_id: 88 }] }));
            await flush(45);
            if (latestHook.getStatus({ target_type: 'task', target_id: 88 }) !== null) {
                throw new Error('Expected initial explicit null');
            }
            refreshMode = 'fail_refresh';
            flushSync(() => latestHook.refresh());
            // Immediately after calling refresh (even while loading or failed), stale null must be masked!
            if (latestHook.getStatus({ target_type: 'task', target_id: 88 }) !== undefined) {
                throw new Error('Refresh exposed stale actionable null state synchronously');
            }
            await flush(45);
            if (latestHook.getStatus({ target_type: 'task', target_id: 88 }) !== undefined || !latestHook.error) {
                throw new Error('Failed refresh must keep target undefined and expose error');
            }
            refreshMode = 'succeed';
            latestHook.refresh();
            await flush(45);
            if (latestHook.getStatus({ target_type: 'task', target_id: 88 })?.review_status !== 'approved') {
                throw new Error('Succeeded refresh did not update state');
            }

            // E. Disabled hook masks previous statuses SYNCHRONOUSLY during first disabled render (no 1-frame leak)
            calls.length = 0;
            renderSnapshots.length = 0;
            flushSync(() => {
                root.render(React.createElement(Harness, { targets: [{ target_type: 'task', target_id: 88 }], enabled: false }));
            });
            const disabledFirstRender = renderSnapshots[0];
            if (!disabledFirstRender || Object.keys(disabledFirstRender.statuses).length !== 0 || disabledFirstRender.loading !== false) {
                throw new Error('Disabled hook leaked previous statuses or loading on first render frame: ' + JSON.stringify(disabledFirstRender));
            }
            if (calls.length !== 0) throw new Error('Disabled hook should make 0 requests');

            // F. Re-enable for User A with private notes, switch account WHILE pending + verify synchronous render mask + late response rejection
            calls.length = 0;
            let resolveUserALate = null;
            fetchImpl = async (_u, body, signal) => {
                if (body.targets[0].target_id === 901) {
                    return new Promise((resolve) => {
                        resolveUserALate = () => resolve(new Response(JSON.stringify({
                            items: [{ target_type: 'task', target_id: 901, latest: makeItem('task', 901, 'approved', 'USER_A_PRIVATE_NOTE') }],
                        }), { status: 200 }));
                    });
                }
                return new Response(JSON.stringify({
                    items: [{ target_type: 'task', target_id: 901, latest: null }],
                }), { status: 200 });
            };
            // First let User A load populated data for task:902
            fetchImpl = async (_u, body) => {
                if (body.targets[0].target_id === 902) {
                    return new Response(JSON.stringify({
                        items: [{ target_type: 'task', target_id: 902, latest: makeItem('task', 902, 'changes_requested', 'USER_A_SECRET') }],
                    }), { status: 200 });
                }
                return new Response(JSON.stringify({ items: [] }), { status: 200 });
            };
            root.render(React.createElement(Harness, { targets: [{ target_type: 'task', target_id: 902 }], enabled: true, accountKey: 'userA' }));
            await flush(45);
            if (latestHook.getStatus({ target_type: 'task', target_id: 902 })?.completion_notes !== 'USER_A_SECRET') {
                throw new Error('Expected User A populated item before switch check');
            }

            // Start pending User A request on 901/902, then switch to User B synchronously -> first render frame for User B MUST be {}
            calls.length = 0;
            fetchImpl = async (_u, body, signal) => {
                if (localStorage.getItem('planova_jwt_token') === 'token-user-A') {
                    return new Promise((resolve) => {
                        resolveUserALate = () => resolve(new Response(JSON.stringify({
                            items: [{ target_type: 'task', target_id: 902, latest: makeItem('task', 902, 'approved', 'LATE_USER_A_DATA') }],
                        }), { status: 200 }));
                    });
                }
                return new Response(JSON.stringify({
                    items: [{ target_type: 'task', target_id: 902, latest: makeItem('task', 902, 'pending_review', 'USER_B_DATA') }],
                }), { status: 200 });
            };
            root.render(React.createElement(Harness, { targets: [{ target_type: 'task', target_id: 902 }], enabled: true, accountKey: 'userA' }));
            latestHook.refresh();
            await flush(15);
            const pendingUserASignal = calls[0].signal;

            // Now switch synchronously to User B
            renderSnapshots.length = 0;
            localStorage.setItem('planova_jwt_token', 'token-user-B');
            flushSync(() => {
                root.render(React.createElement(Harness, { targets: [{ target_type: 'task', target_id: 902 }], enabled: true, accountKey: 'userB' }));
            });
            const userBFirstFrame = renderSnapshots[0];
            if (!userBFirstFrame || Object.keys(userBFirstFrame.statuses).length !== 0) {
                throw new Error('SYNCHRONOUS LEAK: User B first render frame saw User A cached data: ' + JSON.stringify(userBFirstFrame));
            }
            if (!pendingUserASignal.aborted) {
                throw new Error('Switching accounts did not abort pending User A request');
            }
            await flush(45);
            // Resolve User A late response and ensure it does NOT overwrite User B
            resolveUserALate && resolveUserALate();
            await flush(25);
            if (latestHook.getStatus({ target_type: 'task', target_id: 902 })?.completion_notes !== 'USER_B_DATA') {
                throw new Error('Late User A response overwrote User B statuses');
            }

            // G. Logout while a request is pending (accountKey: null & remove token)
            calls.length = 0;
            let resolveLogoutRace = null;
            fetchImpl = async () => new Promise((resolve) => {
                resolveLogoutRace = () => resolve(new Response(JSON.stringify({
                    items: [{ target_type: 'task', target_id: 903, latest: makeItem('task', 903, 'approved', 'POST_LOGOUT_LEAK') }],
                }), { status: 200 }));
            });
            root.render(React.createElement(Harness, { targets: [{ target_type: 'task', target_id: 903 }], enabled: true, accountKey: 'userB' }));
            await flush(15);
            const logoutPendingSignal = calls[0].signal;

            renderSnapshots.length = 0;
            localStorage.removeItem('planova_jwt_token');
            flushSync(() => {
                root.render(React.createElement(Harness, { targets: [{ target_type: 'task', target_id: 903 }], enabled: true, accountKey: null }));
            });
            if (!renderSnapshots[0] || Object.keys(renderSnapshots[0].statuses).length !== 0 || renderSnapshots[0].loading !== false) {
                throw new Error('Logout leaked statuses or loading on render frame');
            }
            if (!logoutPendingSignal.aborted) {
                throw new Error('Logout did not abort in-flight request');
            }
            resolveLogoutRace && resolveLogoutRace();
            await flush(30);
            if (Object.keys(latestHook.statuses).length !== 0) {
                throw new Error('Late response populated hook after logout');
            }

            // H. Unmount cancels active in-flight signal cleanly
            localStorage.setItem('planova_jwt_token', 'token-user-C');
            calls.length = 0;
            fetchImpl = () => new Promise(() => {});
            root.render(React.createElement(Harness, { targets: [{ target_type: 'task', target_id: 888 }], enabled: true, accountKey: 'userC' }));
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
        print("[PASS] useReviewStatuses hardened checks (account sync mask, logout, malformed, mismatch, refresh, partial failure) passed")

        # ------------------------------------------------------------------
        # 3. Test NotificationBell & NotificationToast account-switch/logout cleanup + review routing + regressions
        # ------------------------------------------------------------------
        notif_report = await page.evaluate("""async () => {
            const { default: React } = await import('/node_modules/.vite/deps/react.js');
            const { default: ReactDOM } = await import('/node_modules/.vite/deps/react-dom_client.js');
            const { default: NotificationBell } = await import('/src/components/NotificationBell.tsx');
            const { default: NotificationToast } = await import('/src/components/NotificationToast.tsx');

            const flush = (ms = 40) => new Promise((r) => setTimeout(r, ms));
            const origFetch = window.fetch;

            const fakeNotifications = [
                {
                    id: 1, user_id: 2, task_id: 55, habit_id: null, reminder_id: 10, assignment_id: null,
                    action_url: null, actor_name: null, type: 'reminder',
                    title: 'Task Reminder', message: 'Finish report', is_read: false, created_at: new Date().toISOString(),
                },
                {
                    id: 2, user_id: 2, task_id: null, habit_id: null, reminder_id: null, assignment_id: null,
                    action_url: '/app?tab=admin-reviews&review_id=101', actor_name: 'Demo User', type: 'review_submitted',
                    title: 'Task submitted for review', message: 'Demo User submitted a recurring occurrence for admin review.',
                    is_read: false, created_at: new Date().toISOString(),
                },
                {
                    id: 3, user_id: 7, task_id: null, habit_id: null, reminder_id: null, assignment_id: null,
                    action_url: '/app?tab=my-reviews&target_type=occurrence&target_id=41', actor_name: 'Demo Admin', type: 'review_changes_requested',
                    title: 'Changes requested on review', message: 'An administrator requested changes on your submission.',
                    is_read: false, created_at: new Date().toISOString(),
                },
                {
                    id: 4, user_id: 7, task_id: null, habit_id: null, reminder_id: null, assignment_id: 88,
                    action_url: null, actor_name: 'Demo Admin', type: 'task_assigned',
                    title: 'New assignment', message: 'Assigned task', is_read: false, created_at: new Date().toISOString(),
                },
            ];

            let currentBellDataset = fakeNotifications;
            window.fetch = async (url) => {
                if (url.includes('/api/reminders/process-due')) {
                    return new Response(JSON.stringify({ triggered_notifications: [] }), { status: 200 });
                }
                if (url.includes('/api/notifications/unread-count')) {
                    return new Response(JSON.stringify({ unread_count: currentBellDataset.length }), { status: 200 });
                }
                if (url.includes('/api/notifications/') && url.endsWith('/read')) {
                    const id = Number(url.split('/').slice(-2, -1)[0]);
                    const found = currentBellDataset.find((n) => n.id === id) || currentBellDataset[0];
                    return new Response(JSON.stringify({ ...found, is_read: true }), { status: 200 });
                }
                if (url.includes('/api/notifications')) {
                    return new Response(JSON.stringify(currentBellDataset), { status: 200 });
                }
                return new Response(JSON.stringify({ ok: true }), { status: 200 });
            };

            localStorage.setItem('planova_jwt_token', 'tok-admin');
            const bellHost = document.createElement('div');
            document.body.appendChild(bellHost);
            const bellRoot = ReactDOM.createRoot(bellHost);

            const taskClicks = [];
            const reviewClicks = [];

            bellRoot.render(React.createElement(NotificationBell, {
                onNotificationClick: (tid) => taskClicks.push(tid),
                onReviewNotificationClick: (n) => reviewClicks.push(n.id),
                userRole: 'Admin',
                accountKey: 2,
            }));
            await flush(60);

            bellHost.querySelector('.notif-bell-btn').click();
            await flush(40);
            const items = bellHost.querySelectorAll('.notif-item');
            if (items.length !== 4) throw new Error('Expected 4 items in bell');

            // Nested snooze button must not trigger navigation
            items[0].querySelector('button').click();
            await flush(25);
            if (taskClicks.length !== 0 || reviewClicks.length !== 0) throw new Error('Snooze leaked click');

            // Existing reminder task click preserved
            items[0].click();
            await flush(25);
            if (taskClicks.length !== 1 || taskClicks[0] !== 55) throw new Error('Reminder navigation failed');

            // Keyboard Enter activation on review notification
            bellHost.querySelector('.notif-bell-btn').click();
            await flush(40);
            bellHost.querySelectorAll('.notif-item')[1].dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true }));
            await flush(25);
            if (reviewClicks.length !== 1 || reviewClicks[0] !== 2) throw new Error('Keyboard review activation failed');

            // Account switch / logout clears dropdown, badge, and previous notifications
            currentBellDataset = [];
            localStorage.removeItem('planova_jwt_token');
            bellRoot.render(React.createElement(NotificationBell, {
                onNotificationClick: (tid) => taskClicks.push(tid),
                onReviewNotificationClick: (n) => reviewClicks.push(n.id),
                userRole: null,
                accountKey: null,
            }));
            await flush(45);
            if (bellHost.querySelector('.notif-badge') || bellHost.querySelector('.notif-dropdown')) {
                throw new Error('Logout did not clear NotificationBell badge or close dropdown');
            }

            // NotificationToast regression & account-switch cleanup
            localStorage.setItem('planova_jwt_token', 'tok-user');
            currentBellDataset = fakeNotifications;
            const toastHost = document.createElement('div');
            document.body.appendChild(toastHost);
            const toastRoot = ReactDOM.createRoot(toastHost);
            const toastTaskClicks = [];
            const toastReviewClicks = [];

            toastRoot.render(React.createElement(NotificationToast, {
                onNavigateToTask: (tid, aid) => toastTaskClicks.push({ tid, aid }),
                accountKey: 7,
                userRole: 'User',
            }));
            await flush(55);
            window.dispatchEvent(new CustomEvent('planova:notifications-updated', {
                detail: [{ ...fakeNotifications[2], id: 97 }, { ...fakeNotifications[3], id: 98 }],
            }));
            await flush(45);
            const btnsPhase2A = toastHost.querySelectorAll('.planova-toast-btn-action');
            if (btnsPhase2A.length !== 1) throw new Error('Phase 2A unwired review toast should not render View Details');
            btnsPhase2A[0].click();
            await flush(25);
            if (toastTaskClicks.length !== 1 || toastTaskClicks[0].aid !== 88) throw new Error('Assignment toast navigation failed');

            // Logout clears remaining toast
            toastRoot.render(React.createElement(NotificationToast, {
                onNavigateToTask: (tid, aid) => toastTaskClicks.push({ tid, aid }),
                accountKey: null,
                userRole: null,
            }));
            await flush(45);
            if (toastHost.querySelectorAll('.planova-toast-item').length !== 0) {
                throw new Error('Logout did not clear active NotificationToast');
            }

            // Wired review toast works when authenticated and callback supplied
            localStorage.setItem('planova_jwt_token', 'tok-user');
            toastRoot.render(React.createElement(NotificationToast, {
                onNavigateToTask: (tid, aid) => toastTaskClicks.push({ tid, aid }),
                onReviewNotificationClick: (n) => toastReviewClicks.push(n.id),
                accountKey: 7,
                userRole: 'User',
            }));
            await flush(55);
            window.dispatchEvent(new CustomEvent('planova:notifications-updated', {
                detail: [{ ...fakeNotifications[2], id: 99 }],
            }));
            await flush(45);
            const wiredBtns = toastHost.querySelectorAll('.planova-toast-btn-action');
            if (wiredBtns.length !== 1) throw new Error('Wired review toast View Details missing');
            wiredBtns[0].click();
            await flush(25);
            if (toastReviewClicks.length !== 1 || toastReviewClicks[0] !== 99) throw new Error('Wired review toast callback failed');

            bellRoot.unmount();
            toastRoot.unmount();
            bellHost.remove();
            toastHost.remove();
            window.fetch = origFetch;
            localStorage.removeItem('planova_jwt_token');
            return { taskClicks, reviewClicks, toastTaskClicks, toastReviewClicks };
        }""")
        print(f"[PASS] NotificationBell & NotificationToast regression + isolation checks: {json.dumps(notif_report)}")

        assert not console_errors, f"Browser console errors: {console_errors}"
        assert not page_errors, f"Browser page errors: {page_errors}"
        print("T004_PHASE2A1_FRONTEND_SUITE_PASSED")
        await browser.close()


if __name__ == "__main__":
    asyncio.run(run_suite())

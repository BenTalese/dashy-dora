import { ref } from 'vue';
import { createSettingLoader } from 'src/composables/createSettingLoader';
import AuthApiService from 'src/services/api/authApiService';

// Demo / sellable-showcase mode (FU-392). Surfaced to the client via the
// pre-auth `demo_mode` flag on GET /api/auth/capabilities. When on, the SPA
// renders a persistent "this is a demo, it resets periodically" banner. The
// flag is an operator/deployment decision (env `DORA_DEMO_MODE`), never an
// in-app setting, so it's stable for the whole session.
//
// Module-level so the capabilities probe runs once per backend address and
// every caller shares the same reactive answer.
const enabled = ref(false);
// The first-setup demo (sample data the person chose on /setup), as opposed
// to an operator's DORA_DEMO_MODE install. It comes and goes within a
// session, so callers refresh after starting or leaving it.
const setupDemo = ref(false);
const setupDemoAvailable = ref(false);

// Not a demo when the server can't say, which also drops an old server's answer
// after the address changes.
const setting = createSettingLoader({
    fetch: () => new AuthApiService().getCapabilitiesAsync(),
    apply: (caps) => {
        enabled.value = caps.demoMode;
        setupDemo.value = caps.setupDemo;
        setupDemoAvailable.value = caps.setupDemoAvailable;
    },
    onFailure: () => {
        enabled.value = false;
        setupDemo.value = false;
        setupDemoAvailable.value = false;
    },
});

/** Ask the (new) backend again — called when the backend address changes,
 *  since the session-wide answer came from the old one. */
export function refreshDemoMode(): Promise<void> {
    return setting.refresh();
}

export function useDemoMode() {
    void setting.load();
    return { demoMode: enabled, setupDemo, setupDemoAvailable, demoModeLoaded: setting.loaded };
}

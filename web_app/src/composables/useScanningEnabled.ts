import { ref } from 'vue';
import { createHealthSetting } from 'src/composables/createSettingLoader';

// Scanning + QR labels are one opt-in surface gated by the install-wide
// `scanning_enabled` AppSetting, surfaced to the client as the `scanning`
// flag on GET /api/health. Off by default.
//
// Module-level so the health probe runs once per session and every caller
// shares the same reactive answer.
const enabled = ref(false);

const setting = createHealthSetting((info) => {
    enabled.value = !!info.features.scanning;
});

export function useScanningEnabled() {
    void setting.load();
    return { scanningEnabled: enabled, scanningLoaded: setting.loaded, refreshScanning: setting.refresh };
}
